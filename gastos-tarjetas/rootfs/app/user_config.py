"""
User configuration: managed users list and source→user default mapping.
Stored in {user_data_dir}/user_config.json (persists across restarts).
"""
import json
import os

from userctx import get_data_dir


def _user_config_path() -> str:
    return os.path.join(get_data_dir(), "user_config.json")

_DEFAULT_CONFIG: dict = {
    "usuarios": ["Titular", "Adicional"],
    "fuente_usuario": {},
    "reglas_usuario": [],
    # Mapeo titular de tarjeta → persona. Las claves son el texto exacto del
    # cardholder tal como aparece en el resumen (ej. "NOMBRE APELLIDO - 00000").
    # Se resuelve al importar movimientos del scraper, ANTES del default por
    # fuente, para que tarjetas con varios titulares (ej. AMEX adicionales)
    # asignen la persona correcta. Editable en Config → Usuarios.
    "cardholder_usuario": {},
    # Ciclo de cobro (período contable ≠ mes calendario). Inactivo por defecto:
    # cuando está apagado, todos los agregados usan el mes calendario como siempre.
    # Cada período arranca el día del cobro del sueldo (categoría y mínimo de
    # abajo; 0 = automático, ignora los menores al 20 % del mayor cobro del
    # período). Si no se detecta, el N-ésimo día hábil antes de fin de mes.
    # Los inicios (y los puestos a mano) viven en la tabla periodos_cobro.
    "periodo_activo": False,
    "periodo_dia_habil": 2,
    "periodo_sueldo_categoria": "Sueldo",
    "periodo_sueldo_minimo": 0,
    # Confirmación heurística de pago en el widget de vencimientos. Marca el
    # badge amarillo "pago probable" cuando hay un gasto 'Pago de Tarjeta' cerca
    # del vencimiento que matchea el saldo del resumen, aunque no exista un
    # emparejado explícito. Ver list_vencimientos() en db.py.
    "venc_pago_match_activo": True,
    "venc_pago_match_dias": 8,           # ventana ± días alrededor del vencimiento
    "venc_pago_match_tol_ars": 5000.0,   # tolerancia en pesos (saldo ARS sin RG 5617)
    "venc_pago_match_tol_usd": 1.0,      # tolerancia en dólares (saldo USD)
    # Pagos manuales con "monto = último pagado": además de la tolerancia fija,
    # el match acepta una diferencia de hasta este % del monto cargado.
    "pago_auto_monto_pct": 30.0,
    # Scrapers: variación aleatoria (± minutos) del horario de cada corrida, para
    # que el banco no vea siempre el mismo intervalo exacto. 0 = horario fijo.
    "scraper_jitter_min": 15,
    # Categorías que cuentan como "pago de tarjeta" para el badge amarillo. Un
    # pago a veces queda categorizado como transferencia en vez de Pago de
    # Tarjeta; agregá esas categorías acá desde la UI si querés que cuenten.
    "venc_pago_match_categorias": ["Pago de Tarjeta"],
    # Hoy → «Ingresos»: categorías que cuentan como ingreso (con sus subcategorías, sin especiales)
    "hoy_ingresos_categorias": ["Ingresos"],
    # Categorías con presupuesto por año (van aparte del presupuesto del mes)
    "presup_anual_activo": False,
    # Categorizar a mano propone agregar la palabra clave a la categoría; estas
    # descripciones completas (sin mayúsculas ni acentos) no disparan esa pregunta.
    "sugerencia_excluir": [],
    # Aviso push de vencimientos de tarjeta (feature b1). Opt-in: apagado hasta
    # que el usuario lo prenda. `dias_antes` son los umbrales de antelación (manda
    # un push cuando faltan exactamente N días para un vencimiento IMPAGO); `hora`
    # es la hora local (ART) en que se manda. La dedup vive en venc_notificaciones.
    "venc_notif_activo": False,
    "venc_notif_dias_antes": [3, 1],
    "venc_notif_hora": 9,
    # Número en el ícono de la app: pagos y tarjetas sin pagar que vencen dentro de
    # estos días (más los vencidos). 0 = sin número.
    "badge_dias": 30,
    # Patrones (substring, case-insensitive) que identifican un crédito de tarjeta
    # como PAGO / acreditación / percepción / ajuste — es decir, algo que NO es un
    # gasto del período. Se aplican SOLO a movimientos con monto < 0: si la
    # descripción matchea, el crédito se ignora (es un pago); si NO matchea, el
    # crédito se RESTA del consumo (es un reintegro de comercio, ej. devolución de
    # una compra). Los cargos (monto > 0) siempre cuentan. Usado por
    # _apply_tarjeta_consumo() para que el consumo del widget matchee el total de
    # "Cargos" que muestra el banco. Editable en Config → Importación.
    "tarjeta_consumo_pago_patrones": ["PAGO", "ACREDITAC", "AJUSTE", "PERCEPCION", "RG 5617"],
    # ── Categorización por IA (configurable desde la UI) ─────────────────────
    # Lista de categorías sugeridas que se inyectan en el prompt, y el template
    # del prompt mismo. {categorias} y {desc} son los placeholders disponibles.
    "categorizer_categorias": [
        "Supermercado", "Combustible", "Restaurante", "Farmacia",
        "Entretenimiento", "Viajes", "Ropa", "Tecnología", "Servicios", "Otros",
    ],
    "categorizer_prompt": (
        "Categoriza este gasto de tarjeta de crédito argentina en una sola "
        "palabra o frase corta (ej: {categorias}).\n"
        "Gasto: {desc}\n"
        "Responde solo con la categoría, sin explicación."
    ),
    # ── Fusión automática de duplicados PDF↔scraper (Config → Importación) ───
    "dedup_numero_dias": 10,            # provisoria→definitiva con igual número de operación (0 = no unir)
    "dedup_pdf_scraper_auto": True,
    "dedup_pdf_scraper_dias": 0,        # ventana ±días (0 = misma fecha)
    "dedup_pdf_scraper_tol": 0.0,       # tolerancia de monto (0 = mismo monto al centavo)
    "dedup_pdf_scraper_excluir": [],    # cuentas (fuente) que no se comparan
    # ── Automatización IA (Gemini) — Config → Procesamiento → Categorización ──
    "ia_auto": True,                    # categorizar solos los gastos sin categoría
    "ia_gemini_modelo": "gemini-2.5-flash",
    "ia_lote": 30,                      # movimientos por request a Gemini
    "ia_ejemplos": 40,                  # ejemplos manuales que se le muestran
    "ia_usar_historial": True,          # reusar categoría manual de la misma descripción
    "ia_historial_mayoria": 80,         # % mínimo de la categoría más usada para reusarla; si no llega, queda a mano
    "ia_aprender_reglas": False,        # crear regla (keyword) con lo que resuelve la IA
    # ── Categorías especiales fijas (excluidas de totales/gráficos) ──────────
    # Antes hardcodeadas en db.py (_BUILTIN_SPECIALS). Editables desde la UI;
    # se mergean con las marcadas "Especial" en la tabla categorias y rules.yaml.
    "categorias_especiales_builtin": [
        "Transferencia", "Transferencia Intercuentas", "Pago de Tarjeta",
    ],
    # ── Efectivo y extracciones (Config → Importación) ───────────────────────
    # Cuenta de efectivo predeterminada por moneda ("" = la única cuenta manual
    # con «efectivo» en el nombre, si hay una sola) y palabras que marcan una
    # extracción en el concepto del banco. `extraccion_auto`: las extracciones nuevas
    # (desde `extraccion_auto_desde`) se convierten solas en transferencia a efectivo.
    "efectivo_default_ars": "",
    "efectivo_default_usd": "",
    "extraccion_palabras": ["operacion en efectivo", "banelco", "extraccion de efectivo", "cajero", "atm"],
    "extraccion_auto": False,
    "extraccion_auto_desde": "",
    # ── Tipo de cambio USD para presupuesto ──────────────────────────────────
    # Tipo de cotización a usar al convertir presupuestos/gastos en USD a ARS.
    # Valores: "tarjeta" (oficial + impuestos, default), "oficial", "blue".
    "tc_dolar_tipo": "tarjeta",
    # ── Archivos de los resúmenes (Config → Importación) ─────────────────────
    "guardar_resumenes": True,
    "resumenes_conservar_meses": 24,    # 0 = siempre
}


def config_default(key: str):
    """Default de una clave de config (para que otros módulos no la redefinan)."""
    import copy
    return copy.deepcopy(_DEFAULT_CONFIG.get(key))


def read_user_config() -> dict:
    path = _user_config_path()
    if os.path.exists(path):
        try:
            with open(path) as f:
                data = json.load(f)
            # Ensure required keys exist
            if "usuarios" not in data:
                data["usuarios"] = list(_DEFAULT_CONFIG["usuarios"])
            if "fuente_usuario" not in data:
                data["fuente_usuario"] = dict(_DEFAULT_CONFIG["fuente_usuario"])
            if "reglas_usuario" not in data:
                data["reglas_usuario"] = []
            if "cardholder_usuario" not in data:
                data["cardholder_usuario"] = {}
            return data
        except Exception:
            pass
    return {
        "usuarios":       list(_DEFAULT_CONFIG["usuarios"]),
        "fuente_usuario": dict(_DEFAULT_CONFIG["fuente_usuario"]),
        "reglas_usuario": [],
    }


def write_user_config(data: dict) -> None:
    path = _user_config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
