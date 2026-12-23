"""
Gestión de credenciales de scrapers — por usuario.

A partir de v0.6.16 las credenciales viven SOLO en la tabla `scraper_instances`
de la DB del usuario (cifradas con Fernet si SCRAPER_ENCRYPTION_KEY está
configurada).  El archivo scraper_credentials.json que existía en versiones
anteriores ya no se escribe; los archivos viejos que queden en disco son
inofensivos y pueden borrarse manualmente.

El módulo conserva `BANKS` (metadatos de la UI: campos, labels) y las
funciones públicas con la misma firma para que el resto del código no cambie.
"""

import logging
import os
from contextlib import contextmanager

from userctx import _user_data_dir, get_data_dir

logger = logging.getLogger(__name__)

_DATA_DIR = os.environ.get("DATA_DIR", "/data")

# ── Definición de bancos ──────────────────────────────────────────────────────
# Solo metadatos de UI: nombre visible, campos del formulario, schedule default.
# Los valores reales (credenciales, enabled, schedule) están en scraper_instances.

# Campos de "WebDriver remoto" (Chrome real en una Mac de la LAN) — reusados
# por cualquier banco cuyo Akamai Bot Manager rechace el fingerprint del
# Chromium de Alpine del contenedor (confirmado en AMEX y BBVA). Ver
# `BaseScraper._create_remote_driver` en scrapers/base.py.
_WEBDRIVER_REMOTO_CAMPOS: list[dict] = [
    {
        "key":         "webdriver_remote_url",
        "label":       "WebDriver remoto (Mac) — URL",
        "type":        "text",
        "required":    False,
        "placeholder": "http://192.168.0.x:4444",
        "hint":        "Si el banco bloquea el Chromium del contenedor (Akamai), poné acá la URL de un Selenium server corriendo en una Mac de la red (con Chrome real): el browser corre EN LA MAC (fingerprint genuino) y el scraper lo maneja por red. Vacío = usa el Chromium local de siempre. La URL es la del Selenium server (ej. http://IP-de-la-Mac:4444).",
    },
    {
        "key":         "webdriver_attach",
        "label":       "WebDriver remoto — Chrome ya abierto (Mac)",
        "type":        "text",
        "required":    False,
        "placeholder": "127.0.0.1:9222",
        "hint":        "Recomendado para AMEX. En vez de que el scraper abra Chrome (Akamai lo detecta y bloquea el login), se engancha a un Chrome que abriste vos en la Mac con: open -na \"Google Chrome\" --args --user-data-dir=/Users/usuario/scraper-chrome-profile --remote-debugging-port=9222 . Poné acá la dirección de ese puerto vista DESDE LA MAC (127.0.0.1:9222). Trabaja en una solapa nueva y la cierra al terminar; Chrome tiene que quedar abierto. Con esto, Perfil y Headless no aplican. Vacío = el scraper abre su propio Chrome.",
    },
    {
        "key":         "webdriver_profile_dir",
        "label":       "WebDriver remoto — Perfil Chrome (Mac)",
        "type":        "text",
        "required":    False,
        "placeholder": "/Users/usuario/scraper-chrome-profile",
        "hint":        "Opcional. Ruta EN LA MAC de un perfil de Chrome dedicado. Si lo logueás una vez a mano, el perfil queda 'tibio' (cookies/sesión) y el banco lo acepta más fácil. Vacío = perfil temporal nuevo cada vez. Solo aplica si configuraste el WebDriver remoto.",
    },
    {
        "key":      "chrome_local_aparte",
        "label":    "Chrome local abierto aparte (sin chromedriver)",
        "type":     "checkbox",
        "required": False,
        "hint":     "Para correr en el add-on (sin la Mac) en bancos con Akamai, como AMEX. El add-on abre Chrome con ventana sobre una pantalla virtual y el scraper se engancha a él, en vez de que lo abra chromedriver (que Akamai detecta). Solo aplica con la URL del WebDriver remoto vacía. Perfil propio guardado en el add-on.",
    },
    {
        "key":      "webdriver_headless",
        "label":    "WebDriver remoto — Headless",
        "type":     "checkbox",
        "required": False,
        "hint":     "Si está activo, el Chrome de la Mac corre headless (sin ventana visible, no te tapa la pantalla). Suele pasar igual porque conserva casi todo el fingerprint real; si el banco lo desafía, destildá y volvé a headful. Solo aplica con el WebDriver remoto configurado.",
    },
]

BANKS: dict[str, dict] = {
    "amex": {
        "nombre":   "AMEX Argentina",
        "schedule": "every:4h",
        "campos": [
            {"key": "usuario",  "label": "Usuario (email)",  "type": "text",     "required": True},
            {"key": "password", "label": "Contraseña",       "type": "password", "required": True},
            {
                "key":      "auto_resumenes",
                "label":    "Descargar resúmenes PDF automáticamente",
                "type":     "checkbox",
                "required": False,
                "hint":     "Si está activo, en cada run el scraper navega a la sección Resúmenes de AMEX, descarga el PDF más reciente y lo importa directo a Gastos (equivalente a subirlo manualmente).",
            },
            {
                "key":      "statements_account_key",
                "label":    "Account Key (Resúmenes PDF)",
                "type":     "text",
                "required": False,
                "hint":     "Filtra la página de Resúmenes para mostrar solo los de la tarjeta principal. Sin este campo el portal muestra los resúmenes de la tarjeta adicional. Obtenerlo: en el HAR del portal de AMEX buscar la petición a /statements y copiar el parámetro account_key de la URL (ej. 00B5C8FF8254B6D66D600ACC4A35D20E).",
            },
            {
                "key":         "resumenes_meses",
                "label":       "Meses de resúmenes a importar",
                "type":        "text",
                "required":    False,
                "placeholder": "1",
                "hint":        "Cuántos meses hacia atrás bajar resúmenes PDF cuando 'Descargar resúmenes' está activo. 1 = solo el último (default). 3 = los de los últimos 3 meses. Los ya importados se saltean. Útil para backfill.",
            },
            {
                "key":      "otp_outlook",
                "label":    "Código OTP: leerlo solo desde Outlook",
                "type":     "checkbox",
                "required": False,
                "default":  True,
                "hint":     "Cuando AMEX pide el código de verificación en el login, el scraper elige 'enviar por mail', abre Outlook web en otra pestaña del mismo Chrome de la Mac, espera el mail nuevo de AMEX y copia el código. Requiere WebDriver remoto con perfil persistente y haber entrado a Outlook UNA vez a mano en ese perfil (con 'Mantener la sesión iniciada'). Si no puede leerlo (o está destildado), manda un push para que lo ingreses a mano en la ventana de la Mac.",
            },
            {
                "key":         "otp_outlook_url",
                "label":       "Código OTP: URL de Outlook web",
                "type":        "text",
                "required":    False,
                "placeholder": "https://outlook.live.com/mail/0/",
                "hint":        "Bandeja de entrada a revisar. Cuenta personal (outlook/hotmail): https://outlook.live.com/mail/0/ (default). Cuenta de trabajo/Microsoft 365: https://outlook.office.com/mail/",
            },
            {
                "key":         "otp_remitente",
                "label":       "Código OTP: remitente del mail",
                "type":        "text",
                "required":    False,
                "placeholder": "american express, amex",
                "hint":        "Textos (separados por coma) que identifican el mail del código en la lista de Outlook (nombre del remitente o asunto). Default: american express, amex.",
            },
            {
                "key":         "otp_timeout",
                "label":       "Código OTP: segundos de espera del mail",
                "type":        "text",
                "required":    False,
                "placeholder": "180",
                "hint":        "Cuánto esperar a que llegue el mail con el código antes de pasar al ingreso manual (default 180).",
            },
            *_WEBDRIVER_REMOTO_CAMPOS,
        ],
    },
    "bbva": {
        "nombre":   "BBVA Argentina",
        "schedule": "every:4h",
        "campos": [
            {"key": "usuario",     "label": "Número de DNI",       "type": "text",     "required": True,
             "hint": "Solo el número, sin puntos (ej. 12345678)"},
            {"key": "tercer_dato", "label": "Usuario BBVA",        "type": "text",     "required": True,
             "hint": "El nombre de usuario que configuraste en homebanking (no el DNI)"},
            {"key": "password",    "label": "Contraseña",          "type": "password", "required": True},
            {
                "key":         "dias",
                "label":       "Días a consultar",
                "type":        "text",
                "required":    False,
                "placeholder": "60",
                "hint":        "1 = solo hoy, 2 = hoy y ayer, N = últimos N días (default: 60)",
            },
            {
                "key":         "usuario_default",
                "label":       "Usuario para los gastos importados",
                "type":        "text",
                "required":    False,
                "placeholder": "Titular",
                "hint":        "Nombre que verán los gastos importados de este scraper (ej. Titular, Adicional). Si está vacío, se usa el default configurado en Config → Usuarios → fuente_usuario['bbva_cuenta'].",
            },
            {
                "key":      "filtro_fecha_api",
                "label":    "Filtrar fechas en la API",
                "type":     "checkbox",
                "required": False,
                "default":  True,
                "hint":     "Activado (default): BBVA filtra los movimientos server-side, más eficiente pero devuelve saldo=0 por movimiento. Desactivado: fechas vacías en el request, BBVA devuelve el saldo corriente real por movimiento (útil para dedup preciso), el filtrado por rango se hace client-side.",
            },
            {
                "key":      "auto_resumenes",
                "label":    "Descargar resúmenes PDF automáticamente",
                "type":     "checkbox",
                "required": False,
                "hint":     "Si está activo, en cada run el scraper descarga el resumen PDF más reciente de la Caja de Ahorro Pesos y lo importa directo a Gastos (equivalente a subirlo manualmente).",
            },
            {
                "key":         "resumenes_meses",
                "label":       "Meses de resúmenes a importar",
                "type":        "text",
                "required":    False,
                "placeholder": "1",
                "hint":        "Cuántos meses hacia atrás bajar resúmenes PDF cuando 'Descargar resúmenes' está activo. 1 = solo el último (default). 3 = los de los últimos 3 meses. Los ya importados se saltean. Útil para backfill tras un reset de la cuenta.",
            },
            *_WEBDRIVER_REMOTO_CAMPOS,
        ],
    },
    "bbva_tarjetas": {
        "nombre":   "BBVA Argentina — Tarjetas de Crédito",
        "schedule": "every:4h",
        "campos": [
            {"key": "usuario",     "label": "Número de DNI",       "type": "text",     "required": True,
             "hint": "Solo el número, sin puntos (ej. 12345678)"},
            {"key": "tercer_dato", "label": "Usuario BBVA",        "type": "text",     "required": True,
             "hint": "El nombre de usuario que configuraste en homebanking (no el DNI)"},
            {"key": "password",    "label": "Contraseña",          "type": "password", "required": True},
            {
                "key":         "usuario_default",
                "label":       "Usuario para los gastos importados",
                "type":        "text",
                "required":    False,
                "placeholder": "Titular",
                "hint":        "Nombre que verán los gastos importados (ej. Titular, Adicional).",
            },
            {
                "key":      "auto_resumenes",
                "label":    "Descargar resúmenes PDF automáticamente",
                "type":     "checkbox",
                "required": False,
                "hint":     "Si está activo, en cada run el scraper descarga el resumen PDF más reciente de VISA y Mastercard y lo importa directo a Gastos (equivalente a subirlo manualmente).",
            },
            {
                "key":         "resumenes_meses",
                "label":       "Meses de resúmenes a importar",
                "type":        "text",
                "required":    False,
                "placeholder": "1",
                "hint":        "Cuántos meses hacia atrás bajar resúmenes PDF de VISA/Mastercard cuando 'Descargar resúmenes' está activo. 1 = solo el último (default). 3 = los de los últimos 3 meses. Los ya importados se saltean.",
            },
            *_WEBDRIVER_REMOTO_CAMPOS,
        ],
    },
    "galicia": {
        "nombre":   "Banco Galicia",
        "schedule": "every:4h",
        "campos": [
            {"key": "usuario",     "label": "Número de DNI",       "type": "text",     "required": True,
             "hint": "Solo el número, sin puntos (ej. 12345678)"},
            {"key": "tercer_dato", "label": "Usuario homebanking",  "type": "text",     "required": True,
             "hint": "El alias/usuario que configuraste en Galicia Online Banking (no el DNI)"},
            {"key": "password",    "label": "Contraseña",           "type": "password", "required": True},
        ],
        "totp": True,
    },
    "invertironline": {
        "nombre":   "InvertirOnline",
        "schedule": "every:4h",
        "campos": [
            {"key": "usuario",  "label": "Usuario",    "type": "text",     "required": True,
             "hint": "Tu usuario de IOL (generalmente tu email)"},
            {"key": "password", "label": "Contraseña", "type": "password", "required": True},
            {
                "key":         "dias",
                "label":       "Días a consultar (operaciones)",
                "type":        "text",
                "required":    False,
                "placeholder": "60",
                "hint":        "Días hacia atrás para importar compras/ventas. Solo aplica con 'Importar operaciones' activo.",
            },
            {
                "key":      "importar_operaciones",
                "label":    "Importar operaciones (compras/ventas)",
                "type":     "checkbox",
                "required": False,
                "hint":     "Si está activo, importa compras y ventas como movimientos en la pestaña Gastos.",
            },
        ],
    },
    "mercadopago": {
        "nombre":   "MercadoPago",
        "schedule": "every:4h",
        "campos": [
            {
                "key":      "access_token",
                "label":    "Access Token",
                "type":     "password",
                "required": True,
                "hint":     "Generalo en mercadopago.com.ar/developers/panel → tu app → Credenciales de producción",
            },
            {
                "key":         "usuario",
                "label":       "Usuario (nombre)",
                "type":        "text",
                "required":    False,
                "placeholder": "Titular",
                "hint":        "Nombre del titular para etiquetar los gastos importados (ej. Titular, Juan)",
            },
            {
                "key":         "dias",
                "label":       "Días a consultar",
                "type":        "text",
                "required":    False,
                "placeholder": "60",
                "hint":        "1 = solo hoy, 2 = hoy y ayer, N = últimos N días (default: 60)",
            },
            {
                "key":         "settlement_stale_hours",
                "label":       "Settlement report — umbral (horas)",
                "type":        "text",
                "required":    False,
                "placeholder": "1",
                "hint":        "Solicita un nuevo reporte de liquidaciones si el último tiene más de N horas (default: 1). A menor valor, menor latencia en transferencias CBU/CVU.",
            },
            {
                "key":         "tarjeta_mp_cierre",
                "label":       "Tarjeta MP — día de cierre",
                "type":        "text",
                "required":    False,
                "placeholder": "fin de mes",
                "hint":        "Día del mes en que cierra el resumen de la Tarjeta Mercado Pago (1-31). Define el período abierto para el consumo de la cuenta «Tarjeta MP». Vacío = mes calendario.",
            },
            {
                "key":         "tarjeta_mp_vencimiento",
                "label":       "Tarjeta MP — día de vencimiento",
                "type":        "text",
                "required":    False,
                "placeholder": "sin vencimiento",
                "hint":        "Día del mes en que vence el resumen de la Tarjeta Mercado Pago (1-31). Con este dato el widget de Tarjetas muestra lo que hay que pagar del último resumen cerrado y su vencimiento, como en las tarjetas con PDF. Vacío = solo el consumo.",
            },
            {
                "key":         "debug_log",
                "label":       "Log de debug",
                "type":        "checkbox",
                "required":    False,
                "hint":        "Registra cada pago procesado (id, tipo, operación, monto). Visible en Supervisión → Add-ons → Gastos → Log.",
            },
        ],
    },
    "cocos": {
        "nombre":   "Cocos Capital",
        "schedule": "every:4h",
        "campos": [
            {"key": "email",    "label": "Email",      "type": "text",     "required": True,
             "hint": "El email con el que entrás a app.cocos.capital"},
            {"key": "password", "label": "Contraseña", "type": "password", "required": True},
            {
                "key":      "totp_secret",
                "label":    "TOTP Secret Key",
                "type":     "password",
                "required": True,
                "hint":     "El parámetro `secret=XXXX` de la URI otpauth de tu 2FA. Ver instrucciones en Config → Scrapers → Cocos Capital.",
            },
            {
                "key":         "usuario",
                "label":       "Usuario (nombre)",
                "type":        "text",
                "required":    False,
                "placeholder": "Titular",
                "hint":        "Nombre del titular para etiquetar los gastos importados",
            },
            {
                "key":         "dias",
                "label":       "Días a consultar",
                "type":        "text",
                "required":    False,
                "placeholder": "60",
                "hint":        "Días hacia atrás para importar movimientos (default: 60)",
            },
            {
                "key":      "debug_log",
                "label":    "Log de debug",
                "type":     "checkbox",
                "required": False,
                "hint":     "Loguea la estructura del primer movimiento recibido. Útil para verificar la integración en el primer run.",
            },
            *[
                {**f, "hint": "Para no depender de la Mac: si Cloudflare bloquea la conexión directa, "
                              "el add-on abre su propio Chrome y reintenta desde ahí. Solo aplica con "
                              "la URL del WebDriver remoto vacía."}
                if f["key"] == "chrome_local_aparte" else f
                for f in _WEBDRIVER_REMOTO_CAMPOS if f["key"] != "webdriver_headless"
            ],
        ],
    },
}

# Campos que nunca se devuelven en las respuestas de la API
_SECRET_FIELDS = frozenset(
    f["key"]
    for bank in BANKS.values()
    for f in bank["campos"]
    if f["type"] == "password"
)

# Links cuenta-default por banco (para crear instancias al configurar por primera vez)
_DEFAULT_LINK: dict[str, tuple[str, str]] = {
    "bbva":           ("bbva_cuenta",    "ARS"),
    "bbva_tarjetas":  ("bbva_visa",      "VISA"),
    "amex":           ("amex",           "main"),
    "galicia":        ("galicia_mc",     "main"),
    "mercadopago":    ("mercadopago",    "main"),
    "invertironline": ("invertironline", "main"),
    "cocos":          ("cocos",          "main"),
}


# ── Helper de contexto ────────────────────────────────────────────────────────

@contextmanager
def _with_data_dir(data_dir: str | None):
    """Setea temporalmente el data_dir del usuario si se provee explícitamente."""
    if data_dir is not None:
        token = _user_data_dir.set(data_dir)
        try:
            yield
        finally:
            _user_data_dir.reset(token)
    else:
        yield


# ── API pública ───────────────────────────────────────────────────────────────

def get_bank_config(banco: str, data_dir: str | None = None) -> dict | None:
    """
    Devuelve la config de un banco si está habilitado, o None.
    Lee de scraper_instances (la instancia default del banco).
    """
    from scraper_instances_db import get_instance_by_banco_default
    with _with_data_dir(data_dir):
        inst = get_instance_by_banco_default(banco)
    if not inst or not inst.get("enabled"):
        return None
    cfg = dict(inst["config"])
    if "schedule" not in cfg:
        cfg["schedule"] = inst.get("schedule") or (
            BANKS[banco]["schedule"] if banco in BANKS else "07:00"
        )
    return cfg


def set_bank_config(banco: str, updates: dict, data_dir: str | None = None) -> None:
    """
    Guarda/actualiza la config de un banco en scraper_instances.

    Reglas especiales para contraseñas:
      - Campo vacío ("") → mantener el valor existente.
      - Campo con valor → sobrescribir.
    """
    from scraper_instances_db import (
        get_instance_by_banco_default, update_instance, create_instance, link_cuenta,
    )

    with _with_data_dir(data_dir):
        inst = get_instance_by_banco_default(banco)

    if inst:
        merged = dict(inst["config"])
        for k, v in updates.items():
            if k in _SECRET_FIELDS and not v:
                pass  # preservar contraseña existente
            else:
                merged[k] = v
        with _with_data_dir(data_dir):
            update_instance(
                inst["id"],
                config=merged,
                schedule=merged.get("schedule"),
                enabled=bool(merged.get("enabled")),
            )
    else:
        label = banco.upper() if banco != "mercadopago" else "MercadoPago"
        with _with_data_dir(data_dir):
            new_id = create_instance(
                banco=banco, nombre=f"{label} default",
                config=updates,
                schedule=updates.get("schedule"),
                enabled=bool(updates.get("enabled")),
            )
            link = _DEFAULT_LINK.get(banco)
            if link:
                cuenta_fuente, product_key = link
                try:
                    link_cuenta(cuenta_fuente, new_id, product_key)
                except Exception as exc:
                    logger.warning("No se pudo linkear cuenta %s: %s", cuenta_fuente, exc)


def creds_for_api(data_dir: str | None = None) -> dict:
    """
    Devuelve la config de todos los bancos apta para el browser:
      - Campos password reemplazados por "" con has_<field>=True/False.
      - Metadatos de cada banco (nombre, campos, totp).
    Lee de scraper_instances (la instancia default por banco).
    """
    from scraper_instances_db import list_instances
    with _with_data_dir(data_dir):
        instances = list_instances()

    # Una entrada por banco: la primera instancia (default)
    by_banco: dict[str, dict] = {}
    for inst in instances:
        if inst["banco"] not in by_banco:
            by_banco[inst["banco"]] = inst

    result = {}
    for banco, bank_def in BANKS.items():
        inst = by_banco.get(banco)
        cfg  = inst["config"] if inst else {}

        row: dict = {
            "enabled":  bool(inst["enabled"]) if inst else False,
            "schedule": inst["schedule"] if inst else bank_def["schedule"],
            "nombre":   bank_def["nombre"],
            "totp":     bank_def.get("totp", False),
            "campos":   bank_def["campos"],
        }
        for campo in bank_def["campos"]:
            key = campo["key"]
            if campo["type"] == "password":
                row[key]          = ""
                row[f"has_{key}"] = bool(cfg.get(key))
            elif campo["type"] == "checkbox":
                row[key] = bool(cfg.get(key, False))
            else:
                row[key] = cfg.get(key, "")

        result[banco] = row

    return result


def find_all_enabled_configs() -> list[dict]:
    """
    Devuelve todos los scrapers habilitados en todos los directorios de usuario.
    Lee de scraper_instances en cada gastos.db encontrado bajo DATA_DIR.
    """
    from scraper_instances_db import list_instances

    results  = []
    candidates: list[str] = []
    try:
        for entry in os.listdir(_DATA_DIR):
            full = os.path.join(_DATA_DIR, entry)
            if os.path.isdir(full) and os.path.exists(os.path.join(full, "gastos.db")):
                candidates.append(full)
    except FileNotFoundError:
        pass
    # Fallback: instalación single-user (gastos.db directo en /data)
    if not candidates and os.path.exists(os.path.join(_DATA_DIR, "gastos.db")):
        candidates.append(_DATA_DIR)

    for data_dir in candidates:
        token = _user_data_dir.set(data_dir)
        try:
            instances = list_instances(enabled_only=True)
        except Exception as exc:
            logger.warning("Error leyendo instancias de %s: %s", data_dir, exc)
            instances = []
        finally:
            _user_data_dir.reset(token)

        for inst in instances:
            banco = inst["banco"]
            if banco not in BANKS:
                continue
            cfg = dict(inst["config"])
            if "schedule" not in cfg:
                cfg["schedule"] = inst.get("schedule") or BANKS[banco]["schedule"]
            results.append({
                "banco":    banco,
                "data_dir": data_dir,
                "config":   cfg,
            })

    return results
