"""
Scraper AMEX Argentina — Selenium.

Flujo:
  1. Login en www.americanexpress.com/es-ar/account/login  (React SPA)
  2. Navegar al portal legacy global.americanexpress.com   (JSP server-side)
  3. Para cada producto de tarjeta (sorted_index 0 y 1):
       • Cargar la página de movimientos
       • Parsear secciones txnsCard0 / txnsCard1 / txnsCard2  (por cardholder)
       • Extraer fecha, descripción, monto, moneda

Estructura de la tabla de movimientos (ver samples/Amex Table.html):
  col 0 — fecha          <td id="{timestamp_ms}" class="inline_trans3">
  col 1 — descripción    <td class='desc'>
  col 2 — ARS pagos      <td class='amountPadding ar_bgroundcolor'>
  col 3 — ARS cargos     <td class='amountPadding'>
  col 4 — USD pagos      <td class='amountPadding ar_bgroundcolor'>
  col 5 — USD cargos     <td class='amountPadding'>

Filas en USD tienen la clase CSS adicional 'dollarText' en el <tr>.
"""

import logging
import re
import time
from datetime import datetime, timezone
from typing import Optional

from .base import BaseScraper, MovimientoRaw, ScraperResult

logger = logging.getLogger(__name__)

_LOGIN_URL = "https://www.americanexpress.com/es-ar/account/login"
_HOME_URL = "https://www.americanexpress.com/es-ar/"

_ACCOUNT_SUMMARY = (
    "https://global.americanexpress.com/myca/intl/acctsumm/canlac/"
    "accountSummary.do?request_type=&Face=es_AR"
)

_STATEMENTS_PAGE = "https://global.americanexpress.com/statements"

_STATEMENT_URL = (
    "https://global.americanexpress.com/myca/intl/estatement/canlac/"
    "statement.do?request_type=&Face=es_AR&BPIndex=0&sorted_index={idx}"
)

# sorted_index → código interno de tarjeta (almacenado en movimientos_raw.tarjeta)
_CARD_PRODUCTS = [
    {"idx": "0", "tarjeta": "platinum_card",   "nombre": "The Platinum Card"},
    {"idx": "1", "tarjeta": "platinum_credit", "nombre": "The Platinum Credit Card"},
]

# Non-breaking space que Selenium devuelve cuando el HTML tiene &nbsp;
_NBSP = "\xa0"

# Detecta el número de cuota en la descripción: "3/12", "01/6", "03/24", etc.
_CUOTA_RE = re.compile(r"\b(\d{1,2}/\d{1,3})\b")

# ── OTP (código de verificación por mail/SMS en el login) ─────────────────────
# Input donde AMEX pide el código (heurístico: la SPA cambia ids seguido).
_OTP_INPUT_SEL = (
    "input[autocomplete='one-time-code'], "
    "input[name*='otp' i], input[id*='otp' i], "
    "input[name*='code' i], input[id*='code' i], "
    "input[name*='codigo' i], input[id*='codigo' i], "
    "input[name*='verif' i], input[id*='verif' i]"
)
# Textos de la pantalla de verificación (elección de canal o ingreso del código).
_OTP_TEXT_HINTS = (
    "código de verificación", "codigo de verificacion", "código de seguridad",
    "codigo de seguridad", "código único", "codigo unico", "código temporal",
    "verificá tu identidad", "verifica tu identidad", "verificar tu identidad",
    "confirmá tu identidad", "confirma tu identidad",
    "verification code", "one-time", "verify your identity",
)
_OUTLOOK_DEFAULT_URL = "https://outlook.live.com/mail/0/"
_OTP_SENDER_DEFAULT  = "american express, amex"
# Código "anclado" a la palabra código/code; si no, cualquier número de 6 dígitos.
_OTP_CODE_ANCHORED_RE = re.compile(r"(?:c[oó]digo|code)\D{0,60}?(\d{4,8})\b", re.IGNORECASE)
_OTP_CODE_RE          = re.compile(r"(?<![\d.,$])(\d{6})(?![\d.,])")


class _OtpUnavailable(Exception):
    """No se pudo obtener el OTP automáticamente (Outlook no logueado, timeout, etc.)."""


class AmexScraper(BaseScraper):
    fuente       = "amex"
    nombre       = "AMEX Argentina"
    login_origin = "https://www.americanexpress.com"
    # save_session = True (default): se cachean las cookies entre runs. Si la
    # sesión sigue viva, check_session la detecta y se SALTEA el login entero
    # (camino "tibio") — esto es lo que hace que headless funcione, porque no hay
    # challenge de login que resolver. Sin sesión, do_login entra siempre por
    # la home y el botón "Ingresar" (ver _login_via_home).

    # ── WebDriver remoto (Mac) ────────────────────────────────────────────────
    # AMEX usa Akamai Bot Manager, que rechaza el fingerprint del Chromium de
    # Alpine del contenedor (probado: ni el login manual pasa). Si se configura
    # `webdriver_remote_url` (un Selenium server corriendo en una Mac de la LAN
    # con Chrome real), el browser corre EN LA MAC con su fingerprint genuino,
    # manejado por red — toda la lógica de scraping sigue acá. La creación del
    # driver (remoto vs. Chromium local) vive en BaseScraper — la comparte con
    # BBVA, que tiene el mismo problema de Akamai.

    # ── Verificación de sesión ────────────────────────────────────────────────

    def check_session(self, driver) -> bool:
        """
        Navega al portal legacy. Si la sesión cacheada sigue viva, llega al
        account summary (div#middleContentHeader) y devolvemos True → se saltea
        el login. Si no, redirige al login (y do_login reusa esa página sin
        re-navegar). Esto es lo que permite que headless funcione con sesión tibia.
        """
        try:
            logger.info("[amex] check_session: navegando al portal legacy")
            driver.get(_ACCOUNT_SUMMARY)
            time.sleep(3)
            current_url = driver.current_url
            logger.info("[amex] check_session: URL tras navegación = %s", current_url[:100])
            el = self.find(
                driver,
                "div#middleContentHeader, div#summaryWrap, "
                "select#cardAccount, div#leftNav",
            )
            logger.info(
                "[amex] check_session: elemento portal encontrado = %s%s",
                el is not None,
                f" (title={driver.title[:60]!r})" if not el else "",
            )
            ok = el is not None
            if not ok:
                # Sesión cacheada vencida/inválida → limpiarla para que el próximo
                # run vaya frío (headful) y re-loguee, en vez de reintentar headless
                # contra un login que Akamai bloquea.
                try:
                    self.clear_session()
                    logger.info("[amex] check_session: sesión cacheada inválida — limpiada")
                except Exception:
                    pass
            return ok
        except Exception as exc:
            logger.debug("[amex] check_session error: %s", exc)
            return False

    # ── Login ─────────────────────────────────────────────────────────────────

    # ── Helpers robustos de interacción ───────────────────────────────────────

    @staticmethod
    def _find_visible(driver, css_selector: str):
        """Devuelve el primer elemento visible+habilitado que matchea, o None."""
        from selenium.webdriver.common.by import By
        for el in driver.find_elements(By.CSS_SELECTOR, css_selector):
            try:
                if el.is_displayed() and el.is_enabled():
                    return el
            except Exception:
                pass
        return None

    @staticmethod
    def _type_into(driver, el, value: str) -> None:
        """
        Escribe en un input con scroll-into-view previo y fallback JS si Selenium
        lo reporta no interactuable (setea value + dispara input/change para que
        un SPA registre el cambio).
        """
        from selenium.common.exceptions import (
            ElementNotInteractableException,
            InvalidElementStateException,
        )
        try:
            driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
        except Exception:
            pass
        try:
            el.clear()
            el.send_keys(value)
        except (ElementNotInteractableException, InvalidElementStateException):
            driver.execute_script(
                "arguments[0].value=arguments[1];"
                "arguments[0].dispatchEvent(new Event('input',{bubbles:true}));"
                "arguments[0].dispatchEvent(new Event('change',{bubbles:true}));",
                el, value,
            )

    @staticmethod
    def _click_el(driver, el) -> None:
        """Click con scroll-into-view previo y fallback a click vía JS."""
        from selenium.common.exceptions import (
            ElementNotInteractableException,
            ElementClickInterceptedException,
        )
        try:
            driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
        except Exception:
            pass
        try:
            el.click()
        except (ElementNotInteractableException, ElementClickInterceptedException):
            driver.execute_script("arguments[0].click();", el)

    @staticmethod
    def _human_type(el, text: str) -> None:
        """Tipea carácter por carácter con delays variables (humano). Akamai
        mide la cadencia de tipeo; el send_keys de golpe es señal de bot."""
        import random
        for ch in text:
            el.send_keys(ch)
            time.sleep(random.uniform(0.05, 0.16))

    @staticmethod
    def _human_click(driver, el) -> None:
        """Mueve el puntero al elemento, pausa (hover) y clickea. Genera la
        entropía de mouse que el sensor de Akamai (bmak) espera de un humano —
        sin esto, el login automático queda trabado aunque sea Chrome real."""
        import random
        from selenium.webdriver.common.action_chains import ActionChains
        try:
            ActionChains(driver).move_to_element(el).pause(
                random.uniform(0.25, 0.7)
            ).perform()
        except Exception:
            try:
                driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
            except Exception:
                pass
        time.sleep(random.uniform(0.1, 0.3))
        try:
            el.click()
        except Exception:
            driver.execute_script("arguments[0].click();", el)

    def _login_via_home(self, driver) -> bool:
        """Abre la home de AMEX AR, se queda unos segundos (mouse + scroll) y
        hace clic en "Ingresar". Devuelve True si quedó en la página de login;
        False si no encontró el botón (el que llama navega directo)."""
        import random
        from selenium.webdriver.common.by import By
        try:
            logger.info("[amex] do_login: entrando por la home %s", _HOME_URL)
            driver.get(_HOME_URL)
            time.sleep(random.uniform(3.5, 5.5))
            # Pasear el puntero por el menú y bajar/subir un poco la página.
            menu = driver.find_elements(By.CSS_SELECTOR, "header a, nav a")[:6]
            self._wiggle_mouse(driver, menu)
            for dy in (random.randint(250, 450), -random.randint(250, 450)):
                driver.execute_script("window.scrollBy(0, arguments[0]);", dy)
                time.sleep(random.uniform(0.8, 1.6))

            # El botón "Ingresar" de la barra de arriba (id estable en la home);
            # después, cualquier link visible a /account/login que no sea @Work.
            boton = self._find_visible(driver, "a#gnav_login, a#gnav_login_mobile") \
                or self._find_visible(driver, "a[href*='/es-ar/account/login']")
            if boton is None:
                for el in driver.find_elements(
                    By.XPATH,
                    "//a[normalize-space()='Ingresar' or normalize-space()='Iniciar sesión']"
                    " | //button[normalize-space()='Ingresar' or normalize-space()='Iniciar sesión']",
                ):
                    try:
                        if el.is_displayed():
                            boton = el
                            break
                    except Exception:
                        pass
            if boton is None:
                logger.info("[amex] do_login: no encontré 'Ingresar' en la home (URL=%s)",
                            (driver.current_url or "")[:80])
                return False
            logger.info("[amex] do_login: clic en 'Ingresar' de la home")
            self._human_click(driver, boton)
            # Esperar a llegar al login (puede abrir un menú en vez de navegar:
            # en ese caso, buscar el link de login que apareció y clickearlo).
            deadline = time.time() + 12
            while time.time() < deadline:
                if "account/login" in (driver.current_url or ""):
                    logger.info("[amex] do_login: en login vía home")
                    return True
                if self._find_visible(driver, "input#eliloUserID, input[name='eliloUserID']"):
                    logger.info("[amex] do_login: formulario de login visible vía home")
                    return True
                time.sleep(0.5)
            logger.info("[amex] do_login: el clic en 'Ingresar' no llevó al login (URL=%s)",
                        (driver.current_url or "")[:80])
            return False
        except Exception as exc:
            logger.info("[amex] do_login: entrada por la home falló (%s)", exc)
            return False

    @staticmethod
    def _wiggle_mouse(driver, elements) -> None:
        """Pasea el puntero por varios elementos con pausas para alimentar el
        sensor de comportamiento de Akamai antes de interactuar."""
        import random
        from selenium.webdriver.common.action_chains import ActionChains
        a = ActionChains(driver)
        moved = False
        for el in elements:
            if el is None:
                continue
            try:
                a.move_to_element(el).pause(random.uniform(0.2, 0.6))
                moved = True
            except Exception:
                pass
        if moved:
            try:
                a.perform()
            except Exception:
                pass

    @staticmethod
    def _react_set_input(driver, element_id: str, value: str) -> None:
        """Escribe en un input controlado por React usando el setter nativo."""
        driver.execute_script("""
            var el = document.getElementById(arguments[0]);
            if (!el) return;
            el.focus();
            var setter = Object.getOwnPropertyDescriptor(
                window.HTMLInputElement.prototype, 'value'
            ).set;
            setter.call(el, arguments[1]);
            el.dispatchEvent(new Event('input', {bubbles: true}));
            el.dispatchEvent(new Event('change', {bubbles: true}));
        """, element_id, value)

    # ── Detección de captcha (Akamai/reCAPTCHA) ───────────────────────────────
    # No se automatiza la resolución (fuera de alcance): sólo se detecta y se
    # avisa por push para que el usuario lo resuelva a mano: en la Mac del
    # WebDriver remoto o en el navegador en vivo (Chrome local aparte).
    _CAPTCHA_SEL = (
        "iframe[src*='recaptcha' i], iframe[title*='recaptcha' i], "
        "iframe[title*='robot' i], iframe[src*='hcaptcha' i]"
    )

    def _captcha_present(self, driver) -> bool:
        from selenium.webdriver.common.by import By
        try:
            for el in driver.find_elements(By.CSS_SELECTOR, self._CAPTCHA_SEL):
                if el.is_displayed():
                    return True
        except Exception:
            pass
        try:
            body_text = (driver.execute_script("return document.body.innerText || '';") or "").lower()
            if any(p in body_text for p in ("no soy un robot", "i'm not a robot", "i am not a robot")):
                return True
        except Exception:
            pass
        return False

    def _donde_resolver(self) -> str:
        """Dónde está la ventana para resolver a mano, según el modo del run."""
        if self.visor_activo():
            return "en el navegador en vivo (tocá este aviso)"
        return "en la ventana de Chrome de la Mac"

    def _notify_captcha_manual(self) -> None:
        """Avisa por push que AMEX pidió un captcha en el login. Solo tiene
        sentido si hay una ventana que el usuario pueda tocar: el Chrome de la
        Mac (WebDriver remoto) o el navegador en vivo (Chrome local aparte)."""
        self._notify_manual(
            "🔒 AMEX pide verificación",
            "Apareció un captcha \"no soy un robot\" en el login — resolvelo a mano "
            f"{self._donde_resolver()}. Esperamos hasta 4 min.",
            "captcha",
        )

    def _notify_manual(self, title: str, body: str, what: str) -> None:
        """Push a todas las suscripciones pidiendo una acción manual. Solo con
        una ventana a mano: WebDriver remoto (Mac) o navegador en vivo; en ese
        caso el aviso abre el visor."""
        if not getattr(self, "_remote_url", "") and not self.visor_activo():
            return
        try:
            from routes.push import list_subscriptions, send_push
            subs = list_subscriptions()
            if not subs:
                logger.warning("[amex] %s detectado pero sin suscripciones push — no se pudo avisar", what)
                return
            url = f"/visor/{self.fuente}" if self.visor_activo() else "/"
            ok, dead = send_push(subs, title, body, url)
            logger.info("[amex] aviso de %s enviado a %d suscripción(es)", what, ok)
            if dead:
                from db import _conn
                with _conn() as conn:
                    for ep in dead:
                        conn.execute("DELETE FROM push_subscriptions WHERE endpoint=?", (ep,))
        except Exception as exc:
            logger.warning("[amex] error notificando %s: %s", what, exc)

    def _login_diag(self, driver) -> str:
        """Captura diagnóstico del estado del browser para errores de login."""
        from selenium.webdriver.common.by import By
        parts = [
            f"URL: {driver.current_url[:120]}",
            f"Título: {driver.title[:80]!r}",
        ]
        try:
            inputs = driver.find_elements(By.CSS_SELECTOR, "input")
            for inp in inputs[:10]:
                attrs = {a: inp.get_attribute(a) for a in ("id", "name", "type", "autocomplete") if inp.get_attribute(a)}
                vis = "visible" if inp.is_displayed() else "oculto"
                parts.append(f"  <input {attrs}> [{vis}]")
            btns = driver.find_elements(By.CSS_SELECTOR, "button")
            for btn in btns[:6]:
                bid = btn.get_attribute("id") or ""
                btype = btn.get_attribute("type") or ""
                btxt = (btn.text or "")[:30]
                vis = "visible" if btn.is_displayed() else "oculto"
                parts.append(f"  <button id={bid!r} type={btype!r}> {btxt!r} [{vis}]")
            iframes = driver.find_elements(By.TAG_NAME, "iframe")
            if iframes:
                parts.append(f"  iframes: {len(iframes)}")
        except Exception as exc:
            parts.append(f"  (error capturando DOM: {exc})")
        return "\n".join(parts)

    def do_login(self, driver, config: dict) -> None:
        """
        Login en la SPA React de AMEX AR.

        La página renderiza los inputs ~2-3 s después de la carga inicial.
        Algunos flows muestran usuario y contraseña en pantallas separadas
        (botón «Continuar» entre ambas); este código lo maneja.
        """
        from selenium.common.exceptions import TimeoutException

        # Entrar por la home y llegar al login con el botón "Ingresar", como una
        # persona. Si el primer contacto con el sitio es el formulario y el envío
        # llega a los pocos segundos, Akamai bloquea en silencio ("Acceso seguro"
        # no reacciona) — pasó igual en la Mac y en el Pi. Entrando por la home,
        # el sensor junta señales (tiempo, mouse, scroll) antes del login.
        if not self._login_via_home(driver):
            logger.info("[amex] do_login: navegando directo a %s", _LOGIN_URL)
            driver.get(_LOGIN_URL)

        # ── Usuario ───────────────────────────────────────────────────────────
        _user_sel = (
            "input#eliloUserID, input[name='eliloUserID'], "
            "input[type='email'][autocomplete='username']"
        )
        logger.info("[amex] do_login: esperando campo de usuario…")
        try:
            user_el = self.wait_visible(driver, _user_sel, timeout=20)
        except TimeoutException:
            diag = self._login_diag(driver)
            logger.error("[amex] do_login: campo usuario no encontrado\n%s", diag)
            raise TimeoutException(
                f"Campo usuario no encontrado tras 20s.\n{diag}"
            )
        # ── Ingresar usuario con eventos de teclado reales ────────────────────
        # send_keys dispara keydown/input reales que React e InAuth detectan
        # (el setter JS de React no genera eventos de teclado → InAuth lo marca
        # como bot). En el Chrome real (driver remoto) esto es lo que pasa.
        logger.info("[amex] do_login: campo usuario — mouse humano + tipeo con cadencia")
        self._wiggle_mouse(driver, [user_el])
        self._human_click(driver, user_el)
        user_el.clear()
        self._human_type(user_el, config["usuario"])
        time.sleep(0.4)

        # ── Botón «Continuar» (si el flow separa usuario y contraseña) ────────
        pwd_visible = self._find_visible(
            driver,
            "input#eliloPassword, input[name='eliloPassword'], "
            "input[type='password']",
        )
        logger.info("[amex] do_login: contraseña visible en pantalla inicial = %s", pwd_visible is not None)
        if not pwd_visible:
            cont_btn = self._find_visible(
                driver,
                "button#loginSubmit, button[type='submit']",
            )
            if cont_btn:
                logger.info("[amex] do_login: haciendo click en Continuar (flow 2 pantallas)")
                self._click_el(driver, cont_btn)
                time.sleep(2)

        # ── Contraseña ────────────────────────────────────────────────────────
        _pwd_sel = (
            "input#eliloPassword, input[name='eliloPassword'], "
            "input[type='password']"
        )
        logger.info("[amex] do_login: esperando campo de contraseña…")
        try:
            pass_el = self.wait_visible(driver, _pwd_sel, timeout=15)
        except TimeoutException:
            diag = self._login_diag(driver)
            logger.error("[amex] do_login: campo contraseña no encontrado\n%s", diag)
            raise TimeoutException(
                f"Campo contraseña no encontrado tras 15s.\n{diag}"
            )
        logger.info("[amex] do_login: campo contraseña — mouse humano + tipeo con cadencia")
        self._human_click(driver, pass_el)
        pass_el.clear()
        self._human_type(pass_el, config["password"])
        time.sleep(0.4)

        # ── Verificar valores ─────────────────────────────────────────────────
        typed_user, typed_pwd = driver.execute_script(
            "return [document.getElementById('eliloUserID')?.value||'',"
            "document.getElementById('eliloPassword')?.value||''];"
        )
        logger.info(
            "[amex] do_login: valores en campos — usuario=%d chars, password=%d chars",
            len(typed_user), len(typed_pwd),
        )

        # ── Submit ────────────────────────────────────────────────────────────
        _submit_sel = "button#loginSubmit, button[type='submit'], input[type='submit']"
        try:
            submit = self.wait_visible(driver, _submit_sel, timeout=10)
        except TimeoutException:
            diag = self._login_diag(driver)
            logger.error("[amex] do_login: botón submit no encontrado\n%s", diag)
            raise TimeoutException(
                f"Botón submit no encontrado tras 10s.\n{diag}"
            )
        logger.info("[amex] do_login: hover + click humano en Submit…")
        self._wiggle_mouse(driver, [submit])
        self._human_click(driver, submit)

        # ── Chequeo intermedio post-submit ────────────────────────────────────
        time.sleep(8)
        post_url = driver.current_url
        logger.info("[amex] do_login: URL 8s post-submit = %s", post_url[:120])
        _post_submit_info = ""
        if "login" in post_url.lower():
            post_diag = driver.execute_script("""
                var out = {};
                var errs = document.querySelectorAll(
                    '[class*="error"], [class*="Error"], [data-testid*="error"], '
                    + '[role="alert"], .alert, .notification'
                );
                var msgs = [];
                for (var i = 0; i < errs.length; i++) {
                    var t = (errs[i].textContent || '').trim();
                    if (t && t.length < 200) msgs.push(t);
                }
                out.errors = msgs.slice(0, 5);
                var iframes = document.querySelectorAll('iframe');
                var ifs = [];
                for (var j = 0; j < iframes.length; j++) {
                    ifs.push((iframes[j].src || iframes[j].getAttribute('src') || '(sin src)').substring(0, 120));
                }
                out.iframes = ifs;
                var btn = document.getElementById('loginSubmit');
                if (btn) {
                    out.btn_busy = btn.getAttribute('aria-busy');
                    out.btn_disabled = btn.getAttribute('aria-disabled');
                    out.btn_text = (btn.textContent || '').trim().substring(0, 40);
                }
                out.title = document.title;
                out.body_text_snippet = (document.body.innerText || '').substring(0, 500);
                return out;
            """) or {}
            logger.info("[amex] do_login: diagnóstico post-submit = %s", post_diag)
            _post_submit_info = f"\nPost-submit (8s): {post_diag}"

        # ── Esperar portal post-login ─────────────────────────────────────────
        _portal_sel = (
            "div#middleContentHeader, div#leftNav, select#cardAccount, "
            "div[data-module-name='axp-account-summary'], "
            "[data-testid='account-summary']"
        )
        # Poll manual (en vez de wait_for) para poder distinguir un captcha
        # REALMENTE visible (challenge activo) de un iframe de reCAPTCHA oculto
        # (badge inerte que puede estar siempre presente en el DOM aunque no
        # haya challenge) — un simple "presence_of_element_located" daría falso
        # positivo en cada login y dispararía el push de más.
        deadline = time.time() + 45
        captcha_notified = False
        otp_handled = False
        otp_manual = False
        portal_ok = False
        while time.time() < deadline:
            if self.find(driver, _portal_sel) is not None:
                portal_ok = True
                break
            if not otp_handled and self._otp_screen(driver):
                otp_handled = True
                if self._handle_otp(driver, config):
                    deadline = time.time() + 60    # código enviado: esperar el portal
                else:
                    otp_manual = True
                    self.visor_captcha(True)
                    self._notify_manual(
                        "🔑 AMEX pide un código",
                        "AMEX pidió un código de verificación (mail/SMS) y no se pudo "
                        f"leer solo — ingresalo a mano {self._donde_resolver()}.",
                        "OTP",
                    )
                    deadline = time.time() + 300   # dar tiempo a ingresarlo a mano
                continue
            if not captcha_notified and self._captcha_present(driver):
                captcha_notified = True
                logger.warning(
                    "[amex] do_login: captcha visible detectado tras el login — "
                    "avisando por push y esperando resolución manual (hasta 4 min)"
                )
                self.visor_captcha(True)
                self._notify_captcha_manual()
                deadline = time.time() + 240   # dar tiempo a resolverlo a mano
            time.sleep(1)
        self.visor_captcha(False)

        if not portal_ok:
            diag = self._login_diag(driver)
            logger.error("[amex] do_login: portal post-login no cargó\n%s", diag)
            extra = (
                "\nCaptcha detectado y notificado, pero no se resolvió a tiempo."
                if captcha_notified else ""
            )
            if otp_manual:
                extra += "\nAMEX pidió un código OTP que no se pudo leer de Outlook ni se ingresó a mano a tiempo."
            elif otp_handled:
                extra += "\nAMEX pidió un código OTP; se ingresó el leído de Outlook pero el portal no cargó (¿código incorrecto?)."
            raise TimeoutException(
                f"Portal post-login no cargó.{extra}{_post_submit_info}\n{diag}"
            )
        logger.info("[amex] do_login: portal cargado, URL = %s", driver.current_url[:100])
        logger.info("[amex] Login exitoso")

    # ── OTP: código de verificación por mail ──────────────────────────────────
    # Desde 10/2026 AMEX pide, en el login frío, un código que manda por mail o
    # SMS. El Chrome de la Mac (WebDriver remoto) con perfil persistente puede
    # quedar logueado también en Outlook web: abrimos Outlook en otra pestaña
    # del MISMO browser, esperamos el mail nuevo de AMEX y copiamos el código.
    # Sin credenciales nuevas ni app registrada en Microsoft. Si no se puede
    # (Outlook no logueado, timeout), avisamos por push para ingresarlo a mano.

    def _otp_screen(self, driver) -> bool:
        """True si el browser está en la pantalla de verificación por código
        (elección de canal mail/SMS o ingreso del código)."""
        if self._find_visible(driver, _OTP_INPUT_SEL) is not None:
            return True
        try:
            body = (driver.execute_script("return document.body.innerText || '';") or "").lower()
        except Exception:
            return False
        return any(h in body for h in _OTP_TEXT_HINTS)

    def _handle_otp(self, driver, config: dict) -> bool:
        """
        Resuelve la pantalla de OTP leyendo el código de Outlook web.
        Devuelve True si se ingresó un código, False si hay que hacerlo a mano.
        """
        enabled = config.get("otp_outlook", True)
        if str(enabled).strip().lower() in ("", "0", "false", "off", "no"):
            logger.info("[amex] OTP: lectura automática desde Outlook desactivada — se pide ingreso manual")
            return False

        outlook_url = (config.get("otp_outlook_url") or "").strip() or _OUTLOOK_DEFAULT_URL
        senders = [
            x.strip().lower()
            for x in ((config.get("otp_remitente") or "").strip() or _OTP_SENDER_DEFAULT).split(",")
            if x.strip()
        ]
        try:
            timeout = int(str(config.get("otp_timeout") or "").strip() or 180)
        except ValueError:
            timeout = 180

        amex_tab = driver.current_window_handle
        mail_tab = None
        logger.info("[amex] OTP: pantalla de verificación detectada — leyendo el código desde %s", outlook_url)
        logger.info("[amex] OTP: pantalla AMEX = %s",
                    (driver.execute_script("return (document.body.innerText||'').substring(0,400);") or "").replace("\n", " | "))
        try:
            # 1. Abrir Outlook ANTES de pedir el código: foto de los mails de
            #    AMEX que ya están, para reconocer el nuevo.
            driver.switch_to.new_window("tab")
            mail_tab = driver.current_window_handle
            self._outlook_open(driver, outlook_url)
            seen_items, seen_codes = self._outlook_snapshot(driver, senders)
            logger.info("[amex] OTP: Outlook listo — %d mail(s) de AMEX previos en la bandeja", len(seen_items))

            # 2. Volver a AMEX y pedir el código por mail.
            driver.switch_to.window(amex_tab)
            self._otp_request_email(driver)

            # 3. Esperar el mail nuevo y extraer el código.
            driver.switch_to.window(mail_tab)
            code = self._outlook_wait_code(driver, senders, seen_items, seen_codes, timeout)
            logger.info("[amex] OTP: código leído de Outlook (%s…)", code[:2])
        except _OtpUnavailable as exc:
            logger.warning("[amex] OTP: %s", exc)
            self._otp_back_to(driver, amex_tab, mail_tab)
            return False
        except Exception as exc:
            logger.warning("[amex] OTP: error leyendo el código de Outlook: %s", exc, exc_info=True)
            self._otp_back_to(driver, amex_tab, mail_tab)
            return False

        self._otp_back_to(driver, amex_tab, mail_tab)
        try:
            self._otp_submit_code(driver, code)
        except Exception as exc:
            logger.warning("[amex] OTP: no se pudo ingresar el código en AMEX: %s\n%s",
                           exc, self._login_diag(driver))
            return False
        return True

    @staticmethod
    def _otp_back_to(driver, amex_tab, mail_tab) -> None:
        """Cierra la pestaña de Outlook (si quedó abierta) y vuelve a la de AMEX."""
        try:
            if mail_tab and mail_tab in driver.window_handles:
                driver.switch_to.window(mail_tab)
                driver.close()
        except Exception:
            pass
        try:
            driver.switch_to.window(amex_tab)
        except Exception:
            pass

    # ── Lado AMEX ─────────────────────────────────────────────────────────────

    def _otp_request_email(self, driver) -> None:
        """
        Si AMEX ofrece elegir canal (mail / SMS), elige el mail y confirma el
        envío. Si ya muestra el input del código, no hace nada (el código ya
        salió — se lo busca igual en el mail).
        """
        if self._find_visible(driver, _OTP_INPUT_SEL) is not None:
            logger.info("[amex] OTP: AMEX ya pide el código (sin elección de canal)")
            return

        # Opción "mail": radio/label/botón cuyo texto tenga un email enmascarado
        # (s***@outlook.com) o diga correo/e-mail.
        picked = driver.execute_script("""
            var re = /@|correo|e-?mail/i;
            var cands = document.querySelectorAll(
                'label, [role="radio"], [role="option"], [role="button"], button, li, a, input[type="radio"]');
            for (var i = 0; i < cands.length; i++) {
                var el = cands[i];
                if (!(el.offsetWidth || el.offsetHeight || el.getClientRects().length)) continue;
                var txt = (el.innerText || el.value || el.getAttribute('aria-label') || '');
                if (el.tagName === 'INPUT' && el.labels && el.labels.length) txt = el.labels[0].innerText;
                if (!re.test(txt) || txt.length > 200) continue;
                var radio = el.tagName === 'INPUT' ? el : el.querySelector('input[type="radio"]');
                (radio || el).click();
                return txt.trim().substring(0, 80);
            }
            return null;
        """)
        logger.info("[amex] OTP: opción de canal elegida = %r", picked)
        time.sleep(1)

        btn = self._otp_find_button(
            driver, ("enviar", "continuar", "siguiente", "send", "continue", "next"),
        )
        if btn is not None:
            logger.info("[amex] OTP: click en %r para enviar el código", (btn.text or "")[:40])
            self._human_click(driver, btn)
        else:
            logger.info("[amex] OTP: no encontré botón de envío — sigo esperando el input del código")
        try:
            self.wait_visible(driver, _OTP_INPUT_SEL, timeout=25)
        except Exception:
            logger.warning("[amex] OTP: el input del código no apareció tras pedir el envío\n%s",
                           self._login_diag(driver))

    def _otp_find_button(self, driver, words: tuple[str, ...]):
        """Primer botón visible+habilitado cuyo texto contenga alguna de `words`."""
        from selenium.webdriver.common.by import By
        for el in driver.find_elements(
            By.CSS_SELECTOR, "button, input[type='submit'], [role='button']"
        ):
            try:
                if not (el.is_displayed() and el.is_enabled()):
                    continue
                txt = (el.text or el.get_attribute("value") or "").strip().lower()
                if txt and any(w in txt for w in words):
                    return el
            except Exception:
                pass
        return None

    def _otp_submit_code(self, driver, code: str) -> None:
        """Escribe el código en AMEX (un input, o un input por dígito), tilda
        "recordar este dispositivo" si existe, y confirma."""
        from selenium.webdriver.common.by import By

        boxes = [
            el for el in driver.find_elements(By.CSS_SELECTOR, "input")
            if el.get_attribute("maxlength") == "1" and el.is_displayed()
        ]
        if len(boxes) >= len(code):
            logger.info("[amex] OTP: ingresando código en %d casillas", len(boxes))
            for el, ch in zip(boxes, code):
                self._human_click(driver, el)
                el.send_keys(ch)
        else:
            inp = self.wait_visible(driver, _OTP_INPUT_SEL, timeout=10)
            self._human_click(driver, inp)
            inp.clear()
            self._human_type(inp, code)
        time.sleep(0.5)

        # "Recordar este dispositivo" → menos OTPs en los próximos logins.
        driver.execute_script("""
            var re = /record|recuerd|remember|confi|trust/i;
            var boxes = document.querySelectorAll('input[type="checkbox"]');
            for (var i = 0; i < boxes.length; i++) {
                var b = boxes[i];
                var lbl = (b.labels && b.labels.length) ? b.labels[0].innerText : (b.getAttribute('aria-label') || '');
                if (re.test(lbl) && !b.checked) b.click();
            }
        """)

        btn = self._otp_find_button(
            driver, ("verificar", "confirmar", "continuar", "ingresar", "enviar",
                     "verify", "confirm", "continue", "submit"),
        ) or self._find_visible(driver, "button[type='submit'], input[type='submit']")
        if btn is None:
            raise RuntimeError("no encontré el botón para confirmar el código")
        logger.info("[amex] OTP: confirmando código con %r", (btn.text or "")[:40])
        self._human_click(driver, btn)

    # ── Lado Outlook web ──────────────────────────────────────────────────────

    _OUTLOOK_LIST_SEL = "div[role='listbox'] div[role='option'], div[role='option'][data-convid]"

    def _outlook_open(self, driver, url: str) -> None:
        """Carga Outlook web y espera la lista de mails. Si redirige al login de
        Microsoft, el perfil de Chrome de la Mac no está logueado en Outlook."""
        driver.get(url)
        deadline = time.time() + 45
        while time.time() < deadline:
            cur = (driver.current_url or "").lower()
            if any(h in cur for h in ("login.live.com", "login.microsoftonline.com", "signup.live.com")) \
                    or "microsoft.com/es-ar/microsoft-365/outlook" in cur:
                raise _OtpUnavailable(
                    "Outlook no tiene sesión en el Chrome de la Mac. Abrí Chrome con el perfil "
                    "configurado en 'WebDriver remoto — Perfil Chrome', entrá a Outlook una vez "
                    "y tildá 'Mantener la sesión iniciada'."
                )
            if self.find(driver, self._OUTLOOK_LIST_SEL) is not None:
                time.sleep(1)
                return
            time.sleep(1)
        raise _OtpUnavailable(f"Outlook web no cargó la bandeja en 45s (URL: {driver.current_url[:100]})")

    def _outlook_items(self, driver, senders: list[str]) -> list[str]:
        """Texto (aria-label + texto visible) de los mails de la lista que
        parecen de AMEX, de arriba (más nuevo) hacia abajo."""
        texts = driver.execute_script("""
            var out = [];
            var items = document.querySelectorAll(arguments[0]);
            for (var i = 0; i < items.length && i < 40; i++) {
                out.push(((items[i].getAttribute('aria-label') || '') + ' \\n ' + (items[i].innerText || '')));
            }
            return out;
        """, self._OUTLOOK_LIST_SEL) or []
        return [t for t in texts if any(s in t.lower() for s in senders)]

    @staticmethod
    def _otp_codes(text: str) -> list[str]:
        codes = _OTP_CODE_ANCHORED_RE.findall(text)
        return codes or _OTP_CODE_RE.findall(text)

    def _outlook_snapshot(self, driver, senders: list[str]) -> tuple[set, set]:
        items = self._outlook_items(driver, senders)
        codes = {c for t in items for c in self._otp_codes(t)}
        return set(items), codes

    def _outlook_wait_code(
        self, driver, senders: list[str], seen_items: set, seen_codes: set, timeout: int,
    ) -> str:
        """Espera un mail de AMEX que no estaba en la foto inicial y devuelve
        el código. Si la vista previa no lo trae, abre el mail y lo lee del
        cuerpo."""
        deadline = time.time() + timeout
        last_refresh = time.time()
        while time.time() < deadline:
            for text in self._outlook_items(driver, senders):
                if text in seen_items:
                    continue
                fresh = [c for c in self._otp_codes(text) if c not in seen_codes]
                if fresh:
                    return fresh[0]
                code = self._outlook_code_from_body(driver, text, seen_codes)
                if code:
                    return code
                seen_items.add(text)   # mail nuevo de AMEX pero sin código (otro aviso)
            if time.time() - last_refresh > 20:
                # Outlook actualiza la lista por push, pero refrescar cada tanto
                # cubre una pestaña en segundo plano que no se repinta.
                try:
                    self._outlook_open(driver, driver.current_url)
                except _OtpUnavailable:
                    raise
                except Exception:
                    pass
                last_refresh = time.time()
            time.sleep(3)
        raise _OtpUnavailable(
            f"no llegó a Outlook un mail nuevo de AMEX con código en {timeout}s "
            f"(remitentes buscados: {', '.join(senders)})"
        )

    def _outlook_code_from_body(self, driver, item_text: str, seen_codes: set) -> Optional[str]:
        """Abre el mail de la lista cuyo texto es `item_text` y busca el código
        en el panel de lectura."""
        clicked = driver.execute_script("""
            var items = document.querySelectorAll(arguments[0]);
            for (var i = 0; i < items.length; i++) {
                var t = (items[i].getAttribute('aria-label') || '') + ' \\n ' + (items[i].innerText || '');
                if (t === arguments[1]) { items[i].click(); return true; }
            }
            return false;
        """, self._OUTLOOK_LIST_SEL, item_text)
        if not clicked:
            return None
        for _ in range(10):
            time.sleep(1)
            body = driver.execute_script("""
                var el = document.querySelector(
                    "div[aria-label='Cuerpo del mensaje'], div[aria-label='Message body'], " +
                    "div[role='document'], #ReadingPaneContainerId, div[role='main']");
                return el ? (el.innerText || '') : '';
            """) or ""
            fresh = [c for c in self._otp_codes(body) if c not in seen_codes]
            if fresh:
                return fresh[0]
        return None

    # ── Scrape principal ──────────────────────────────────────────────────────

    def scrape(self, driver, config: dict) -> ScraperResult:
        movimientos: list[MovimientoRaw] = []
        saldo_ars_total = 0.0
        saldo_usd_total = 0.0
        log_lines: list[str] = []

        for producto in _CARD_PRODUCTS:
            url = _STATEMENT_URL.format(idx=producto["idx"])
            try:
                movs, s_ars, s_usd = self._scrape_producto(
                    driver, url, producto["tarjeta"], producto["nombre"], log_lines
                )
                movimientos.extend(movs)
                saldo_ars_total += s_ars
                saldo_usd_total += s_usd
            except Exception as exc:
                msg = f"Error scrapeando '{producto['nombre']}': {exc}"
                logger.error("[amex] %s", msg, exc_info=True)
                log_lines.append(f"✗ {msg}")

        if config.get("auto_resumenes"):
            try:
                self._scrape_resumenes(driver, config, log_lines.append)
            except Exception as exc:
                logger.error("[amex] _scrape_resumenes: %s", exc, exc_info=True)
                log_lines.append(f"✗ Error descargando resúmenes: {exc}")

        saldos: dict = {}
        if saldo_ars_total or saldo_usd_total:
            saldos["amex"] = {}
            if saldo_ars_total:
                saldos["amex"]["saldo_ars"] = saldo_ars_total
            if saldo_usd_total:
                saldos["amex"]["saldo_usd"] = saldo_usd_total

        return ScraperResult(fuente="amex", movimientos=movimientos, saldos=saldos, log_lines=log_lines)

    # ── Scrape de un producto de tarjeta ──────────────────────────────────────

    def _scrape_producto(
        self,
        driver,
        url: str,
        tarjeta: str,
        nombre: str,
        log: list | None = None,
    ) -> tuple[list[MovimientoRaw], float, float]:
        """
        Carga la página de movimientos para un sorted_index y parsea todas las
        secciones txnsCard.

        Devuelve (movimientos, saldo_ars, saldo_usd).
        log es una lista compartida donde se acumulan líneas de diagnóstico.
        """
        from selenium.webdriver.common.by import By

        if log is None:
            log = []

        def _l(msg: str) -> None:
            logger.info("[amex] %s", msg)
            log.append(msg)

        _l(f"[{nombre}] Navegando a statement URL (sorted_index={url[-1:]})")
        driver.get(url)

        # Esperar que cargue la sección de transacciones
        try:
            self.wait_for(driver, "div#txnsSection, div#statementWrap", timeout=25)
            _l(f"[{nombre}] URL cargada: {driver.current_url[:100]}")
        except Exception as exc:
            _l(f"[{nombre}] ⚠ Timeout esperando div#txnsSection / div#statementWrap: {exc}")
            _l(f"[{nombre}] URL actual: {driver.current_url[:100]}")
            _l(f"[{nombre}] Título de página: {driver.title[:80]!r}")
            return [], 0.0, 0.0

        time.sleep(1)   # breve pausa para que JS termine de actualizar el DOM

        movimientos: list[MovimientoRaw] = []

        # ── Saldo actual ──────────────────────────────────────────────────────
        saldo_ars = 0.0
        saldo_usd = 0.0
        try:
            saldo_el = self.find(driver, "td#colOSBalance")
            if saldo_el:
                raw_saldo = saldo_el.text.strip()
                _l(f"[{nombre}] Texto saldo: {raw_saldo!r}")
                for line in raw_saldo.split("\n"):
                    line = line.strip()
                    # USD primero (U$S) para no confundir con el '$' de ARS
                    if "U$S" in line or "U$" in line:
                        saldo_usd = abs(self._parse_usd_amount(line))
                    elif "$" in line:
                        # Handles both '$1.234.567,89' and '-$112,34'
                        saldo_ars = abs(self.parse_amount(line))
            else:
                _l(f"[{nombre}] ⚠ No se encontró td#colOSBalance (saldo)")
        except Exception as exc:
            _l(f"[{nombre}] ⚠ Error leyendo saldo: {exc}")

        _l(f"[{nombre}] Saldo ARS={saldo_ars:.2f} USD={saldo_usd:.2f}")

        # ── Nombres de cardholders desde el selector ──────────────────────────
        cardholder_map: dict[str, str] = {}
        try:
            opts = driver.find_elements(By.CSS_SELECTOR, "#cardAccount option")
            _l(f"[{nombre}] Opciones en #cardAccount: {len(opts)}")
            for opt in opts:
                val = opt.get_attribute("value") or ""
                if val not in ("", "all"):
                    cardholder_map[val] = opt.text.strip()
            _l(f"[{nombre}] Cardholders: {cardholder_map}")
        except Exception as exc:
            _l(f"[{nombre}] ⚠ Error leyendo cardholders: {exc}")

        # ── Parseo desde el HTML CRUDO del servidor (vía primaria) ────────────
        # El JS de AMEX colapsa las secciones txnsCard0/1/2 (una por titular) en
        # una lista plana tras cargar, así que el DOM en vivo pierde la separación
        # por titular en el período abierto. El HTML CRUDO del servidor sí trae
        # esas secciones: se lo trae con un XHR same-origin y se parsea con el
        # DOMParser del browser (que NO ejecuta scripts → las secciones quedan
        # intactas). Funciona igual para resumen abierto y cerrado.
        raw_movs = self._scrape_raw_txns(driver, url, tarjeta, cardholder_map, nombre, _l)
        if raw_movs:
            movimientos.extend(raw_movs)
            _l(f"[{nombre}] Total movimientos: {len(movimientos)}")
            return movimientos, saldo_ars, saldo_usd

        # ── Fallback: DOM en vivo (si el XHR falla o cambia la estructura) ─────
        card_divs = driver.find_elements(By.CSS_SELECTOR, "div[id^='txnsCard']")
        _l(f"[{nombre}] Secciones div[id^='txnsCard'] encontradas: {len(card_divs)}")

        if card_divs:
            # Vista de estado de cuenta cerrado — hay un div por cardholder
            for card_div in card_divs:
                div_id     = card_div.get_attribute("id") or ""
                card_idx   = div_id.replace("txnsCard", "")
                cardholder = cardholder_map.get(card_idx, f"card_{card_idx}")

                rows = card_div.find_elements(
                    By.CSS_SELECTOR, "tr.tableStandardText.pagebreak"
                )
                _l(f"[{nombre}] {div_id} (cardholder={cardholder!r}): {len(rows)} filas")
                parsed_ok = 0
                for row in rows:
                    mov = self._parse_row(row, tarjeta, cardholder)
                    if mov:
                        movimientos.append(mov)
                        parsed_ok += 1
                _l(f"[{nombre}] {div_id}: {parsed_ok}/{len(rows)} filas parseadas")
        else:
            # Vista "Últimos Movimientos" (período abierto) — filas directamente
            # bajo div#txnsSection sin el wrapper txnsCard por cardholder.
            txns_section = self.find(driver, "div#txnsSection")
            _l(f"[{nombre}] Fallback: div#txnsSection presente = {txns_section is not None}")
            if txns_section:
                rows = txns_section.find_elements(
                    By.CSS_SELECTOR, "tr.tableStandardText.pagebreak"
                )
                _l(f"[{nombre}] Fallback: {len(rows)} filas en div#txnsSection")
                # En el período abierto la página NO separa por titular: el
                # selector #cardAccount solo togglea client-side las secciones
                # txnsCard, que en esta vista no existen (confirmado en vivo:
                # filtrar por cada titular deja las MISMAS 17 filas). Por eso solo
                # es seguro asignar titular cuando hay UN único titular; con
                # varios se deja vacío y el import resuelve por el default de la
                # fuente. La atribución por titular se obtiene del resumen CERRADO
                # (secciones txnsCard, ver rama de arriba).
                default_ch = (
                    next(iter(cardholder_map.values())) if len(cardholder_map) == 1 else ""
                )
                if not default_ch and len(cardholder_map) > 1:
                    _l(f"[{nombre}] Fallback: {len(cardholder_map)} titulares — "
                       f"período abierto no separa por titular; cardholder vacío")
                parsed_ok = 0
                for row in rows:
                    mov = self._parse_row(row, tarjeta, default_ch)
                    if mov:
                        movimientos.append(mov)
                        parsed_ok += 1
                _l(f"[{nombre}] Fallback: {parsed_ok}/{len(rows)} filas parseadas")
            else:
                all_divs = driver.find_elements(By.CSS_SELECTOR, "div[id]")
                txns_ids = [
                    d.get_attribute("id") for d in all_divs
                    if (d.get_attribute("id") or "").startswith("txns")
                ]
                _l(f"[{nombre}] ⚠ Sin txnsSection. IDs con prefijo 'txns': {txns_ids[:10]}")

        _l(f"[{nombre}] Total movimientos: {len(movimientos)}")
        return movimientos, saldo_ars, saldo_usd

    # ── Parseo desde el HTML crudo del servidor ───────────────────────────────

    def _scrape_raw_txns(
        self,
        driver,
        url: str,
        tarjeta: str,
        cardholder_map: dict,
        nombre: str,
        _l,
    ) -> list[MovimientoRaw]:
        """
        Trae el HTML crudo de `url` con un XHR síncrono same-origin y lo parsea
        con el DOMParser del browser (que no ejecuta scripts). Extrae las filas
        de cada sección div#txnsCardN — una por titular — que el JS de la página
        colapsa en el DOM en vivo. Devuelve [] si no encuentra secciones (ahí el
        caller usa el fallback sobre el DOM en vivo).
        """
        js = r"""
        var url = arguments[0];
        try {
            var xhr = new XMLHttpRequest();
            xhr.open('GET', url, false);
            xhr.send(null);
            if (xhr.status !== 200) return {error: 'status ' + xhr.status};
            var doc = new DOMParser().parseFromString(xhr.responseText, 'text/html');
            var out = [];
            doc.querySelectorAll("div[id^='txnsCard']").forEach(function (div) {
                var idx = div.id.replace('txnsCard', '');
                div.querySelectorAll("tr.tableStandardText.pagebreak").forEach(function (tr) {
                    var td = tr.querySelectorAll('td');
                    if (td.length < 6) return;
                    out.push({
                        card:      idx,
                        dateText:  (td[0].textContent || '').trim(),
                        dateId:    td[0].id || '',
                        desc:      (td[1].textContent || '').trim(),
                        arsPago:   (td[2].textContent || '').trim(),
                        arsCargo:  (td[3].textContent || '').trim(),
                        usdPago:   (td[4].textContent || '').trim(),
                        usdCargo:  (td[5].textContent || '').trim(),
                        isDollar:  (tr.className || '').indexOf('dollarText') >= 0
                    });
                });
            });
            return {rows: out};
        } catch (e) {
            return {error: String(e)};
        }
        """
        try:
            res = driver.execute_script(js, url) or {}
        except Exception as exc:
            _l(f"[{nombre}] HTML crudo: error ejecutando XHR/DOMParser: {exc}")
            return []

        if res.get("error"):
            _l(f"[{nombre}] HTML crudo: {res['error']} — uso fallback DOM en vivo")
            return []

        rows = res.get("rows") or []
        if not rows:
            _l(f"[{nombre}] HTML crudo: 0 secciones txnsCard — uso fallback DOM en vivo")
            return []

        movimientos: list[MovimientoRaw] = []
        por_titular: dict[str, int] = {}
        for r in rows:
            cardholder = cardholder_map.get(r.get("card", ""), "")
            mov = self._row_from_raw(r, tarjeta, cardholder)
            if mov:
                movimientos.append(mov)
                por_titular[cardholder or "(sin titular)"] = (
                    por_titular.get(cardholder or "(sin titular)", 0) + 1
                )
        _l(f"[{nombre}] HTML crudo: {len(movimientos)} movimientos por titular: {por_titular}")
        return movimientos

    def _row_from_raw(
        self, r: dict, tarjeta: str, cardholder: str
    ) -> MovimientoRaw | None:
        """Convierte un dict de fila cruda (del DOMParser) en MovimientoRaw."""
        try:
            # ── Fecha ─────────────────────────────────────────────────────────
            fecha_text = (r.get("dateText") or "").strip()
            if fecha_text:
                fecha_iso = self.parse_date_ar(fecha_text)
            else:
                ts_attr = (r.get("dateId") or "").strip()
                if ts_attr.isdigit():
                    dt = datetime.fromtimestamp(int(ts_attr) / 1000, tz=timezone.utc)
                    fecha_iso = dt.strftime("%Y-%m-%d")
                else:
                    return None
            if not fecha_iso:
                return None

            # ── Descripción ───────────────────────────────────────────────────
            desc = (r.get("desc") or "").replace(_NBSP, " ").strip()
            if not desc:
                return None

            # ── Moneda y monto ────────────────────────────────────────────────
            if r.get("isDollar"):
                txt_pago  = _clean(r.get("usdPago", ""))
                txt_cargo = _clean(r.get("usdCargo", ""))
                if txt_cargo:
                    monto =  abs(self._parse_usd_amount(txt_cargo))
                elif txt_pago:
                    monto = -abs(self._parse_usd_amount(txt_pago))
                else:
                    return None
                moneda = "USD"
            else:
                txt_pago  = _clean(r.get("arsPago", ""))
                txt_cargo = _clean(r.get("arsCargo", ""))
                if txt_cargo:
                    monto =  abs(self.parse_amount(txt_cargo))
                elif txt_pago:
                    monto = -abs(self.parse_amount(txt_pago))
                else:
                    return None
                moneda = "ARS"

            raw_data: dict = {"cardholder": cardholder}
            cuota_m = _CUOTA_RE.search(desc)
            if cuota_m:
                raw_data["cuota"] = cuota_m.group(1)

            return MovimientoRaw(
                fuente      = "amex",
                fecha       = fecha_iso,
                descripcion = desc,
                monto       = monto,
                moneda      = moneda,
                tarjeta     = tarjeta,
                raw_data    = raw_data,
            )
        except Exception as exc:
            logger.warning("[amex] Error parseando fila cruda: %s", exc)
            return None

    # ── Parseo de fila de transacción ─────────────────────────────────────────

    def _parse_row(
        self, row, tarjeta: str, cardholder: str
    ) -> MovimientoRaw | None:
        """
        Parsea una fila <tr class='tableStandardText pagebreak'>.

        Columnas (0-indexed):
          0 → fecha      (texto DD-MM-YYYY, o id = timestamp en ms)
          1 → descripción
          2 → ARS pago   (crédito → monto negativo)
          3 → ARS cargo  (egreso → monto positivo)
          4 → USD pago   (crédito → monto negativo)
          5 → USD cargo  (egreso → monto positivo)

        Las filas USD llevan la clase CSS 'dollarText' en el <tr>.
        """
        from selenium.webdriver.common.by import By

        try:
            cells = row.find_elements(By.TAG_NAME, "td")
            if len(cells) < 6:
                return None

            # ── Fecha ─────────────────────────────────────────────────────────
            fecha_text = cells[0].text.strip()
            if fecha_text:
                fecha_iso = self.parse_date_ar(fecha_text)
            else:
                # Fallback: el atributo id de la celda es un timestamp en ms
                ts_attr = cells[0].get_attribute("id") or ""
                if ts_attr.isdigit():
                    dt = datetime.fromtimestamp(int(ts_attr) / 1000, tz=timezone.utc)
                    fecha_iso = dt.strftime("%Y-%m-%d")
                else:
                    return None
            if not fecha_iso:
                return None

            # ── Descripción ───────────────────────────────────────────────────
            desc = cells[1].text.strip().replace(_NBSP, " ").strip()
            if not desc:
                return None

            # ── Moneda y monto ────────────────────────────────────────────────
            is_dollar = "dollarText" in (row.get_attribute("class") or "")

            if is_dollar:
                txt_pago  = _clean(cells[4].text)
                txt_cargo = _clean(cells[5].text)
                if txt_cargo:
                    monto  =  abs(self._parse_usd_amount(txt_cargo))   # egreso
                elif txt_pago:
                    monto  = -abs(self._parse_usd_amount(txt_pago))    # crédito
                else:
                    return None
                moneda = "USD"
            else:
                txt_pago  = _clean(cells[2].text)
                txt_cargo = _clean(cells[3].text)
                if txt_cargo:
                    monto  =  abs(self.parse_amount(txt_cargo))        # egreso
                elif txt_pago:
                    monto  = -abs(self.parse_amount(txt_pago))         # crédito
                else:
                    return None
                moneda = "ARS"

            raw_data: dict = {"cardholder": cardholder}
            cuota_m = _CUOTA_RE.search(desc)
            if cuota_m:
                raw_data["cuota"] = cuota_m.group(1)   # e.g. "3/12"

            return MovimientoRaw(
                fuente      = "amex",
                fecha       = fecha_iso,
                descripcion = desc,
                monto       = monto,
                moneda      = moneda,
                tarjeta     = tarjeta,
                raw_data    = raw_data,
            )

        except Exception as exc:
            logger.warning("[amex] Error parseando fila: %s", exc)
            return None

    # ── Auto-descarga de resúmenes PDF ────────────────────────────────────────

    def _scrape_resumenes(self, driver, config: dict, log_fn) -> None:
        """
        Descarga e importa el resumen PDF más reciente de AMEX.

        Estrategia: navegar a /statements (One App SPA), esperar que renderice,
        y extraer los links de descarga directamente del DOM. Las URLs están en
        <a href="/servicing/v1/documents/statements/{TOKEN}?account_key=...">
        sin necesidad de llamadas a API ni tokens adicionales.
        """
        from db import importacion_exists
        import resumenes

        log_fn("Buscando resúmenes PDF AMEX…")

        account_key = (config.get("statements_account_key") or "").strip()
        statements_url = (
            f"{_STATEMENTS_PAGE}?account_key={account_key}"
            if account_key
            else _STATEMENTS_PAGE
        )
        try:
            driver.get(statements_url)
        except Exception as exc:
            log_fn(f"  [amex-pdf] error navegando a /statements: {exc}")
            return

        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait
        from selenium.webdriver.support import expected_conditions as EC

        # Esperar a que el SPA renderice los botones del acordeón (hasta 30s)
        try:
            WebDriverWait(driver, 30).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, 'button[id^="header-"]'))
            )
            time.sleep(1)
        except Exception:
            log_fn(f"  [amex-pdf] timeout esperando panel de resúmenes (URL={driver.current_url[:80]})")
            return

        # Los resúmenes están agrupados en acordeones por período (ej. "2026" y
        # "mar.-dic. 2025"), cada uno carga sus links lazy al expandirse. Expandimos
        # los paneles cuyo año alcance la ventana pedida y, tras cada expansión,
        # extraemos sus links y los acumulamos: algunos acordeones colapsan el panel
        # anterior al abrir otro, así que no confiamos en tenerlos todos abiertos a la vez.
        import re as _re
        cutoff_year = self._resumenes_cutoff(config).year

        # JS: extrae los links de descarga del DOM. La fecha se parsea del title
        # ("... - 26 de may de 2026"); el mes se normaliza a 3 letras porque AMEX usa
        # "sept" además de "sep". El selector se hace por indexOf (no [href*=]) porque
        # el CSS no matchea bien en esta SPA de React.
        _links_js = """
        return (function() {
            var MONTHS = {
                'ene':'01','feb':'02','mar':'03','abr':'04','may':'05','jun':'06',
                'jul':'07','ago':'08','sep':'09','oct':'10','nov':'11','dic':'12'
            };
            function titleToDate(title) {
                var m = /(\\d+) de (\\w+) de (\\d{4})/.exec(title || '');
                if (!m) return '';
                var mon = MONTHS[m[2].toLowerCase().slice(0, 3)];
                if (!mon) return '';
                return m[3] + '-' + mon + '-' + ('0' + m[1]).slice(-2);
            }
            var out = [];
            var all = document.querySelectorAll('a[href]');
            for (var i = 0; i < all.length; i++) {
                var a = all[i];
                var attr = a.getAttribute('href') || a.href || '';
                if (attr.indexOf('/servicing/v1/documents/statements/') < 0) continue;
                var url = a.href || attr;
                out.push({url: url, date: titleToDate(a.title), title: a.title || ''});
            }
            return out;
        })();
        """
        _wait_links_js = """
            var all = document.querySelectorAll('a[href]');
            for (var i = 0; i < all.length; i++) {
                var h = all[i].getAttribute('href') || all[i].href || '';
                if (h.indexOf('/servicing/v1/documents/statements/') >= 0) return true;
            }
            return false;
        """

        links_by_url = {}

        def _collect_links():
            for it in (driver.execute_script(_links_js) or []):
                u = it.get("url")
                if u and u not in links_by_url:
                    links_by_url[u] = it

        try:
            btns = driver.find_elements(By.CSS_SELECTOR, 'button[id^="header-"]')
            log_fn(f"  [amex-pdf] {len(btns)} panel(es) de resúmenes (desde año {cutoff_year})")
            for b in btns:
                try:
                    bid = b.get_attribute("id") or ""
                    ym  = _re.search(r"(\d{4})", bid)
                    if ym and int(ym.group(1)) < cutoff_year:
                        continue  # panel de un año anterior a la ventana
                    if (b.get_attribute("aria-expanded") or "") == "false":
                        log_fn(f"  [amex-pdf] expandiendo panel {bid or '(sin id)'}…")
                        driver.execute_script("arguments[0].click();", b)
                        time.sleep(0.6)
                    try:
                        WebDriverWait(driver, 45).until(lambda d: d.execute_script(_wait_links_js))
                    except Exception:
                        pass  # el diagnóstico más abajo mostrará qué hay en el DOM
                    time.sleep(0.3)
                    _collect_links()
                except Exception:
                    continue
        except Exception as exc:
            log_fn(f"  [amex-pdf] aviso expandiendo paneles: {exc}")

        links = list(links_by_url.values())

        if not links:
            # Diagnóstico: mostrar qué hrefs existen para entender el formato real
            try:
                diag = driver.execute_script("""
                var all = document.querySelectorAll('a[href]');
                var sample = [];
                for (var i = 0; i < all.length; i++) {
                    var h = all[i].getAttribute('href') || '';
                    if (h.indexOf('document') >= 0 || h.indexOf('statement') >= 0
                            || h.indexOf('pdf') >= 0 || h.indexOf('servicing') >= 0) {
                        sample.push(h.substring(0, 100));
                        if (sample.length >= 5) break;
                    }
                }
                return {
                    total_a: all.length,
                    sample: sample,
                    has_stmts: document.body.innerText.indexOf('Estado') >= 0,
                    url: location.href
                };
                """) or {}
                log_fn(
                    f"  [amex-pdf] sin links de resúmenes — "
                    f"<a href> en página: {diag.get('total_a',0)}, "
                    f"texto 'Estado' presente: {diag.get('has_stmts')}, "
                    f"URL: {str(diag.get('url',''))[:80]}"
                )
                for h in (diag.get("sample") or []):
                    log_fn(f"  [amex-pdf]   href candidato: {h}")
                if not (diag.get("sample")):
                    log_fn("  [amex-pdf]   (ningún href con 'document'/'statement'/'pdf'/'servicing')")
            except Exception:
                log_fn(f"  [amex-pdf] sin links de resúmenes en la página (URL={driver.current_url[:80]})")
            return

        log_fn(f"  [amex-pdf] {len(links)} resúmenes encontrados en la página")

        # Backfill: importar los resúmenes con fecha de cierre dentro de la ventana
        # configurada ('resumenes_meses', default 1 = solo el último mes). Los ya
        # importados se saltean. Los links vienen del más reciente al más antiguo.
        from datetime import date as _date
        cutoff = self._resumenes_cutoff(config)
        log_fn(f"  [amex-pdf] importando resúmenes desde {cutoff.isoformat()}…")
        importados = 0
        for link in links:
            url  = link.get("url", "")
            date = link.get("date", "")   # "YYYY-MM-DD"
            if not url:
                continue

            # Filtrar por ventana. Si no hay fecha parseable, NO lo importamos: no
            # podemos ubicarlo en la ventana y arriesgaríamos traer un resumen viejo
            # (ej. título "30 de sept de 2025" que no se pudo parsear).
            d = None
            if date:
                try:
                    d = _date.fromisoformat(date)
                except ValueError:
                    d = None
            if d is None:
                log_fn(f"  [amex-pdf] salteado (sin fecha parseable): {link.get('title', '')[:50]}")
                continue
            if d < cutoff:
                continue

            filename = f"AMEX_{date}_auto.pdf"
            if importacion_exists("amex", filename) and not resumenes.falta("amex", filename):
                log_fn(f"  [amex-pdf] al día ({date or link.get('title', '')})")
                continue

            log_fn(f"  [amex-pdf] descargando {date or link.get('title', '')}…")
            pdf_bytes = self._fetch_amex_pdf(driver, url, log_fn)
            if not pdf_bytes:
                continue  # error de descarga puntual, seguir con el resto
            if not importacion_exists("amex", filename):
                count = self._import_resumen_amex(pdf_bytes, filename, log_fn)
                log_fn(f"  [amex-pdf] {filename}: {count} gastos importados")
                if count > 0:
                    importados += 1
            resumenes.guardar("amex", filename, pdf_bytes, log_fn)

        if importados:
            log_fn(f"  [amex-pdf] {importados} resumen(es) nuevos importados")

    def _fetch_amex_pdf(self, driver, url: str, log_fn) -> Optional[bytes]:
        """
        Descarga el PDF de un resumen usando la URL completa del link del DOM.
        El browser ya tiene la sesión activa; credentials:'include' envía las cookies.
        """
        import base64 as _b64

        js = """
        var url = arguments[0];
        var cb  = arguments[arguments.length - 1];
        fetch(url, {method: 'GET', credentials: 'include'})
        .then(function(r) {
            return r.arrayBuffer().then(function(buf) {
                if (!buf || buf.byteLength === 0) {
                    cb({status: r.status, base64: '', error: 'empty'});
                    return;
                }
                var bytes = new Uint8Array(buf);
                var str = '';
                var CHUNK = 8192;
                for (var i = 0; i < bytes.length; i += CHUNK)
                    str += String.fromCharCode.apply(null, bytes.subarray(i, i + CHUNK));
                cb({status: r.status, base64: btoa(str)});
            });
        })
        .catch(function(e) { cb({status: 0, base64: '', error: String(e)}); });
        """
        try:
            driver.set_script_timeout(60)
            result = driver.execute_async_script(js, url) or {}
        except Exception as exc:
            log_fn(f"  [amex-pdf] error descargando PDF: {exc}")
            return None

        if result.get("error") or result.get("status") not in (200, 201):
            log_fn(f"  [amex-pdf] PDF HTTP {result.get('status')} — {str(result.get('error',''))[:100]}")
            return None

        b64 = result.get("base64") or ""
        if not b64:
            log_fn("  [amex-pdf] respuesta PDF vacía")
            return None
        try:
            pdf_bytes = _b64.b64decode(b64)
        except Exception as exc:
            log_fn(f"  [amex-pdf] error decodificando base64: {exc}")
            return None
        if not pdf_bytes.startswith(b"%PDF"):
            log_fn(f"  [amex-pdf] respuesta no es PDF: {pdf_bytes[:20]!r}")
            return None
        return pdf_bytes

    def _import_resumen_amex(self, pdf_bytes: bytes, filename: str, log_fn) -> int:
        """Parsea un PDF de resumen AMEX e importa los gastos al DB."""
        import io
        from collections import Counter
        from db import insert_gastos, importacion_exists, importacion_exists_mes, _conn as _db_conn
        from parsers import PARSERS
        from categorizer import categorize_by_rules
        from user_config import read_user_config
        from scrapers_db import consolidate_scraper_duplicates

        fuente_target = "amex"
        if importacion_exists(fuente_target, filename):
            log_fn(f"  [amex-pdf] {filename} ya importado")
            return 0

        try:
            gastos = PARSERS["amex"].parse(io.BytesIO(pdf_bytes), filename)
        except Exception as exc:
            log_fn(f"  [amex-pdf] error parseando {filename}: {exc}")
            return 0

        if not gastos:
            log_fn(f"  [amex-pdf] {filename}: sin movimientos")
            return 0

        log_fn(f"  [amex-pdf] {filename}: {len(gastos)} movimientos parseados")

        # Chequear si este mes ya fue importado manualmente con otro nombre de archivo
        _fechas_tmp = [str(g.fecha)[:7] for g in gastos]
        mes_resumen_check = Counter(_fechas_tmp).most_common(1)[0][0] if _fechas_tmp else None
        if mes_resumen_check and importacion_exists_mes(fuente_target, mes_resumen_check):
            log_fn(f"  [amex-pdf] {filename}: mes {mes_resumen_check} ya importado — stub registrado")
            with _db_conn() as _c:
                _c.execute(
                    "INSERT INTO importaciones (fuente, archivo, mes_resumen, cantidad) VALUES (?,?,?,0)",
                    (fuente_target, filename, mes_resumen_check),
                )
            return 0

        user_cfg        = read_user_config()
        usuario_default = user_cfg["fuente_usuario"].get("amex")
        reglas_usuario  = user_cfg.get("reglas_usuario", [])
        _usuarios       = user_cfg.get("usuarios", ["Titular", "Adicional"])
        _persona_map    = {}
        if len(_usuarios) > 0: _persona_map["Titular"]  = _usuarios[0]
        if len(_usuarios) > 1: _persona_map["Adicional"] = _usuarios[1]

        records = []
        for g in gastos:
            cat = categorize_by_rules(g.descripcion, monto=float(g.monto), fuente=fuente_target)
            fuente_cat = "regla" if cat else None
            d = g.model_dump()
            d["categoria"]        = cat
            d["categoria_fuente"] = fuente_cat
            d["fuente"]           = fuente_target
            if g.usuario is not None:
                d["usuario"] = _persona_map.get(g.usuario, g.usuario)
            else:
                assigned = None
                if reglas_usuario:
                    desc_upper = g.descripcion.upper()
                    for rule in reglas_usuario:
                        palabras = rule.get("palabras", [])
                        if palabras and any(p.upper() in desc_upper for p in palabras):
                            assigned = rule.get("usuario") or None
                            break
                d["usuario"] = assigned if assigned else usuario_default
            records.append(d)

        fechas      = [str(r.get("fecha", ""))[:7] for r in records if r.get("fecha")]
        mes_resumen = Counter(fechas).most_common(1)[0][0] if fechas else None

        # Enriquecer gastos USD con TC del momento
        _tc = None
        if any(r.get("moneda") == "USD" for r in records):
            from user_config import read_user_config, config_default
            from tc import fetch_tc_dolar, tc_de_fecha
            _uc   = read_user_config()
            _tipo = _uc.get("tc_dolar_tipo") or config_default("tc_dolar_tipo") or "tarjeta"
            _tc   = fetch_tc_dolar(_tipo)
            # Cada gasto lleva el dólar de SU fecha (el de hoy si no hay serie)
            for r in records:
                if r.get("moneda") == "USD":
                    r["tc_ars"] = tc_de_fecha(r.get("fecha"), _tipo) or _tc
            if _tc:
                log_fn(f"  [amex-pdf] TC USD ({_tipo}): dólar de la fecha de cada gasto; hoy ${_tc:.2f}")

        parser      = PARSERS["amex"]

        # Reconciliación net vs SALDO ACTUAL del PDF (ARS y USD): sin este ajuste
        # el widget de vencimientos mostraba la suma de renglones, que no coincide
        # con el total a pagar del resumen (ej. créditos "DEV PERCEPCION RG 5617"
        # que el widget excluye del neto pero AMEX ya descontó del saldo). Mismo
        # mecanismo que routes/upload.py (subida manual) y scrapers/bbva.py.
        from scrapers_db import append_resumen_credit_adjustments
        _adj = append_resumen_credit_adjustments(
            records,
            stmt_ars       = getattr(parser, "stmt_total_ars", None),
            stmt_usd       = getattr(parser, "stmt_total_usd", None),
            fuente         = fuente_target,
            mes_resumen    = mes_resumen,
            fecha_venc     = getattr(parser, "fecha_vencimiento", None),
            archivo_origen = filename,
            usuario        = usuario_default,
            tc_ars         = _tc,
        )
        if _adj["ars"] is not None:
            log_fn(f"  [amex-pdf] ajuste Créditos del resumen ARS: {_adj['ars']:.2f}")
        if _adj["usd"] is not None:
            log_fn(f"  [amex-pdf] ajuste Créditos del resumen USD: {_adj['usd']:.2f}")

        import_info = {
            "fuente":         fuente_target,
            "archivo":        filename,
            "mes_resumen":    mes_resumen,
            "fecha_venc":     str(getattr(parser, "fecha_vencimiento", None) or "") or None,
            "total_ars":      float(getattr(parser, "stmt_total_ars", None) or 0) or None,
            "total_usd":      float(getattr(parser, "stmt_total_usd", None) or 0) or None,
            "proximo_cierre": str(getattr(parser, "proximo_cierre", None) or "") or None,
            "proximo_venc":   str(getattr(parser, "proximo_venc",   None) or "") or None,
        }
        count = insert_gastos(records, import_info=import_info)
        log_fn(f"  [amex-pdf] {filename}: {count} gastos insertados (mes={mes_resumen})")

        try:
            deduped = consolidate_scraper_duplicates(fuente_target, records)
        except Exception as exc:   # no abortar el import: la fusión automática lo reintenta
            deduped = 0
            logger.exception("[amex-pdf] consolidación PDF↔scraper falló: %s", exc)
            log_fn(f"  [amex-pdf] ERROR consolidando duplicados: {exc}")
        if deduped:
            log_fn(f"  [amex-pdf] {filename}: {deduped} duplicado(s) de scraper consolidados")

        return count

    # ── Helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _parse_usd_amount(text: str) -> float:
        """
        Convierte importes USD del portal AMEX a float.

        El portal usa la notación argentina 'U$S' (no 'US$'):
          'U$S 20,00'      →  20.0
          'U$S 1.234,56'   →  1234.56
          'U$S 178,91'     →  178.91
        """
        if not text:
            return 0.0
        # Remover prefijo de moneda y espacios
        t = re.sub(r"U\$S\s*|US\$\s*|U\$\s*|\$\s*", "", text.strip(),
                   flags=re.IGNORECASE).strip()
        # Formato argentino: punto = miles, coma = decimal
        if "." in t and "," in t:
            t = t.replace(".", "").replace(",", ".")
        elif "," in t:
            t = t.replace(",", ".")
        try:
            return float(t)
        except ValueError:
            return 0.0


# ── Helpers de módulo ─────────────────────────────────────────────────────────

def _clean(text: str) -> str:
    """
    Limpia el texto de una celda: elimina &nbsp; y espacios; devuelve '' si vacío.
    """
    return text.replace(_NBSP, "").strip() if text else ""
