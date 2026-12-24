"""
Clase base para scrapers bancarios — usa Selenium + Chrome del sistema.

Por qué Selenium (histórico): con la imagen base Alpine (musl libc) que usaba
este add-on, Playwright no era viable porque solo publica wheels manylinux
(glibc). Desde que la base pasó a Debian (para poder instalar Chrome real vía
.deb — ver Dockerfile/build.yaml) esa restricción ya no aplica, pero Selenium
se mantiene por ser lo que ya está integrado y probado.

Flujo de cada run():
  1. Crear WebDriver con Chromium headless
  2. Restaurar sesión (cookies + localStorage) desde /data/sessions/{fuente}.json
  3. check_session() → si falla, do_login()
  4. scrape() para obtener movimientos y saldos
  5. Guardar sesión actualizada
  6. Registrar resultado en scraper_status

Selenium es síncrono; run() envuelve _run_sync() en un thread pool para mantener
la interfaz async del scheduler sin bloquear el event loop de FastAPI.
"""

import asyncio
import contextvars
import json
import logging
import os
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)

_DATA_DIR = os.environ.get("DATA_DIR", "/data")


def _sessions_dir() -> str:
    """
    Dir de sesiones de browser del scraper, **por usuario** — resuelto en runtime
    desde el ContextVar de userctx.  Antes era la constante global
    `/data/sessions`, lo que hacía que dos usuarios con el mismo banco
    compartieran/pisaran las cookies de sesión bancaria (fuga entre usuarios).
    """
    try:
        from userctx import get_data_dir
        base = get_data_dir()
    except Exception:
        base = _DATA_DIR
    return os.path.join(base, "sessions")


def _screenshots_dir() -> str:
    """Dir de capturas de pantalla de errores de scraper, por usuario (mismo
    patrón que _sessions_dir)."""
    try:
        from userctx import get_data_dir
        base = get_data_dir()
    except Exception:
        base = _DATA_DIR
    return os.path.join(base, "screenshots")

# Binarios del sistema (seteados como ENV en el Dockerfile)
_CHROMIUM_BIN    = os.environ.get("CHROMIUM_BIN",    "/usr/bin/chromium-browser")
_CHROMEDRIVER_BIN = os.environ.get("CHROMEDRIVER_BIN", "/usr/bin/chromedriver")

# Visores en vivo activos: (dir de datos del usuario, fuente) → {"port", "captcha"}.
# Los llena _create_local_attached_driver (x11vnc sobre la Xvfb del run) y los
# lee routes/scrapers.py para el panel "Navegador en vivo" y el relay websocket.
VISORES: dict[tuple[str, str], dict] = {}


def _data_dir_actual() -> str:
    try:
        from userctx import get_data_dir
        return get_data_dir()
    except Exception:
        return _DATA_DIR

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


# ── Tipos de datos ─────────────────────────────────────────────────────────────

@dataclass
class MovimientoRaw:
    fuente:        str
    fecha:         str            # ISO YYYY-MM-DD
    descripcion:   str
    monto:         float          # positivo = egreso (igual que gastos)
    moneda:        str = "ARS"
    fecha_proceso: Optional[str] = None
    tarjeta:       Optional[str] = None
    raw_data:      Optional[dict] = None

    def to_dict(self) -> dict:
        return {
            "fuente":        self.fuente,
            "fecha":         self.fecha,
            "descripcion":   self.descripcion,
            "monto":         self.monto,
            "moneda":        self.moneda,
            "fecha_proceso": self.fecha_proceso,
            "tarjeta":       self.tarjeta,
            "raw_data":      self.raw_data,
        }


@dataclass
class ScraperResult:
    fuente:          str
    movimientos:     list[MovimientoRaw] = field(default_factory=list)
    saldos:          dict = field(default_factory=dict)
    error:           Optional[str] = None
    session_expired: bool = False
    # Líneas de diagnóstico legibles — se guardan en scraper_status.last_log
    log_lines:       list[str] = field(default_factory=list)
    # Consumo del período abierto ya calculado por el scraper, por fuente de
    # tarjeta: {fuente: (ars, usd)}. Si está, el scheduler lo usa en vez de
    # sumar result.movimientos (que para estas fuentes trae solo lo nuevo).
    consumos:        dict = field(default_factory=dict)
    # Para las fuentes de `consumos`: [[fecha, monto, moneda, descripcion]] que suman ese total.
    consumo_movs:    dict = field(default_factory=dict)


# ── Clase base ─────────────────────────────────────────────────────────────────

class BaseScraper(ABC):
    """
    Clase base abstracta para scrapers bancarios.

    Subclases deben definir:
      fuente: str           — identificador (usado para el archivo de sesión)
      nombre: str           — nombre legible
      login_origin: str     — dominio raíz del banco (para restaurar cookies)

    Opcionales:
      session_ttl_seconds: int|None — si la sesión guardada es más vieja que
          este TTL (en segundos), `_has_session()` la considera inválida y
          devuelve False (forzando re-login).  None = sin expiración (default).
          Útil para bancos con sesiones cortas (ej. BBVA expira en 5 min).
    """

    fuente:              str = ""
    nombre:              str = ""
    login_origin:        str = ""   # ej. "https://www.bbva.com.ar"
    session_ttl_seconds: Optional[int] = None
    # Si False, la sesión NO se guarda al terminar el run.  Útil para bancos con
    # timeouts de sesión muy cortos (ej. BBVA 5 min) donde guardar cookies stale
    # solo genera redirects a /desconexion.html en el siguiente run.
    save_session:        bool = True

    def __init__(self):
        os.makedirs(_sessions_dir(), exist_ok=True)

    @property
    def session_path(self) -> str:
        return os.path.join(_sessions_dir(), f"{self.fuente}.json")

    def _has_session(self) -> bool:
        if not os.path.exists(self.session_path):
            return False
        # TTL check: si la sesión es más vieja que session_ttl_seconds, descartarla
        # sin intentar usarla (evita el ciclo restore→check_session(falla)→login con
        # cookies stale que disparaba el redirect a /desconexion.html en BBVA).
        if self.session_ttl_seconds is not None:
            try:
                age = time.time() - os.path.getmtime(self.session_path)
                if age > self.session_ttl_seconds:
                    logger.info(
                        "[%s] Sesión guardada hace %.0fs (TTL=%ds) — descartando, se hará login.",
                        self.fuente, age, self.session_ttl_seconds,
                    )
                    return False
            except Exception:
                pass   # si stat falla, devolver True y dejar que check_session decida
        return True

    def clear_session(self) -> None:
        if self._has_session():
            os.remove(self.session_path)
            logger.info("[%s] Sesión eliminada.", self.fuente)

    # ── WebDriver factory ─────────────────────────────────────────────────────

    def _create_driver(self):
        """
        Crea el WebDriver: remoto (Chrome real en una Mac de la LAN) si el
        scraper fue configurado con `webdriver_remote_url` (ver `run()`), o el
        Chromium local del contenedor en caso contrario.
        """
        if getattr(self, "_remote_url", ""):
            return self._create_remote_driver()
        if getattr(self, "_local_attach", False):
            return self._create_local_attached_driver()
        return self._create_local_driver()

    def _create_local_attached_driver(self):
        """
        Chrome local "abierto aparte": el contenedor lanza Chrome como un
        programa común (con ventana, sobre la pantalla virtual Xvfb) y
        chromedriver se ENGANCHA a él por el puerto de depuración, en vez de
        lanzarlo. Mismo truco que webdriver_attach en la Mac: Akamai marca el
        Chrome que arranca chromedriver, no uno abierto aparte. Sin parches de
        fingerprint: es el Chrome real de Linux tal cual. Perfil persistente
        por usuario y banco en <data>/chrome-profiles/<fuente>. Al terminar se
        cierran Chrome y Xvfb (_close_driver).
        """
        import shutil
        import socket
        import subprocess
        import urllib.request
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options
        from selenium.webdriver.chrome.service import Service

        env = dict(os.environ)
        self._xvfb_proc = None
        self._vnc_proc = None
        if not env.get("DISPLAY") and shutil.which("Xvfb"):
            # Primer display libre desde :99
            disp = next(n for n in range(99, 120)
                        if not os.path.exists(f"/tmp/.X11-unix/X{n}"))
            self._xvfb_proc = subprocess.Popen(
                ["Xvfb", f":{disp}", "-screen", "0", "1366x900x24", "-nolisten", "tcp"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            env["DISPLAY"] = f":{disp}"
            for _ in range(50):
                if os.path.exists(f"/tmp/.X11-unix/X{disp}"):
                    break
                time.sleep(0.1)
            logger.info("[%s] Pantalla virtual Xvfb en :%d", self.fuente, disp)
            self._start_visor(disp)

        profile = os.path.join(os.path.dirname(_sessions_dir()), "chrome-profiles", self.fuente)
        os.makedirs(profile, exist_ok=True)
        # Un Chrome que murió mal deja el perfil "trabado" → no arranca.
        for f in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
            try:
                os.remove(os.path.join(profile, f))
            except FileNotFoundError:
                pass
            except OSError:
                pass

        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            port = sk.getsockname()[1]
        chrome = _CHROMIUM_BIN if os.path.exists(_CHROMIUM_BIN) else "google-chrome-stable"
        args = [
            chrome,
            f"--user-data-dir={profile}",
            f"--remote-debugging-port={port}",
            "--no-first-run", "--no-default-browser-check",
            "--window-size=1366,900", "--window-position=0,0",
            "--disable-dev-shm-usage",    # /dev/shm del contenedor es chico
        ]
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            args.append("--no-sandbox")   # Chrome no arranca como root sin esto
        args.append("about:blank")
        self._chrome_proc = subprocess.Popen(
            args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        logger.info("[%s] Chrome abierto aparte (perfil %s, puerto %d)", self.fuente, profile, port)

        deadline = time.time() + 30
        while True:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1).read()
                break
            except Exception:
                if self._chrome_proc.poll() is not None or time.time() > deadline:
                    self._kill_local_chrome()
                    raise RuntimeError(
                        "Chrome no levantó el puerto de depuración "
                        f"(salió con código {self._chrome_proc.returncode})."
                    )
                time.sleep(0.3)

        opts = Options()
        opts.debugger_address = f"127.0.0.1:{port}"
        service = Service(
            executable_path=_CHROMEDRIVER_BIN
            if os.path.exists(_CHROMEDRIVER_BIN)
            else "chromedriver"
        )
        try:
            driver = webdriver.Chrome(service=service, options=opts)
        except Exception:
            self._kill_local_chrome()
            raise
        driver.set_page_load_timeout(60)
        driver.implicitly_wait(0)
        try:
            caps = driver.capabilities or {}
            cver = str((caps.get("chrome", {}) or {}).get("chromedriverVersion", "?")).split(" ")[0]
            logger.info("[%s] Chrome %s (abierto aparte) | chromedriver %s",
                        self.fuente, caps.get("browserVersion", "?"), cver)
        except Exception:
            pass
        return driver

    def _start_visor(self, disp: int) -> None:
        """Comparte la pantalla virtual por VNC (solo 127.0.0.1, sin clave: el
        único acceso es el relay websocket de la app, que exige sesión del
        mismo usuario). Si x11vnc no está o falla, el scraper sigue igual."""
        import shutil
        import socket
        import subprocess
        if not shutil.which("x11vnc"):
            return
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            port = sk.getsockname()[1]
        try:
            self._vnc_proc = subprocess.Popen(
                ["x11vnc", "-display", f":{disp}", "-rfbport", str(port), "-localhost",
                 "-nopw", "-forever", "-shared", "-quiet", "-noxdamage"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except Exception as exc:
            logger.info("[%s] No se pudo abrir el visor en vivo: %s", self.fuente, exc)
            return
        self._visor_key = (_data_dir_actual(), self.fuente)
        VISORES[self._visor_key] = {"port": port, "captcha": False}
        logger.info("[%s] Visor en vivo disponible (VNC local %d)", self.fuente, port)

    def visor_activo(self) -> bool:
        """True si este run tiene visor en vivo (Chrome local abierto aparte)."""
        return getattr(self, "_visor_key", None) in VISORES

    def visor_captcha(self, pide: bool) -> None:
        """Marca/desmarca "Pide verificación" en el panel del visor."""
        v = VISORES.get(getattr(self, "_visor_key", None))
        if v is not None:
            v["captcha"] = pide

    def _kill_local_chrome(self) -> None:
        """Cierra el Chrome y la Xvfb que lanzó _create_local_attached_driver."""
        VISORES.pop(getattr(self, "_visor_key", None), None)
        for attr in ("_vnc_proc", "_chrome_proc", "_xvfb_proc"):
            proc = getattr(self, attr, None)
            if proc is None:
                continue
            try:
                proc.terminate()
                proc.wait(timeout=10)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            setattr(self, attr, None)

    def _attach_remote_driver(self, remote_url: str, attach: str):
        """
        Se engancha a un Chrome que YA está abierto en la Mac (lanzado a mano con
        --remote-debugging-port), en vez de que chromedriver lo lance. Akamai
        marca el Chrome que arranca chromedriver (ni el login a mano pasa en esa
        ventana), pero no uno abierto por la persona aunque tenga el puerto de
        depuración: probado en AMEX, ahí el login entra. Se trabaja en una
        solapa nueva que se cierra al final; el Chrome queda abierto para el
        próximo run. Perfil y headless no aplican (los define quien abrió Chrome).
        """
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options

        opts = Options()
        opts.debugger_address = attach
        logger.info("[%s] WebDriver REMOTO: %s → enganchado al Chrome abierto en %s",
                    self.fuente, remote_url, attach)
        try:
            driver = webdriver.Remote(command_executor=remote_url, options=opts)
        except Exception as exc:
            raise RuntimeError(
                f"No pude engancharme al Chrome de la Mac en {attach}: ¿está abierto "
                f"con --remote-debugging-port? ({str(exc).splitlines()[0][:200]})"
            ) from exc
        driver.set_page_load_timeout(60)
        driver.implicitly_wait(0)
        self._attached_home = driver.current_window_handle
        driver.switch_to.new_window("tab")
        self._attached_tab = driver.current_window_handle
        try:
            bver = (driver.capabilities or {}).get("browserVersion", "?")
            logger.info("[%s] Chrome remoto (Mac, ya abierto) versión %s", self.fuente, bver)
        except Exception:
            pass
        return driver

    def _close_driver(self, driver) -> None:
        """Cierra el WebDriver. Si estaba enganchado a un Chrome ya abierto,
        cierra solo las solapas que abrió el scraper y deja el Chrome vivo."""
        if getattr(self, "_remote_attach", ""):
            home = getattr(self, "_attached_home", None)
            try:
                for h in list(driver.window_handles):
                    if h != home:
                        driver.switch_to.window(h)
                        driver.close()
                if home:
                    driver.switch_to.window(home)
            except Exception:
                pass
        try:
            driver.quit()
        except Exception:
            pass
        if getattr(self, "_local_attach", False) and not getattr(self, "_remote_url", ""):
            self._kill_local_chrome()

    def _create_remote_driver(self):
        """
        Crea un WebDriver.Remote contra un Selenium server corriendo en una Mac
        de la LAN, con Chrome real (fingerprint genuino). Pensado para bancos
        cuyo Akamai Bot Manager rechaza el fingerprint del Chromium de Alpine
        del contenedor (confirmado con AMEX: ni el login manual pasa ahí).
        Config (por scraper, en scraper_credentials.py):
          webdriver_remote_url    — URL del Selenium server (ej. http://IP:4444)
          webdriver_profile_dir   — opcional, perfil Chrome persistente en la Mac
          webdriver_headless      — opcional, corre sin ventana visible
        """
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options

        remote_url = self._remote_url
        attach = getattr(self, "_remote_attach", "")
        if attach:
            return self._attach_remote_driver(remote_url, attach)
        opts = Options()
        opts.add_argument("--window-size=1280,800")
        # Abrir la ventana FUERA del área visible (en headful, para no tapar la
        # pantalla de la Mac en los login fríos). Renderiza igual → Akamai no se
        # entera. macOS puede clampear la posición; si igual se ve, la alternativa
        # es mandar Chrome a un Space dedicado desde la Mac.
        opts.add_argument("--window-position=-3000,-3000")
        # Quitar el cartel de automatización (navigator.webdriver) — el resto del
        # fingerprint es el del Chrome real de macOS, que sí pasa Akamai.
        opts.add_argument("--disable-blink-features=AutomationControlled")
        opts.add_experimental_option("excludeSwitches", ["enable-automation"])
        opts.add_experimental_option("useAutomationExtension", False)
        # Headless solo sirve con sesión tibia (check_session saltea el login).
        # En login FRÍO (sin sesión cacheada) Akamai detecta el headless y bloquea,
        # así que para ese run usamos headful aunque esté pedido headless: loguea,
        # cachea la sesión, y los próximos runs ya pueden ir headless.
        headless = getattr(self, "_remote_headless", False)
        if headless and not self._has_session():
            logger.info(
                "[%s] headless pedido pero SIN sesión cacheada (login frío) → "
                "uso headful este run para loguear y cachear; los próximos van headless",
                self.fuente,
            )
            headless = False
        if headless:
            opts.add_argument("--headless=new")
        profile = getattr(self, "_remote_profile", "")
        if profile:
            # Perfil persistente en la Mac (logueado a mano una vez = "tibio").
            opts.add_argument(f"--user-data-dir={profile}")

        logger.info(
            "[%s] WebDriver REMOTO: %s (perfil=%s, headless=%s)",
            self.fuente, remote_url, profile or "(temporal)", headless,
        )
        driver = webdriver.Remote(command_executor=remote_url, options=opts)
        driver.set_page_load_timeout(60)
        driver.implicitly_wait(0)
        try:
            bver = (driver.capabilities or {}).get("browserVersion", "?")
            logger.info("[%s] Chrome remoto (Mac) versión %s", self.fuente, bver)
        except Exception:
            pass
        return driver

    def _create_local_driver(self):
        """Crea y devuelve un WebDriver configurado con Chromium headless."""
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options
        from selenium.webdriver.chrome.service import Service

        opts = Options()
        opts.add_argument("--headless=new")
        opts.add_argument("--no-sandbox")
        opts.add_argument("--disable-dev-shm-usage")
        opts.add_argument("--disable-gpu")
        opts.add_argument(f"--user-agent={_UA}")
        opts.add_argument("--window-size=1280,800")
        opts.add_argument("--disable-blink-features=AutomationControlled")
        opts.add_experimental_option("excludeSwitches", ["enable-automation"])
        opts.add_experimental_option("useAutomationExtension", False)
        # ── Flags de estabilidad (anti "tab crashed" en RPi/ARM) ──────────────
        # El renderer de Chromium crashea a veces en páginas pesadas (BBVA) con
        # render por software. Estos flags bajan el consumo y la superficie de
        # crash. No cambian el fingerprint visible por JS.
        opts.add_argument("--disable-software-rasterizer")
        opts.add_argument("--disable-extensions")
        opts.add_argument("--disable-background-networking")
        opts.add_argument("--disable-renderer-backgrounding")
        opts.add_argument("--disable-backgrounding-occluded-windows")
        opts.add_argument("--js-flags=--max-old-space-size=512")

        if os.path.exists(_CHROMIUM_BIN):
            opts.binary_location = _CHROMIUM_BIN

        service = Service(
            executable_path=_CHROMEDRIVER_BIN
            if os.path.exists(_CHROMEDRIVER_BIN)
            else "chromedriver"
        )
        driver = webdriver.Chrome(service=service, options=opts)
        driver.set_page_load_timeout(30)
        driver.implicitly_wait(0)   # usamos waits explícitos

        # Loguear versión de Chromium/chromedriver (para correlacionar crashes
        # con versiones; el base image :latest la cambia silenciosamente en rebuild).
        try:
            caps = driver.capabilities or {}
            bver = caps.get("browserVersion") or caps.get("version") or "?"
            cver = str((caps.get("chrome", {}) or {}).get("chromedriverVersion", "?")).split(" ")[0]
            logger.info("[%s] Chromium %s | chromedriver %s", self.fuente, bver, cver)
        except Exception:
            pass

        # ── Parches de fingerprint via CDP ─────────────────────────────────────
        # Akamai BotManager detecta automatización verificando propiedades del
        # browser que difieren entre headless y un browser real.  Estas overrides
        # se inyectan ANTES de que cargue cualquier página.
        try:
            driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
                "source": """
                    // 1. navigator.webdriver → undefined (ya cubierto por --disable-blink-features
                    //    pero lo reforzamos por si acaso)
                    Object.defineProperty(navigator, 'webdriver', {
                        get: () => undefined, configurable: true
                    });
                    // 2. window.chrome — ausente en headless; Akamai lo verifica
                    if (!window.chrome) {
                        window.chrome = {
                            runtime: {},
                            loadTimes: function() {},
                            csi: function() {},
                            app: {}
                        };
                    }
                    // 3. navigator.plugins — headless tiene 0; simulamos algunos
                    Object.defineProperty(navigator, 'plugins', {
                        get: () => {
                            var p = [
                                {name:'Chrome PDF Plugin',filename:'internal-pdf-viewer',description:'Portable Document Format'},
                                {name:'Chrome PDF Viewer', filename:'mhjfbmdgcfjbbpaeojofohoefgiehjai', description:''},
                                {name:'Native Client',     filename:'internal-nacl-plugin',  description:''}
                            ];
                            p.__proto__ = PluginArray.prototype;
                            return p;
                        }
                    });
                    // 4. Notification.permission — headless devuelve 'denied'; cambiamos a 'default'
                    try {
                        Object.defineProperty(Notification, 'permission', {
                            get: () => 'default'
                        });
                    } catch(e) {}
                    // 5. navigator.languages — idioma de Argentina
                    Object.defineProperty(navigator, 'languages', {
                        get: () => ['es-AR', 'es', 'en-US', 'en']
                    });
                    // 6. navigator.platform — Windows (coherente con el User-Agent)
                    Object.defineProperty(navigator, 'platform', {
                        get: () => 'Win32'
                    });
                """
            })
        except Exception as _cdp_err:
            pass   # si la versión de chromedriver no soporta CDP, ignoramos

        return driver

    # ── Sesión (cookies + localStorage) ──────────────────────────────────────

    def _save_session(self, driver) -> None:
        """Serializa cookies y localStorage a disco."""
        try:
            cookies = driver.get_cookies()
            try:
                ls = driver.execute_script(
                    "try { return Object.fromEntries(Object.entries(localStorage)); }"
                    " catch(e) { return {}; }"
                ) or {}
            except Exception:
                ls = {}
            state = {"cookies": cookies, "localStorage": ls}
            with open(self.session_path, "w") as f:
                json.dump(state, f)
            logger.info("[%s] Sesión guardada (%d cookies).", self.fuente, len(cookies))
        except Exception as exc:
            logger.error("[%s] Error guardando sesión: %s", self.fuente, exc)

    def _restore_session(self, driver) -> None:
        """
        Carga la sesión guardada en el driver.
        Hay que estar en el dominio correcto antes de agregar cookies,
        por eso primero navegamos a login_origin.
        """
        if not self._has_session():
            return
        try:
            with open(self.session_path) as f:
                state = json.load(f)

            driver.get(self.login_origin)
            time.sleep(1)

            for cookie in state.get("cookies", []):
                # Selenium no acepta cookies con el campo 'sameSite' inválido
                cookie.pop("sameSite", None)
                try:
                    driver.add_cookie(cookie)
                except Exception:
                    pass  # cookie de subdominio o formato inválido — no es fatal

            ls = state.get("localStorage", {})
            if ls:
                driver.execute_script(
                    "Object.entries(arguments[0]).forEach(([k,v]) => {"
                    "  try { localStorage.setItem(k, v); } catch(e) {}"
                    "});",
                    ls,
                )
            logger.debug("[%s] Sesión restaurada.", self.fuente)
        except Exception as exc:
            logger.warning("[%s] Error restaurando sesión: %s", self.fuente, exc)

    # ── Entrada principal (async → thread pool) ───────────────────────────────

    async def run(self, config: dict) -> ScraperResult:
        """
        Punto de entrada async del scheduler.
        Selenium es síncrono; lo corremos en un thread pool para no bloquear
        el event loop de FastAPI/APScheduler.
        """
        from scrapers_db import upsert_scraper_status

        # WebDriver remoto (opcional): stash para _create_driver, que no recibe
        # `config`. Sin efecto si el banco no expone estos campos en su config
        # (scraper_credentials.py) — quedan como string/False vacíos.
        self._remote_url      = (config.get("webdriver_remote_url") or "").strip()
        self._remote_profile  = (config.get("webdriver_profile_dir") or "").strip()
        self._remote_attach   = (config.get("webdriver_attach") or "").strip() if self._remote_url else ""
        self._local_attach    = str(config.get("chrome_local_aparte", "")).strip().lower() in (
            "1", "true", "on", "yes", "sí", "si",
        )
        self._remote_headless = str(config.get("webdriver_headless", "")).strip().lower() in (
            "1", "true", "on", "yes", "sí", "si",
        )

        now_iso = datetime.utcnow().isoformat()
        upsert_scraper_status(self.fuente, estado="running", ultimo_run=now_iso)

        loop   = asyncio.get_event_loop()
        ctx    = contextvars.copy_context()
        result = await loop.run_in_executor(None, ctx.run, self._run_sync, config)

        last_log = "\n".join(result.log_lines) if result.log_lines else None

        if result.error:
            estado = "session_expired" if result.session_expired else "error"
            upsert_scraper_status(
                self.fuente, estado=estado, error_msg=result.error, last_log=last_log,
            )
        else:
            upsert_scraper_status(
                self.fuente,
                estado="ok",
                ultimo_ok=datetime.utcnow().isoformat(),
                error_msg=None,
                last_log=last_log,
            )
            self._persist_saldos(result.saldos)

        return result

    def _save_error_screenshot(self, driver) -> None:
        """
        Guarda un PNG de la pantalla al momento de un error de scraping — pensado
        para debuggear prompts de Akamai/captcha que a veces bloquean el login
        (AMEX/BBVA). get_screenshot_as_png() funciona igual en el driver local
        (Chrome headless en el container) que en el WebDriver remoto (Mac), sin
        diferencia de código. Un solo archivo por fuente — se sobreescribe en
        cada falla nueva, no hay historial.
        """
        try:
            os.makedirs(_screenshots_dir(), exist_ok=True)
            path = os.path.join(_screenshots_dir(), f"{self.fuente}.png")
            png = driver.get_screenshot_as_png()
            with open(path, "wb") as f:
                f.write(png)
            logger.info("[%s] Captura de error guardada (%d bytes)", self.fuente, len(png))
        except Exception as exc:
            logger.warning("[%s] No se pudo guardar la captura de error: %s", self.fuente, exc)

    def _clear_error_screenshot(self) -> None:
        """Borra la captura de un error previo tras un run exitoso — ya no aplica."""
        try:
            path = os.path.join(_screenshots_dir(), f"{self.fuente}.png")
            if os.path.exists(path):
                os.remove(path)
        except Exception:
            pass

    def _run_sync(self, config: dict) -> ScraperResult:
        """Núcleo síncrono: crea driver, restaura sesión, loguea si es necesario, scrapea."""
        driver = None
        log: list[str] = []

        def _log(msg: str) -> None:
            logger.info("[%s] %s", self.fuente, msg)
            log.append(msg)

        try:
            _log("Iniciando WebDriver…")
            driver = self._create_driver()

            # Si este scraper no persiste sesión, borrar cualquier archivo stale
            # antes de intentar nada — así no se restauran cookies vencidas.
            if not self.save_session:
                self.clear_session()

            # Intentar restaurar sesión y verificar validez
            has_session = self._has_session()
            _log(f"Sesión guardada en disco: {'sí' if has_session else 'no'}")

            if has_session:
                _log("Restaurando cookies desde sesión guardada…")
                self._restore_session(driver)
                _log("Verificando validez de sesión…")
                session_ok = self.check_session(driver)
                _log(f"Sesión válida: {'sí' if session_ok else 'no — se hará login'}")
            else:
                session_ok = False
                _log("Sin sesión previa — se hará login")

            if not session_ok:
                _log("Iniciando login…")
                self.do_login(driver, config)
                _log("Login completado")

            _log("Iniciando scraping de movimientos…")
            result = self.scrape(driver, config)
            result.log_lines = log + result.log_lines

            # Persistir sesión actualizada (si el scraper lo permite)
            if self.save_session:
                self._save_session(driver)
                _log(f"Sesión guardada. Movimientos encontrados: {len(result.movimientos)}")
            else:
                self.clear_session()   # borrar cualquier sesión stale que pudiera existir
                _log(f"Sesión no persistida (save_session=False). Movimientos encontrados: {len(result.movimientos)}")

            logger.info(
                "[%s] OK — %d movimientos, saldos: %s",
                self.fuente, len(result.movimientos), result.saldos,
            )
            self._clear_error_screenshot()
            return result

        except Exception as exc:
            logger.exception("[%s] Error en scraper: %s", self.fuente, exc)
            log.append(f"ERROR: {exc}")
            if driver:
                self._save_error_screenshot(driver)
            return ScraperResult(fuente=self.fuente, error=str(exc), log_lines=log)
        finally:
            if driver:
                self._close_driver(driver)

    # ── Persistencia de saldos ────────────────────────────────────────────────

    @staticmethod
    def _persist_saldos(saldos: dict) -> None:
        try:
            from scrapers_db import _conn
            with _conn() as conn:
                today = datetime.now().strftime("%Y-%m-%d")
                for fuente, vals in saldos.items():
                    if "saldo_ars" in vals:
                        conn.execute(
                            "UPDATE cuentas SET saldo=?, fecha_actualizacion=? "
                            "WHERE fuente=? AND auto_saldo=1",
                            (vals["saldo_ars"], today, fuente),
                        )
                    if "saldo_usd" in vals:
                        conn.execute(
                            "UPDATE cuentas SET saldo_usd=?, fecha_actualizacion=? "
                            "WHERE fuente=? AND auto_saldo=1",
                            (vals["saldo_usd"], today, fuente),
                        )
        except Exception as exc:
            logger.error("Error al persistir saldos: %s", exc)

    # ── Helpers multi-instancia (v0.4.0+) ─────────────────────────────────────

    @staticmethod
    def _fuente_for_product(config: dict, product_key: str,
                            default_fuente: str) -> str:
        """
        Devuelve la `fuente` que el scraper debe emitir para un producto dado.

        Resuelve a partir de `config["__cuentas__"]` (lista de cuentas mapeadas
        por el scheduler).  Para scrapers single-product (AMEX, Galicia, MP),
        `product_key="main"` matchea cualquier cuenta sin product_key específico.

        Si no hay match (o `__cuentas__` no viene en el config — modo legacy
        standalone), devuelve `default_fuente` (la fuente clásica hardcoded
        del scraper, ej. "amex" para AMEX, "mercadopago" para MP).
        """
        cuentas = config.get("__cuentas__") or []
        if not cuentas:
            return default_fuente
        # Match exacto por product_key
        for c in cuentas:
            if (c.get("product_key") or "").upper() == (product_key or "").upper():
                return c.get("fuente") or default_fuente
        # Fallback: si single-product, usar la primera cuenta mapeada
        if len(cuentas) == 1 and (product_key or "").lower() == "main":
            return cuentas[0].get("fuente") or default_fuente
        return default_fuente

    @staticmethod
    def _resumenes_cutoff(config: dict):
        """
        Fecha de corte (date) para el backfill de resúmenes PDF, según el config
        'resumenes_meses' (default 1, clamp 1..24). Se importan los resúmenes con
        fecha de cierre >= cutoff. El cutoff es el día 1 del mes N meses atrás, para
        abarcar el mes completo del límite.
        """
        from datetime import date
        try:
            meses = int(str(config.get("resumenes_meses") or "1").strip())
        except (TypeError, ValueError):
            meses = 1
        meses = max(1, min(meses, 24))
        today = date.today()
        m, y = today.month - meses, today.year
        while m <= 0:
            m += 12
            y -= 1
        return date(y, m, 1)

    # ── Métodos abstractos ────────────────────────────────────────────────────

    @abstractmethod
    def check_session(self, driver) -> bool:
        """
        Navega a una URL protegida y devuelve True si la sesión sigue activa.
        Debe ser síncrono (no async). Timeout razonable: ~15 s.
        """

    @abstractmethod
    def do_login(self, driver, config: dict) -> None:
        """Login completo con credenciales del config. Lanza excepción si falla."""

    @abstractmethod
    def scrape(self, driver, config: dict) -> ScraperResult:
        """Con sesión activa, raspa todos los productos. Devuelve movimientos y saldos."""

    # ── Helpers de Selenium ───────────────────────────────────────────────────

    @staticmethod
    def wait_for(driver, css_selector: str, timeout: int = 15):
        """Espera a que aparezca un elemento CSS. Lanza TimeoutException si no aparece."""
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait
        from selenium.webdriver.support import expected_conditions as EC
        return WebDriverWait(driver, timeout).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, css_selector))
        )

    @staticmethod
    def wait_visible(driver, css_selector: str, timeout: int = 15):
        """
        Espera y devuelve el PRIMER elemento visible+habilitado que matchea el
        selector. A diferencia de wait_for (que usa presence y devuelve el primer
        match del DOM), evita devolver duplicados OCULTOS — ej. cuando coexisten
        un form legacy y uno de SPA con el mismo campo — que al interactuar dan
        'element not interactable'. Lanza TimeoutException si ninguno es visible.
        """
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait

        def first_visible(d):
            for el in d.find_elements(By.CSS_SELECTOR, css_selector):
                try:
                    if el.is_displayed() and el.is_enabled():
                        return el
                except Exception:
                    pass
            return False

        return WebDriverWait(driver, timeout).until(first_visible)

    @staticmethod
    def wait_for_any(driver, selectors: list[str], timeout: int = 15):
        """
        Espera a que aparezca CUALQUIERA de los selectores CSS dados.
        Devuelve el texto del selector que matcheó primero.
        """
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait

        combined = ", ".join(selectors)

        def any_present(d):
            for sel in selectors:
                try:
                    el = d.find_element(By.CSS_SELECTOR, sel)
                    if el:
                        return sel
                except Exception:
                    pass
            return False

        return WebDriverWait(driver, timeout).until(any_present)

    @staticmethod
    def find(driver, css_selector: str):
        """Busca un elemento CSS. Devuelve el elemento o None si no existe."""
        from selenium.webdriver.common.by import By
        try:
            return driver.find_element(By.CSS_SELECTOR, css_selector)
        except Exception:
            return None

    @staticmethod
    def find_all(driver, css_selector: str) -> list:
        """Devuelve todos los elementos que matchean el selector CSS."""
        from selenium.webdriver.common.by import By
        try:
            return driver.find_elements(By.CSS_SELECTOR, css_selector)
        except Exception:
            return []

    # ── Helpers de parsing ────────────────────────────────────────────────────

    @staticmethod
    def parse_amount(text: str) -> float:
        """
        Parsea importe en formato argentino a float.
        Positivo = egreso, negativo = crédito/ingreso.

        Ejemplos:
          "1.234,56"   → 1234.56
          "$ 1.234,56" → 1234.56
          "-100,00"    → -100.0
          "CR 500,00"  → -500.0
        """
        if not text:
            return 0.0
        t = text.strip()
        is_credit = bool(re.search(r"\bCR\b", t, re.IGNORECASE))
        t = re.sub(r"(CR|USD|US\$|\$|ARS)", "", t, flags=re.IGNORECASE).strip()
        negative = t.startswith("-")
        t = t.lstrip("+-").strip()
        has_dot   = "." in t
        has_comma = "," in t
        if has_dot and has_comma:
            if t.rfind(",") > t.rfind("."):
                t = t.replace(".", "").replace(",", ".")
            else:
                t = t.replace(",", "")
        elif has_comma:
            t = t.replace(",", ".")
        try:
            val = float(t)
        except ValueError:
            return 0.0
        if negative or is_credit:
            val = -val
        return val

    @staticmethod
    def parse_date_ar(text: str) -> Optional[str]:
        """Parsea DD/MM/YYYY o DD/MM/YY a ISO YYYY-MM-DD. Devuelve None si falla."""
        if not text:
            return None
        m = re.match(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})$", text.strip())
        if not m:
            return None
        day, month, year = m.group(1), m.group(2), m.group(3)
        if len(year) == 2:
            year = "20" + year
        try:
            from datetime import date
            return date(int(year), int(month), int(day)).isoformat()
        except ValueError:
            return None
