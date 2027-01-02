import json
from statistics import median
import logging
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from typing import Optional

import yaml

from userctx import get_db_path, get_rules_file

logger = logging.getLogger(__name__)

# ── Lock de escritura por archivo de DB ───────────────────────────────────────
# SQLite solo permite un writer a la vez: si dos threads del proceso (requests
# de la API + jobs del scheduler de scrapers) escriben al mismo tiempo, uno
# espera el busy_timeout y puede terminar en "database is locked". Serializando
# el acceso acá (mismo path de DB → mismo Lock) los writes se hacen cola en vez
# de competir, así ese error deja de poder ocurrir por contención interna.
# scrapers_db.py reusa este mismo registro (mismo archivo, otro módulo) para que
# ambos queden mutuamente excluidos. RLock (no Lock): con ~95 usos de `with
# _conn()` en este archivo, es inevitable que alguna función que ya tiene una
# conexión abierta llame a otra que también abre la suya (mismo thread) — un
# Lock plano haría deadlock ahí; el RLock permite que el mismo thread lo
# reentre sin trabarse, y sigue bloqueando a los demás threads igual.
_db_locks: dict[str, threading.RLock] = {}
_db_locks_meta = threading.Lock()

# Si algo deja el lock tomado sin liberarlo (bug, proceso externo colgado en
# medio de un `with _conn()`), sin timeout acá el próximo request/job queda
# esperando para siempre — y como _conn() se llama sincrónicamente desde
# coroutines, eso congela el event loop entero (todo FastAPI + el scheduler).
# Con timeout, en cambio, ese request falla con un error claro a los 30s en
# vez de trabar la app completa indefinidamente.
DB_LOCK_TIMEOUT = 30


# Profundidad de `with _conn()` anidados en este thread. Dentro de uno, la conexión
# de afuera puede tener una escritura sin commitear: otra conexión del mismo thread
# que quiera escribir (p. ej. el handler de logs → app_log) no puede, y espera el
# busy_timeout entero (15s) con el lock tomado, trabando toda la app.
_conn_tl = threading.local()


def en_conexion() -> bool:
    """True si este thread está dentro de un `with _conn()` (transacción abierta)."""
    return getattr(_conn_tl, "depth", 0) > 0


def _get_db_lock(path: str) -> threading.RLock:
    with _db_locks_meta:
        lock = _db_locks.get(path)
        if lock is None:
            lock = threading.RLock()
            _db_locks[path] = lock
        return lock

# ALL sources use the same
# convention: positive monto = egreso (money going out), negative = ingreso.
# This expression returns the absolute egreso amount for a row, or 0 for income.
_EGRESO_EXPR = "CASE WHEN CAST(monto AS REAL) > 0 THEN CAST(monto AS REAL) ELSE 0 END"

# Gastado NETO: los cargos suman y las devoluciones (créditos con categoría) restan
# dentro de su categoría. Los créditos sin categoría no restan (suelen ser ingresos
# sin clasificar). Se usa agrupando por categoría y con piso en cero por categoría
# (HAVING total > 0, MAX(t, 0) o _neto_por): así las categorías de ingresos, que
# son casi todo créditos, no descuentan nada de lo gastado.
_NETO_EXPR = ("CASE WHEN CAST(monto AS REAL) > 0 OR NULLIF(TRIM(categoria),'') IS NOT NULL "
              "THEN CAST(monto AS REAL) ELSE 0 END")


def _ingreso_por(dim_sql: str, where: str) -> str:
    """
    SELECT de (dim, total): ingresos por `dim`, sin las devoluciones que ya
    restaron de lo gastado. Por categoría: lo que queda en negativo después de
    netear (sueldo, o una devolución que superó lo gastado en el período), más los
    créditos sin categoría. Complementa a _neto_por: ingresos − gastado no cambia.
    """
    return f"""SELECT dim, ROUND(SUM(MAX(-t, 0) + u), 2) AS total FROM (
                 SELECT {dim_sql} AS dim, COALESCE(NULLIF(TRIM(categoria),''),'Sin categoría') AS cat_n,
                        SUM({_NETO_EXPR}) AS t,
                        SUM(CASE WHEN NULLIF(TRIM(categoria),'') IS NULL AND CAST(monto AS REAL) < 0
                                 THEN -CAST(monto AS REAL) ELSE 0 END) AS u
                   FROM gastos_lineas {where} GROUP BY dim, cat_n)
               GROUP BY dim"""


def _neto_por(dim_sql: str, where: str) -> str:
    """
    SELECT de (dim, total): gastado neto por `dim`, neteando devoluciones dentro
    de cada categoría y con piso en cero por categoría. Para agrupar por algo que
    no es la categoría (cuenta, persona, mes) sin que una devolución de una
    categoría descuente gastos de otra.
    """
    return f"""SELECT dim, ROUND(SUM(MAX(t, 0)), 2) AS total FROM (
                 SELECT {dim_sql} AS dim, COALESCE(NULLIF(TRIM(categoria),''),'Sin categoría') AS cat_n,
                        SUM({_NETO_EXPR}) AS t
                   FROM gastos_lineas {where} GROUP BY dim, cat_n)
               GROUP BY dim"""

# Credit-card sources — only used during import to know which sources do NOT
# need their sign flipped (CC parsers already return positive = expense).
_CC_FUENTES = frozenset(("amex", "bbva_mc", "bbva_visa", "galicia_mc"))

# Tarjetas con resumen PDF: además de la fusión configurable (ver
# find_pdf_scraper_pairs), al importar del scraper se descarta con ±5 días lo que
# el PDF ya cubre (ver find_pdf_gasto_for). Las cuentas NO entran en esa
# regla: repiten montos entre días y se perderían movimientos reales.
_PDF_SCRAPER_FUENTES = ("amex", "bbva_mc", "bbva_visa")
# Ventana de fechas (±días) para emparejar un gasto del scraper con el del PDF;
# misma que usa scrapers_db.consolidate_scraper_duplicates.
_PDF_MATCH_DAYS = 5


# Cuota dentro de una descripción. El scraper de Amex agrega el total de la compra
# («CUOTA 02/06 DE 60.000,00») y fecha todas las cuotas el día de la compra.
CUOTA_DESC_RE = re.compile(r"\s*\bCUOTA\s+(\d{1,3})/(\d{1,3})\b(\s+DE\s+[\d.]*\d,\d{2})?",
                           re.IGNORECASE)


def misma_cuota(desc_scraper: str, fecha_scraper, desc_pdf: str, fecha_pdf) -> bool:
    """
    True si un gasto del scraper y uno del PDF son la misma cuota aunque sus
    fechas estén lejos: el PDF la fecha en el cierre de cada resumen y el scraper
    en la compra, así que la distancia crece con el número de cuota. Exige el
    mismo comercio y la misma cuota N/M; el importe lo compara quien llama.
    """
    from datetime import date as _date
    s = CUOTA_DESC_RE.search(desc_scraper or "")
    p = CUOTA_DESC_RE.search(desc_pdf or "")
    if not s or not p:
        return False
    n = int(s.group(1))
    if (n, int(s.group(2))) != (int(p.group(1)), int(p.group(2))):
        return False
    base = lambda d: " ".join(CUOTA_DESC_RE.sub(" ", d).lower().split())
    if base(desc_scraper) != base(desc_pdf):
        return False
    try:
        dias = (_date.fromisoformat(str(fecha_pdf)[:10])
                - _date.fromisoformat(str(fecha_scraper)[:10])).days
    except ValueError:
        return False
    # La cuota N entra en el resumen N-ésimo desde la compra (cierre mensual).
    return -_PDF_MATCH_DAYS <= dias <= 31 * n + 10


def find_pdf_gasto_for(conn, fuente: str, moneda: str, monto, fecha: str,
                       desc: str = "", exclude_ids=()):
    """
    Devuelve el gasto de PDF (archivo_origen no scraper/manual) que cubre un
    consumo del scraper, o None. Usa la conexión recibida. Un gasto-PDF ya conciliado con otro movimiento raw
    (estado='matched') cuenta como consumido: así N compras idénticas no
    absorben una compra legítima extra.
    """
    import difflib
    import re
    from datetime import datetime, timedelta
    try:
        fecha_dt = datetime.fromisoformat(str(fecha)[:10])
        monto_f  = float(monto)
    except (TypeError, ValueError):
        return None
    d_from = (fecha_dt - timedelta(days=_PDF_MATCH_DAYS)).strftime("%Y-%m-%d")
    d_to   = (fecha_dt + timedelta(days=_PDF_MATCH_DAYS)).strftime("%Y-%m-%d")
    excl   = list(exclude_ids)
    excl_sql = f" AND g.id NOT IN ({','.join('?' * len(excl))})" if excl else ""
    rows = conn.execute(
        f"""SELECT g.id, g.fecha, g.descripcion, g.categoria, g.categoria_fuente
            FROM gastos g
            WHERE g.fuente=? AND g.moneda=?
              AND ABS(CAST(g.monto AS REAL) - ?) < 0.02
              AND g.fecha BETWEEN ? AND ?
              AND g.archivo_origen IS NOT NULL
              AND g.archivo_origen NOT IN ('scraper', 'manual')
              AND NOT EXISTS (SELECT 1 FROM movimientos_raw m
                              WHERE m.gasto_id = g.id AND m.estado = 'matched')
              {excl_sql}""",
        (fuente, moneda, monto_f,
         # Una cuota del PDF puede estar fechada meses después de la compra.
         d_from, "9999-12-31" if CUOTA_DESC_RE.search(desc or "") else d_to, *excl),
    ).fetchall()
    rows = [r for r in rows
            if d_from <= str(r["fecha"])[:10] <= d_to
            or misma_cuota(desc, fecha, r["descripcion"], r["fecha"])]
    cuota_re = re.compile(r"\b(\d{1,2}/\d{1,3})\b")
    d_low    = (desc or "").lower().strip()
    cuota_s  = cuota_re.search(d_low)
    best, best_ratio = None, -1.0
    for r in rows:
        dp = str(r["descripcion"] or "").lower().strip()
        cuota_p = cuota_re.search(dp)
        if cuota_s and cuota_p and cuota_s.group(1) != cuota_p.group(1):
            continue
        ratio = difflib.SequenceMatcher(None, dp, d_low).ratio()
        if ratio > best_ratio:
            best, best_ratio = r, ratio
    return best


# Categorías que, por nombre, son de un tipo de movimiento (sembradas por la
# base (tipo_movimiento_v1) en la tabla categoria_tipo).
_CATEGORIA_TIPO_INICIAL = {
    "Transferencia": "transferencia",
    "Transferencia Intercuentas": "transferencia",
    "Pago de Tarjeta": "pago_tarjeta",
    "Créditos tarjeta": "pago_tarjeta",
}
# Lo que SÍ suma o resta en totales y gráficos: ni transferencias ni pagos de
# tarjeta ni lo marcado «No cuenta en mi flujo». Sirve sobre `gastos` y `gastos_lineas`.
_CUENTA_SQL = "(tipo_mov IS NULL AND COALESCE(no_cuenta, 0) = 0)"


# ── Período / Ciclo de cobro ─────────────────────────────────────────────────
# El usuario cobra cerca de fin de mes, así que el "mes contable" no coincide
# con el mes calendario. Cuando el ciclo está activo, los agregados (charts,
# stats, presupuesto) reasignan cada movimiento al período de cobro en vez del
# mes calendario. Los listados/detalle SIEMPRE muestran la fecha real: esto
# solo cambia la expresión de agrupación y el filtro por mes.
#
# Cada período empieza el día en que entró el sueldo del mes anterior (o, si
# no se detecta, el N-ésimo día hábil antes de fin de mes), y el usuario puede
# fijarlo a mano. Ver periodos.py.

def _mes_sql(col: str = "fecha") -> str:
    """Expresión SQL que mapea una fecha (YYYY-MM-DD en `col`) a su período.

    Con el ciclo de cobro apagado es el mes calendario (``substr(col,1,7)``).
    Prendido, cada período empieza el día del cobro del sueldo (ver periodos.py).
    """
    from periodos import mes_sql
    return mes_sql(col) or f"substr({col},1,7)"


def _periodo_de_fecha(fecha: str) -> str:
    """Etiqueta de período (YYYY-MM) para una fecha dada, en Python (espeja _mes_sql)."""
    from periodos import periodo_de
    return periodo_de(fecha)


def periodo_actual() -> str:
    """Etiqueta del período que contiene hoy (mes calendario si está inactivo)."""
    from datetime import date as _date
    return _periodo_de_fecha(_date.today().isoformat())


# Cache de categorías especiales, keyed por DB path (per-usuario). Se invalida
# automáticamente cuando cambia el mtime de gastos.db (donde vive la tabla
# `categorias`) o de rules.yaml, así que cualquier escritura lo refresca solo.
_specials_cache: dict[str, tuple] = {}


def _mtime(path: str) -> float:
    try:
        import os as _os
        return _os.path.getmtime(path)
    except OSError:
        return -1.0


def get_special_categorias() -> set[str]:
    """Nombres de categorías que son de un tipo de movimiento (transferencia, pago
    de tarjeta). Ya no excluyen por sí mismas de los totales (eso lo hace
    `_CUENTA_SQL` sobre el movimiento); se usan para no volver a proponer como
    candidatos lo que ya está marcado."""
    try:
        with _conn() as conn:
            return {r[0] for r in conn.execute("SELECT nombre FROM categoria_tipo").fetchall()}
    except Exception:
        return set(_CATEGORIA_TIPO_INICIAL)


def init_db():
    # Mensajes de las migraciones que se loguean recién al cerrar la transacción:
    # el DBLogHandler escribe en app_log con OTRA conexión, que mientras esta
    # transacción tiene el lock de escritura espera los 15s de busy_timeout por
    # cada logger.info().
    deferred_logs: list[str] = []
    with _conn() as conn:
        # WAL: lecturas concurrentes con una escritura sin bloquearse mutuamente.
        # Es un setting persistente del archivo; basta con setearlo una vez por DB.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")

        # ── Migration tracking ──────────────────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS db_migrations (
                name TEXT PRIMARY KEY,
                applied_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now'))
            )
        """)

        # Suscripciones de Web Push (VAPID) de este usuario. endpoint único:
        # un re-subscribe del mismo navegador hace UPSERT (ver routes/push.py).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS push_subscriptions (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                endpoint   TEXT UNIQUE NOT NULL,
                p256dh     TEXT NOT NULL,
                auth       TEXT NOT NULL,
                ua         TEXT,
                created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now'))
            )
        """)

        # Dedup del notifier de vencimientos: una fila por (fuente|fecha_venc|umbral)
        # ya avisado, para no repetir el mismo push cada hora/día. Ver
        # vencimiento_notifier.py.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS venc_notificaciones (
                clave       TEXT PRIMARY KEY,
                notified_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now'))
            )
        """)

        # Pagos / vencimientos MANUALES (feature b2): servicios, alquiler, etc.
        # que no se scrapean. Entran al mismo notifier de antelación. recurrencia
        # 'mensual' regenera la fila del mes siguiente al marcarse pagado.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pagos (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                descripcion       TEXT NOT NULL,
                monto             REAL,
                moneda            TEXT NOT NULL DEFAULT 'ARS',
                fecha_vencimiento TEXT NOT NULL,
                recurrencia       TEXT NOT NULL DEFAULT 'unico',
                estado            TEXT NOT NULL DEFAULT 'pendiente',
                categoria         TEXT,
                fecha_fin         TEXT,
                created_at        TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now'))
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_pagos_estado ON pagos(estado, fecha_vencimiento)"
        )
        # Migración: fecha_fin para pagos mensuales (tope de la recurrencia).
        pcols = {r[1] for r in conn.execute("PRAGMA table_info(pagos)").fetchall()}
        if "fecha_fin" not in pcols:
            conn.execute("ALTER TABLE pagos ADD COLUMN fecha_fin TEXT")
        # Migración: auto_monto=1 → el monto se actualiza solo con el último
        # gasto que matchea/detecta el pago (ver sync_auto_montos).
        if "auto_monto" not in pcols:
            conn.execute("ALTER TABLE pagos ADD COLUMN auto_monto INTEGER NOT NULL DEFAULT 0")
        # Migración: gasto_id = movimiento con el que se dio por pagado solo (match
        # exacto, ver conciliar_pagos_exactos); gasto_descartado = el que el usuario
        # rechazó al volverlo a pendiente (no se vuelve a usar para ese pago).
        if "gasto_id" not in pcols:
            conn.execute("ALTER TABLE pagos ADD COLUMN gasto_id INTEGER")
        if "gasto_descartado" not in pcols:
            conn.execute("ALTER TABLE pagos ADD COLUMN gasto_descartado INTEGER")
        # Migración: pagado_informado = fecha (YYYY-MM-DD) en que el usuario dijo
        # "lo pagué" sin que el movimiento esté todavía en un import. El pago sigue
        # 'pendiente' (así lo sigue buscando la conciliación) pero no avisa, no va
        # en "Para pagar" ni en la previsión. Al encontrarse el movimiento pasa a 'pagado'.
        if "pagado_informado" not in pcols:
            conn.execute("ALTER TABLE pagos ADD COLUMN pagado_informado TEXT")
        # Migración: generado_desde = pago que al marcarse pagado creó esta fila;
        # si ese pago vuelve a pendiente, se borra (ver update_pago).
        if "generado_desde" not in pcols:
            conn.execute("ALTER TABLE pagos ADD COLUMN generado_desde INTEGER")
        # Día del mes de la serie: sin esto un vencimiento del 31 quedaba en 28 para siempre.
        if "dia_venc" not in pcols:
            conn.execute("ALTER TABLE pagos ADD COLUMN dia_venc INTEGER")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS gastos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha TEXT NOT NULL,
                descripcion TEXT NOT NULL,
                monto TEXT NOT NULL,
                moneda TEXT NOT NULL,
                fuente TEXT NOT NULL,
                categoria TEXT,
                categoria_fuente TEXT,
                archivo_origen TEXT,
                usuario TEXT,
                import_id INTEGER
            )
        """)
        # Altas ya recibidas (clave que pone el navegador): un reenvío no duplica.
        conn.execute("CREATE TABLE IF NOT EXISTS altas (clave TEXT PRIMARY KEY, gasto_id INTEGER NOT NULL)")
        gcols = {r[1] for r in conn.execute("PRAGMA table_info(gastos)").fetchall()}
        if "usuario" not in gcols:
            conn.execute("ALTER TABLE gastos ADD COLUMN usuario TEXT")
        if "import_id" not in gcols:
            conn.execute("ALTER TABLE gastos ADD COLUMN import_id INTEGER")
        if "descripcion_editada" not in gcols:
            conn.execute("ALTER TABLE gastos ADD COLUMN descripcion_editada TEXT")
        if "tc_ars" not in gcols:
            conn.execute("ALTER TABLE gastos ADD COLUMN tc_ars REAL")
        # tc_tipo: tipo de dólar con que la app completó tc_ars (NULL = vino con el
        # resumen y prevalece). Ver completar_tc_usd.
        if "tc_tipo" not in gcols:
            conn.execute("ALTER TABLE gastos ADD COLUMN tc_tipo TEXT")
        # Tipo de movimiento: NULL = gasto/ingreso común; 'transferencia' (entre cuentas
        # propias) y 'pago_tarjeta' no suman ni restan. `no_cuenta` = marca manual «No
        # cuenta en mi flujo». Ver _CUENTA_SQL y la tabla categoria_tipo.
        if "tipo_mov" not in gcols:
            conn.execute("ALTER TABLE gastos ADD COLUMN tipo_mov TEXT")
        if "no_cuenta" not in gcols:
            conn.execute("ALTER TABLE gastos ADD COLUMN no_cuenta INTEGER DEFAULT 0")
        # Qué categorías son (por nombre) de cada tipo; el tipo del movimiento se
        # deriva solo al categorizarlo (triggers). Editable en el futuro desde la UI.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS categoria_tipo (
                nombre TEXT PRIMARY KEY,
                tipo   TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_gastos_tipo_ins AFTER INSERT ON gastos
            BEGIN
                UPDATE gastos SET tipo_mov = (SELECT tipo FROM categoria_tipo WHERE nombre = NEW.categoria)
                 WHERE id = NEW.id;
            END
        """)
        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_gastos_tipo_upd AFTER UPDATE OF categoria ON gastos
            BEGIN
                UPDATE gastos SET tipo_mov = (SELECT tipo FROM categoria_tipo WHERE nombre = NEW.categoria)
                 WHERE id = NEW.id;
            END
        """)

        # Índices de la tabla `gastos`. Todas las listas/agregados filtran y
        # ordenan por estas columnas (ver list_gastos, monthly_summary, charts);
        # sin índices cada query hacía full-scan + sort. IF NOT EXISTS → idempotente.
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gastos_fecha    ON gastos(fecha)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gastos_fuente   ON gastos(fuente)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gastos_categoria ON gastos(categoria)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gastos_import_id ON gastos(import_id)")
        # Listado principal: WHERE moneda=? ... ORDER BY fecha DESC
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gastos_moneda_fecha ON gastos(moneda, fecha)")

        _init_partes(conn)

        # Confirmed transfer pairs — explicit link between egreso and ingreso sides
        conn.execute("""
            CREATE TABLE IF NOT EXISTS transfer_pairs (
                id_out INTEGER NOT NULL,
                id_in  INTEGER NOT NULL,
                PRIMARY KEY (id_out, id_in)
            )
        """)
        # Borre quien borre el movimiento, su vínculo de transferencia no queda colgado.
        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_gastos_borrar_vinculo AFTER DELETE ON gastos
            BEGIN DELETE FROM transfer_pairs WHERE id_out = OLD.id OR id_in = OLD.id; END
        """)

        # Ignored transfer suggestions — pairs the user dismissed as non-transfers
        conn.execute("""
            CREATE TABLE IF NOT EXISTS transfer_ignores (
                id_out INTEGER NOT NULL,
                id_in  INTEGER NOT NULL,
                PRIMARY KEY (id_out, id_in)
            )
        """)

        # Duplicate groups the user dismissed as legitimate repeats (not a
        # duplicate) — keyed by content signature, not ids, since the group's
        # member ids can change (a duplicate row deleted, a new one imported).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS duplicate_ignores (
                fuente      TEXT NOT NULL,
                fecha       TEXT NOT NULL,
                monto       TEXT NOT NULL,
                moneda      TEXT NOT NULL,
                descripcion TEXT NOT NULL,
                PRIMARY KEY (fuente, fecha, monto, moneda, descripcion)
            )
        """)

        # Ciclo de cobro: inicio de cada período (ver periodos.py). origen:
        # 'sueldo' (cobro detectado), 'regla' (día hábil) o 'manual' (Config).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS periodos_cobro (
                mes         TEXT PRIMARY KEY,
                inicio      TEXT NOT NULL,
                origen      TEXT NOT NULL,
                gasto_id    INTEGER,
                actualizado TEXT
            )
        """)

        # Import batches tracking table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS importaciones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fuente TEXT NOT NULL,
                archivo TEXT,
                mes_resumen TEXT,
                fecha_import TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now')),
                cantidad INTEGER DEFAULT 0,
                fecha_venc TEXT
            )
        """)
        # Migrations: add columns to existing installations
        icols = {r[1] for r in conn.execute("PRAGMA table_info(importaciones)").fetchall()}
        if "fecha_venc"     not in icols:
            conn.execute("ALTER TABLE importaciones ADD COLUMN fecha_venc TEXT")
        if "total_ars"      not in icols:
            conn.execute("ALTER TABLE importaciones ADD COLUMN total_ars REAL")
        if "total_usd"      not in icols:
            conn.execute("ALTER TABLE importaciones ADD COLUMN total_usd REAL")
        if "proximo_cierre" not in icols:
            conn.execute("ALTER TABLE importaciones ADD COLUMN proximo_cierre TEXT")
        if "proximo_venc"   not in icols:
            conn.execute("ALTER TABLE importaciones ADD COLUMN proximo_venc TEXT")
        if "archivo_path"    not in icols:
            conn.execute("ALTER TABLE importaciones ADD COLUMN archivo_path TEXT")
        if "archivo_purgado" not in icols:
            conn.execute("ALTER TABLE importaciones ADD COLUMN archivo_purgado INTEGER DEFAULT 0")

        # Cuentas iniciales: solo se siembran cuando la tabla se crea (usuario nuevo). Antes se
        # re-insertaban en cada arranque, así que una cuenta borrada volvía al reiniciar.
        _cuentas_nueva = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='cuentas'"
        ).fetchone() is None
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cuentas (
                fuente TEXT PRIMARY KEY,
                nombre TEXT,
                saldo REAL DEFAULT 0,
                moneda TEXT DEFAULT 'ARS',
                fecha_actualizacion TEXT,
                activa INTEGER DEFAULT 1,
                auto_saldo INTEGER DEFAULT 1
            )
        """)
        ccols = {r[1] for r in conn.execute("PRAGMA table_info(cuentas)").fetchall()}
        # Ícono de la cuenta: emoji y/o imagen (archivo en iconos/ del usuario); icono_v
        # cambia con cada edición para que el navegador no use una imagen vieja.
        conn.execute("CREATE TABLE IF NOT EXISTS extracciones_ignoradas (gasto_id INTEGER PRIMARY KEY)")
        # Palabras del banco que identifican transferencias hacia/desde una cuenta que no
        # trae sus propios depósitos y retiros (IOL): la otra punta se crea al confirmar.
        if "punta_palabras" not in ccols:
            conn.execute("ALTER TABLE cuentas ADD COLUMN punta_palabras TEXT")
            conn.execute("UPDATE cuentas SET punta_palabras = 'invertironline, iol' "
                         "WHERE fuente IN ('invertironline','manual_iol_usd')")
        # Cuentas archivadas: salen de Hoy, de los totales y de los selectores, y su scraper se
        # pausa (archivo_pausa recuerda que lo pausó el archivo, para reanudarlo al desarchivar).
        for _c in ("archivada INTEGER DEFAULT 0", "archivo_pausa INTEGER DEFAULT 0"):
            if _c.split()[0] not in ccols:
                conn.execute(f"ALTER TABLE cuentas ADD COLUMN {_c}")
        # Reservas de Mercado Pago: «Transferencia hacia Reserva X» se empareja por el nombre.
        conn.execute("UPDATE cuentas SET punta_palabras = nombre "
                     "WHERE fuente LIKE 'mp_reserva_%' AND punta_palabras IS NULL")
        for _c in ("icono_emoji TEXT", "icono_img TEXT", "icono_v INTEGER"):
            if _c.split()[0] not in ccols:
                conn.execute(f"ALTER TABLE cuentas ADD COLUMN {_c}")
        if "tipo" not in ccols:
            conn.execute("ALTER TABLE cuentas ADD COLUMN tipo TEXT DEFAULT 'auto'")
        if "cuenta_tipo" not in ccols:
            conn.execute("ALTER TABLE cuentas ADD COLUMN cuenta_tipo TEXT DEFAULT 'bank'")
            cc_list = "','".join(_CC_FUENTES)
            conn.execute(f"UPDATE cuentas SET cuenta_tipo='credit_card' WHERE fuente IN ('{cc_list}')")
        if "saldo_usd" not in ccols:
            conn.execute("ALTER TABLE cuentas ADD COLUMN saldo_usd REAL DEFAULT 0")
            # Credit cards can have both ARS and USD charges
            conn.execute(
                "UPDATE cuentas SET moneda='MULTI' WHERE fuente IN ('amex','bbva_mc','bbva_visa','galicia_mc')"
            )
        if "orden" not in ccols:
            # Orden custom de las cuentas (tab, chips y combos). Backfill con el
            # orden actual (activa primero, luego alfabético) para no alterar la
            # disposición existente al actualizar.
            conn.execute("ALTER TABLE cuentas ADD COLUMN orden INTEGER")
            existentes = conn.execute(
                "SELECT fuente FROM cuentas ORDER BY activa DESC, fuente"
            ).fetchall()
            for i, r in enumerate(existentes):
                conn.execute("UPDATE cuentas SET orden=? WHERE fuente=?", (i, r[0]))
        if "color" not in ccols:
            conn.execute("ALTER TABLE cuentas ADD COLUMN color TEXT")
        if "short_name" not in ccols:
            conn.execute("ALTER TABLE cuentas ADD COLUMN short_name TEXT")
        # scraper_instances: cada cuenta auto-alimentada apunta a una instancia con sus
        # credenciales, schedule y estado (puede haber varias del mismo banco).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS scraper_instances (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                banco TEXT NOT NULL,
                nombre TEXT NOT NULL,
                config TEXT NOT NULL,
                config_encrypted INTEGER DEFAULT 0,
                schedule TEXT,
                enabled INTEGER DEFAULT 1,
                ultimo_run TEXT,
                ultimo_ok TEXT,
                estado TEXT DEFAULT 'idle',
                error_msg TEXT,
                saldo_ars REAL,
                saldo_usd REAL,
                movimientos_nuevos INTEGER DEFAULT 0,
                last_log TEXT,
                created_at TEXT DEFAULT (datetime('now')),
                updated_at TEXT DEFAULT (datetime('now'))
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_scraper_instances_banco "
            "ON scraper_instances(banco)"
        )
        if "scraper_instance_id" not in ccols:
            conn.execute(
                "ALTER TABLE cuentas ADD COLUMN scraper_instance_id INTEGER "
                "REFERENCES scraper_instances(id)"
            )
        if "scraper_product_key" not in ccols:
            conn.execute("ALTER TABLE cuentas ADD COLUMN scraper_product_key TEXT")
        # parser_type: qué parser usa la cuenta para sus PDF.
        if "parser_type" not in ccols:
            conn.execute("ALTER TABLE cuentas ADD COLUMN parser_type TEXT")
        # consumo_movs: qué movimientos sumó el scraper en el consumo del período abierto.
        if "consumo_movs" not in ccols:
            conn.execute("ALTER TABLE cuentas ADD COLUMN consumo_movs TEXT")
        if _cuentas_nueva:
            conn.execute(
                "INSERT OR IGNORE INTO cuentas (fuente,nombre,saldo,moneda,activa,auto_saldo,tipo,cuenta_tipo,orden) "
                "VALUES ('manual_efectivo','Efectivo',0,'ARS',1,0,'manual','bank',0)"
            )

        conn.execute("""
            CREATE TABLE IF NOT EXISTS presupuestos (
                categoria TEXT PRIMARY KEY,
                monto_mensual REAL DEFAULT 0,
                moneda TEXT DEFAULT 'ARS'
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS presupuestos_usuario (
                usuario TEXT PRIMARY KEY,
                monto_mensual REAL DEFAULT 0,
                moneda TEXT DEFAULT 'ARS'
            )
        """)

        # Presupuesto temporal (effective-dated / vigencias): cada cambio se guarda
        # con el mes desde el que rige. La resolución para un mes M toma, por
        # categoría/usuario, la fila con el mayor desde_mes <= M. monto_mensual NULL
        # es un "tombstone" (baja): la categoría deja de tener presupuesto desde ese
        # mes en adelante, sin borrar la historia anterior.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS presupuesto_vigencia (
                categoria     TEXT NOT NULL,
                desde_mes     TEXT NOT NULL,
                monto_mensual REAL,
                moneda        TEXT DEFAULT 'ARS',
                PRIMARY KEY (categoria, desde_mes)
            )
        """)
        cols = [r[1] for r in conn.execute("PRAGMA table_info(presupuesto_vigencia)").fetchall()]
        if "periodo" not in cols:   # 'mensual' | 'anual'
            conn.execute("ALTER TABLE presupuesto_vigencia ADD COLUMN periodo TEXT DEFAULT 'mensual'")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS presupuesto_usuario_vigencia (
                usuario       TEXT NOT NULL,
                desde_mes     TEXT NOT NULL,
                monto_mensual REAL,
                moneda        TEXT DEFAULT 'ARS',
                PRIMARY KEY (usuario, desde_mes)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS categorias (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre   TEXT NOT NULL UNIQUE,
                parent   INTEGER REFERENCES categorias(id),
                orden    INTEGER DEFAULT 0,
                especial INTEGER DEFAULT 0
            )
        """)
        # Emoji propio de la categoría (se dibuja monocromático en su cuadrito).
        ccols = {r[1] for r in conn.execute("PRAGMA table_info(categorias)").fetchall()}
        if "emoji" not in ccols:
            conn.execute("ALTER TABLE categorias ADD COLUMN emoji TEXT")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS custom_charts (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre    TEXT NOT NULL,
                tipo      TEXT NOT NULL DEFAULT 'bar',
                dimension TEXT NOT NULL DEFAULT 'categoria',
                metrica   TEXT NOT NULL DEFAULT 'egresos',
                filtros   TEXT NOT NULL DEFAULT '{}'
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS chart_layout (
                position INTEGER PRIMARY KEY,
                chart_id TEXT NOT NULL
            )
        """)

        # ── Tablas del scraper (staging + estado) ──────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS movimientos_raw (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                fuente        TEXT NOT NULL,
                tarjeta       TEXT,
                fecha         TEXT NOT NULL,
                fecha_proceso TEXT,
                descripcion   TEXT NOT NULL,
                monto         TEXT NOT NULL,
                moneda        TEXT NOT NULL DEFAULT 'ARS',
                scraped_at    TEXT NOT NULL,
                estado        TEXT NOT NULL DEFAULT 'new',
                gasto_id      INTEGER REFERENCES gastos(id),
                confianza     REAL,
                raw_data      TEXT
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_raw_fuente_fecha "
            "ON movimientos_raw(fuente, fecha)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_raw_estado ON movimientos_raw(estado)"
        )

        conn.execute("""
            CREATE TABLE IF NOT EXISTS scraper_status (
                fuente              TEXT PRIMARY KEY,
                ultimo_run          TEXT,
                ultimo_ok           TEXT,
                estado              TEXT DEFAULT 'idle',
                error_msg           TEXT,
                saldo_ars           REAL,
                saldo_usd           REAL,
                movimientos_nuevos  INTEGER DEFAULT 0
            )
        """)
        # (las filas de scraper_status se crean al primer upsert de cada banco)

        # ── One-time migrations ─────────────────────────────────────────────────
        _run_migrations(conn, deferred_logs)

    for _msg in deferred_logs:
        logger.info(_msg)


def _run_migrations(conn, deferred_logs: list | None = None):
    """
    Pasos que corren una sola vez por base: datos iniciales y cifrado de
    credenciales.  Acá NO van correcciones de datos de una instalación puntual
    (ver CLAUDE.md); los cambios de esquema van en init_db().
    """
    done = {r[0] for r in conn.execute("SELECT name FROM db_migrations").fetchall()}

    if "categorias_seed_v1" not in done:
        # v0.5.68: populate categorias table from rules.yaml on first run.
        # Subsequent edits go through the category manager UI → DB only.
        try:
            with open(get_rules_file()) as _f:
                _rdata = yaml.safe_load(_f) or {}
            for _i, _r in enumerate(_rdata.get("reglas", [])):
                _nombre = (_r.get("categoria") or "").strip()
                if not _nombre:
                    continue
                _especial = 1 if _r.get("especial") else 0
                conn.execute(
                    "INSERT OR IGNORE INTO categorias (nombre, orden, especial) VALUES (?,?,?)",
                    (_nombre, _i, _especial),
                )
            # Un usuario nuevo arranca también con «Ingresos» y las categorías especiales
            # del sistema (transferencias y pagos de tarjeta no cuentan como gasto), y todas
            # con su emoji. Esta migración solo corre en una base nueva: no toca a los existentes.
            _n = conn.execute("SELECT COUNT(*) FROM categorias").fetchone()[0]
            for _j, (_nombre, _especial) in enumerate((
                ("Ingresos", 0), ("Transferencia", 1), ("Transferencia Intercuentas", 1),
                ("Pago de Tarjeta", 1), ("Créditos tarjeta", 1),
            )):
                conn.execute(
                    "INSERT OR IGNORE INTO categorias (nombre, orden, especial) VALUES (?,?,?)",
                    (_nombre, _n + _j, _especial),
                )
            _emojis = {
                "Supermercado": "🛒", "Combustible": "⛽", "Restaurante": "🍽", "Farmacia": "💊",
                "Entretenimiento": "🎬", "Viajes": "✈", "Tecnología": "💻", "Ropa": "👕",
                "Servicios": "⚡", "Educación": "📚", "Salud": "🩺", "Impuestos": "🏛",
                "Seguros": "🛡", "Hogar": "🏠", "Deporte": "⚽", "Mascotas": "🐾", "Belleza": "💇",
                "Ingresos": "💰", "Transferencia": "🔁", "Transferencia Intercuentas": "🔁",
                "Pago de Tarjeta": "💳", "Créditos tarjeta": "💳",
            }
            for _nombre, _emo in _emojis.items():
                conn.execute("UPDATE categorias SET emoji=? WHERE nombre=? AND emoji IS NULL", (_emo, _nombre))
        except Exception:
            pass
        conn.execute("INSERT INTO db_migrations (name) VALUES ('categorias_seed_v1')")

    if "encrypt_scraper_configs_v1" not in done:
        # Las instancias creadas sin scraper_encryption_key quedaron con las
        # credenciales en texto plano en la DB. Ahora siempre hay clave
        # (autogenerada si hace falta): se cifran las filas que faltan.
        try:
            from scraper_crypto import encrypt_str as _enc
            for _r in conn.execute(
                "SELECT id, config FROM scraper_instances "
                "WHERE COALESCE(config_encrypted,0)=0 AND config IS NOT NULL AND config != ''"
            ).fetchall():
                _data, _ok = _enc(_r[1])
                if _ok:
                    conn.execute(
                        "UPDATE scraper_instances SET config=?, config_encrypted=1 WHERE id=?",
                        (_data, _r[0]),
                    )
            conn.execute("INSERT INTO db_migrations (name) VALUES ('encrypt_scraper_configs_v1')")
        except sqlite3.OperationalError:
            pass  # tabla scraper_instances aún no existe: corre en la próxima

    if "tipo_movimiento_v1" not in done:
        # Qué categorías iniciales son transferencia o pago de tarjeta.
        for _n, _t in _CATEGORIA_TIPO_INICIAL.items():
            conn.execute("INSERT OR IGNORE INTO categoria_tipo (nombre, tipo) VALUES (?,?)", (_n, _t))
        conn.execute("INSERT INTO db_migrations (name) VALUES ('tipo_movimiento_v1')")

    # app_log table — creada directamente con el conn existente para evitar
    # el conflicto de lock que ocurriría si abriéramos una segunda conexión
    # mientras _run_migrations ya tiene una transacción activa.
    conn.execute("""
        CREATE TABLE IF NOT EXISTS app_log (
            id      INTEGER PRIMARY KEY AUTOINCREMENT,
            ts      TEXT    NOT NULL,
            level   TEXT    NOT NULL DEFAULT 'INFO',
            source  TEXT,
            message TEXT    NOT NULL
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_app_log_id "
        "ON app_log(id DESC)"
    )


@contextmanager
def conexion_compartida():
    """
    Para pedidos que consultan muchas veces (presupuesto): los `_conn()` de este
    thread reusan una sola conexión. Abrir y cerrar por cada consulta obliga a
    SQLite a volcar el WAL a disco, que en la Raspberry son segundos. El lock se
    sigue tomando consulta por consulta, así no frena a los demás pedidos.
    """
    if getattr(_conn_tl, "compartida", None):
        yield
        return
    path = get_db_path()
    conn = _abrir(path)
    _conn_tl.compartida = (path, conn)
    try:
        yield
    finally:
        _conn_tl.compartida = None
        conn.close()


def indexar_gastos_por_periodo() -> None:
    """
    Para el año entero, que filtra por período unas 60 veces: dentro de
    `conexion_compartida`, copia `gastos_lineas` a una tabla temporal indexada
    por período. Tapa a la vista solo en esa conexión, así las consultas no
    cambian. Llamarla después de cualquier escritura de gastos del pedido.
    """
    comp = getattr(_conn_tl, "compartida", None)
    if not comp:
        return
    periodo = _mes_sql()
    with _conn() as conn:
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("CREATE TEMP TABLE IF NOT EXISTS gastos_lineas AS SELECT * FROM main.gastos_lineas")
        conn.execute(f"CREATE INDEX IF NOT EXISTS temp.idx_periodo ON gastos_lineas({periodo})")


def _abrir(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=15.0)
    conn.row_factory = sqlite3.Row
    # Con el lock de `_conn` serializando los writes del proceso, este
    # busy_timeout ya es solo un colchón para lo que no controlamos
    # (checkpoints de WAL, procesos externos) — no debería llegar a usarse.
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


@contextmanager
def _conn():
    path = get_db_path()
    lock = _get_db_lock(path)
    if not lock.acquire(timeout=DB_LOCK_TIMEOUT):
        raise TimeoutError(
            f"No se pudo obtener el lock de DB para {path} tras {DB_LOCK_TIMEOUT}s "
            "(posible deadlock en otro thread/job)"
        )
    _conn_tl.depth = getattr(_conn_tl, "depth", 0) + 1
    try:
        comp = getattr(_conn_tl, "compartida", None)
        propia = not comp or comp[0] != path
        conn = _abrir(path) if propia else comp[1]
        try:
            yield conn
            conn.commit()
        except BaseException:
            if not propia:      # la conexión sigue viva: descartar lo a medias
                conn.rollback()
            raise
        finally:
            if propia:
                conn.close()
    finally:
        _conn_tl.depth -= 1
        lock.release()
        if _conn_tl.depth == 0:
            # Logs emitidos con la transacción abierta: se escriben ahora que cerró.
            try:
                from app_log import flush_pendientes
                flush_pendientes()
            except Exception:
                pass


def insert_gastos(gastos: list[dict], import_info: dict = None) -> int:
    with _conn() as conn:
        import_id = None
        if import_info:
            cur = conn.execute(
                "INSERT INTO importaciones "
                "(fuente, archivo, mes_resumen, fecha_venc, total_ars, total_usd, proximo_cierre, proximo_venc) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (import_info.get("fuente"), import_info.get("archivo"),
                 import_info.get("mes_resumen"), import_info.get("fecha_venc"),
                 import_info.get("total_ars"), import_info.get("total_usd"),
                 import_info.get("proximo_cierre"), import_info.get("proximo_venc")),
            )
            import_id = cur.lastrowid

        # rowcount no cuenta lo que hacen los triggers (total_changes sí, y duplicaba la cuenta)
        cur = conn.executemany(
            """INSERT INTO gastos
               (fecha, descripcion, monto, moneda, fuente, categoria, categoria_fuente, archivo_origen, usuario, import_id, tc_ars)
               VALUES (:fecha, :descripcion, :monto, :moneda, :fuente, :categoria, :categoria_fuente, :archivo_origen, :usuario, :import_id, :tc_ars)""",
            [
                {
                    **g,
                    "fecha":    str(g["fecha"]),
                    "monto":    str(g["monto"]),
                    "usuario":  g.get("usuario"),
                    "import_id": import_id,
                    "tc_ars":   g.get("tc_ars"),
                }
                for g in gastos
            ],
        )
        count = cur.rowcount
        if import_id:
            conn.execute("UPDATE importaciones SET cantidad = ? WHERE id = ?", (count, import_id))
        return count


def importacion_exists(fuente: str, archivo: str) -> bool:
    """True si ya existe una importación de este archivo para esta fuente."""
    with _conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM importaciones WHERE fuente=? AND archivo=? LIMIT 1",
            (fuente, archivo),
        ).fetchone()
    return row is not None


def nombre_para_resumen(fuente: str, archivo: str, fecha_venc: str | None) -> str | None:
    """Con qué nombre registrar un resumen cuyo archivo ya figura importado: None si es
    el mismo. Solo cuando los dos tienen vencimiento y son de meses distintos se sabe que
    es otro (los bancos repiten el nombre), y se le agrega el mes."""
    with _conn() as conn:
        previos = [r[0] for r in conn.execute(
            "SELECT fecha_venc FROM importaciones WHERE fuente=? AND archivo=?", (fuente, archivo))]
    if not previos:
        return archivo
    mes = str(fecha_venc or "")[:7]
    if fuente not in _CC_FUENTES or not mes or any(not v or str(v)[:7] == mes for v in previos):
        return None
    base, ext = os.path.splitext(archivo)
    nuevo = f"{base} ({mes}){ext}"
    return None if importacion_exists(fuente, nuevo) else nuevo


def importacion_exists_mes(fuente: str, mes_resumen: str) -> bool:
    """True si ya existe una importación para esta fuente y mes (YYYY-MM)."""
    with _conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM importaciones WHERE fuente=? AND mes_resumen=? LIMIT 1",
            (fuente, mes_resumen),
        ).fetchone()
    return row is not None


def list_importaciones() -> list[dict]:
    with _conn() as conn:
        rows = conn.execute(
            # Los movimientos que tiene HOY cada importación (el guardado quedaba inflado)
            "SELECT id, fuente, archivo, mes_resumen, fecha_import, fecha_venc, "
            "(SELECT COUNT(*) FROM gastos g WHERE g.import_id = importaciones.id) AS cantidad, "
            "archivo_path, archivo_purgado "
            "FROM importaciones ORDER BY id DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def venc_notif_already_sent(clave: str) -> bool:
    """True si ya se mandó el push de vencimiento para esta clave (fuente|fecha|umbral)."""
    with _conn() as conn:
        return conn.execute(
            "SELECT 1 FROM venc_notificaciones WHERE clave = ?", (clave,)
        ).fetchone() is not None


def venc_notif_mark_sent(clave: str) -> None:
    """Marca una clave como ya notificada (idempotente)."""
    with _conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO venc_notificaciones (clave) VALUES (?)", (clave,)
        )


# ── Pagos / vencimientos manuales (feature b2) ────────────────────────────────

_RECUR_MESES = {"mensual": 1, "bimestral": 2, "trimestral": 3}


def _add_months_full_date(iso_date: str, n: int, dia: int | None = None) -> str:
    """Suma n meses a 'YYYY-MM-DD', clampeando el día al último del mes destino.
    `dia` = día del mes de la serie, para recuperarlo después de un mes corto."""
    import calendar
    from datetime import date
    d = date.fromisoformat(str(iso_date)[:10])
    total = d.month - 1 + n
    y, m = d.year + total // 12, total % 12 + 1
    last = calendar.monthrange(y, m)[1]
    return date(y, m, min(dia or d.day, last)).isoformat()


def _dia_serie(row) -> int:
    return row["dia_venc"] or int(str(row["fecha_vencimiento"])[8:10])


def _siguiente_pago(conn, row, fecha: str):
    """El pago que sigue a `row`: el que se generó desde él (aunque después se le haya
    cambiado la fecha) o, si no, uno de la misma serie en la fecha calculada."""
    return (conn.execute("SELECT * FROM pagos WHERE generado_desde = ? LIMIT 1", (row["id"],)).fetchone()
            or conn.execute(
                "SELECT * FROM pagos WHERE descripcion = ? AND moneda = ? AND recurrencia = ? "
                "AND substr(fecha_vencimiento,1,10) = ? LIMIT 1",
                (row["descripcion"], row["moneda"], row["recurrencia"], fecha[:10])).fetchone())


def generar_proximos_pagos() -> int:
    """
    Pagos recurrentes: si un pendiente ya venció y todavía no existe el del
    período siguiente, lo genera (pendiente, mismo monto/categoría/auto_monto),
    sin esperar a que el anterior se marque pagado. El vencido queda pendiente
    para que se vea que falta pagarlo. Respeta fecha_fin. Idempotente.
    Devuelve cuántas filas creó.
    """
    from datetime import datetime, timezone, timedelta
    hoy = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=-3))).date().isoformat()
    creados = 0
    with _conn() as conn:
        pend = conn.execute(
            "SELECT * FROM pagos WHERE estado = 'pendiente' AND recurrencia != 'unico' "
            "AND substr(fecha_vencimiento,1,10) < ?", (hoy,)).fetchall()
        for row in pend:
            meses = _RECUR_MESES.get(row["recurrencia"])
            if not meses:
                continue
            cur = row
            for _ in range(36):   # tope de seguridad por si pasaron muchos períodos
                dia = _dia_serie(cur)
                nueva = _add_months_full_date(cur["fecha_vencimiento"], meses, dia)
                fin = cur["fecha_fin"]
                if fin and nueva > str(fin)[:10]:
                    break
                sig = _siguiente_pago(conn, cur, nueva)
                if not sig:
                    conn.execute(
                        "INSERT INTO pagos (descripcion, monto, moneda, fecha_vencimiento, recurrencia, "
                        "categoria, fecha_fin, auto_monto, generado_desde, dia_venc) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (cur["descripcion"], cur["monto"], cur["moneda"], nueva,
                         cur["recurrencia"], cur["categoria"], fin, cur["auto_monto"], cur["id"], dia))
                    creados += 1
                    sig = _siguiente_pago(conn, cur, nueva)
                if str(sig["fecha_vencimiento"])[:10] >= hoy:
                    break
                cur = sig
    return creados


def conciliar_pagos_exactos() -> int:
    """
    Da por pagado un pago manual pendiente solo cuando el match es seguro: hay
    UN único movimiento de egreso con la misma moneda, el mismo monto al centavo,
    dentro de ±N días del vencimiento (Config → Vencimientos), de la misma
    categoría si el pago tiene una, y que no está usado por otro pago ni fue
    rechazado para este. Lo que no es exacto queda como "Detectado" en Pagos,
    para confirmar a mano. Devuelve cuántos marcó.
    """
    from user_config import read_user_config
    cfg = read_user_config()
    try:
        dias = int(cfg.get("venc_pago_match_dias", 8) or 8)
    except (TypeError, ValueError):
        dias = 8
    marcados = 0
    with _conn() as conn:
        pend = conn.execute(
            "SELECT * FROM pagos WHERE estado = 'pendiente' AND monto IS NOT NULL "
            "AND (date(substr(fecha_vencimiento,1,10), ?) <= date('now','-3 hours') "
            "     OR pagado_informado IS NOT NULL)",
            (f"-{dias} days",)).fetchall()
        usados = {r[0] for r in conn.execute(
            "SELECT gasto_id FROM pagos WHERE gasto_id IS NOT NULL").fetchall()}
    for p in pend:
        if p["pagado_informado"]:
            # El usuario ya dijo que lo pagó: alcanza con UN movimiento parecido
            # (mismo criterio que "Detectado": monto ± tolerancia, ±N días, categoría).
            cand = [m["id"] for m in find_pago_gasto_matches(dict(p))
                    if m["id"] not in usados and m["id"] != p["gasto_descartado"]]
            if len(cand) == 1:
                with _conn() as conn:
                    conn.execute("UPDATE pagos SET gasto_id = ? WHERE id = ?", (cand[0], p["id"]))
                mark_pago_pagado(p["id"])
                usados.add(cand[0])
                marcados += 1
                continue
        monto = abs(float(p["monto"]))
        if monto <= 0:
            continue
        params = {"moneda": (p["moneda"] or "ARS").upper(), "monto": monto,
                  "fecha": str(p["fecha_vencimiento"])[:10],
                  "neg": f"-{dias} days", "pos": f"+{dias} days"}
        cat_clause = ""
        if (p["categoria"] or "").strip():
            params["cat"] = p["categoria"].strip()
            cat_clause = "AND LOWER(TRIM(categoria)) = LOWER(TRIM(:cat))"
        with _conn() as conn:
            rows = conn.execute(f"""
                SELECT id FROM gastos
                WHERE moneda = :moneda
                  AND ABS(CAST(monto AS REAL) - :monto) < 0.005
                  AND fecha >= date(:fecha, :neg) AND fecha <= date(:fecha, :pos)
                  {cat_clause}
            """, params).fetchall()
        ids = [r[0] for r in rows if r[0] not in usados and r[0] != p["gasto_descartado"]]
        if len(ids) != 1:
            continue
        with _conn() as conn:
            conn.execute("UPDATE pagos SET gasto_id = ? WHERE id = ?", (ids[0], p["id"]))
        mark_pago_pagado(p["id"])
        usados.add(ids[0])
        marcados += 1
    return marcados


def list_pagos(estado: str | None = None) -> list[dict]:
    """Lista pagos manuales; si estado se pasa, filtra ('pendiente'/'pagado')."""
    generar_proximos_pagos()
    conciliar_pagos_exactos()
    q = "SELECT * FROM pagos"
    params: list = []
    if estado:
        q += " WHERE estado = ?"
        params.append(estado)
    q += " ORDER BY (estado='pagado'), fecha_vencimiento"
    with _conn() as conn:
        return [dict(r) for r in conn.execute(q, params).fetchall()]


def add_pago(descripcion: str, monto, moneda: str, fecha_vencimiento: str,
             recurrencia: str = "unico", categoria: str = "",
             fecha_fin: str = "", auto_monto: bool = False) -> int:
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO pagos (descripcion, monto, moneda, fecha_vencimiento, "
            "recurrencia, categoria, fecha_fin, auto_monto) VALUES (?,?,?,?,?,?,?,?)",
            (descripcion, monto, moneda or "ARS", fecha_vencimiento,
             recurrencia if recurrencia in ("unico", *_RECUR_MESES) else "unico",
             categoria or None, fecha_fin or None, 1 if auto_monto else 0),
        )
        return cur.lastrowid


def update_pago(pago_id: int, fields: dict) -> None:
    cols = {"descripcion", "monto", "moneda", "fecha_vencimiento",
            "recurrencia", "estado", "categoria", "fecha_fin", "auto_monto",
            "pagado_informado"}
    sets, params = [], []
    if fields.get("estado") == "pendiente":
        # Volver a pendiente un pago que se dio por pagado solo = ese movimiento
        # no era el pago: se descarta para que no se vuelva a marcar con él.
        # También deja de estar "a confirmar".
        sets.append("gasto_descartado = COALESCE(gasto_id, gasto_descartado), gasto_id = NULL, "
                    "pagado_informado = NULL")
        fields = {k: v for k, v in fields.items() if k != "pagado_informado"}
    for k, v in fields.items():
        if k in cols:
            sets.append(f"{k} = ?")
            params.append(v)
    if not sets:
        return
    params.append(pago_id)
    with _conn() as conn:
        if fields.get("estado") == "pendiente":
            _borrar_siguiente_generado(conn, pago_id)
        if fields.get("fecha_vencimiento"):   # fecha cambiada a mano: la serie toma ese día
            conn.execute("UPDATE pagos SET dia_venc = NULL WHERE id = ? "
                         "AND substr(fecha_vencimiento,1,10) <> ?",
                         (pago_id, str(fields["fecha_vencimiento"])[:10]))
        conn.execute(f"UPDATE pagos SET {', '.join(sets)} WHERE id = ?", params)


def _borrar_siguiente_generado(conn, pago_id: int) -> None:
    """
    Al deshacer un "Pagado", borra el pago siguiente que ese marcado había
    creado, si sigue intacto. Si el original ya venció no se borra: el
    siguiente corresponde igual (generar_proximos_pagos lo volvería a crear).
    Llamar ANTES de cambiar el estado del original.
    """
    from datetime import datetime, timezone, timedelta
    hoy = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=-3))).date().isoformat()
    row = conn.execute("SELECT estado, fecha_vencimiento FROM pagos WHERE id = ?", (pago_id,)).fetchone()
    if not row or row["estado"] != "pagado" or str(row["fecha_vencimiento"])[:10] < hoy:
        return
    conn.execute(
        "DELETE FROM pagos WHERE generado_desde = ? AND estado = 'pendiente' "
        "AND gasto_id IS NULL AND pagado_informado IS NULL", (pago_id,))


def delete_pago(pago_id: int) -> None:
    with _conn() as conn:
        conn.execute("DELETE FROM pagos WHERE id = ?", (pago_id,))


def mark_pago_pagado(pago_id: int, regenerate: bool = True) -> dict | None:
    """
    Marca un pago como pagado. Si es 'mensual'/'bimestral'/'trimestral',
    regenerate=True y todavía no se pasó de fecha_fin, genera la fila del
    próximo período (pendiente). Con regenerate=False ("Finalizar") cierra la
    serie sin generar la próxima. Devuelve el nuevo pago generado o None.
    """
    with _conn() as conn:
        row = conn.execute("SELECT * FROM pagos WHERE id = ?", (pago_id,)).fetchone()
        if not row:
            return None
        monto = row["monto"]
        auto  = bool(row["auto_monto"]) if "auto_monto" in row.keys() else False
        if auto:
            # Monto = el del gasto realmente pagado (si se lo detecta). Así la
            # fila pagada refleja lo que salió y la próxima arranca con ese valor.
            # El movimiento ya confirmado manda; si no hay, el detectado más cercano.
            g = row["gasto_id"] and conn.execute(
                "SELECT ABS(monto) AS monto FROM gastos WHERE id = ?", (row["gasto_id"],)).fetchone()
            mt = [g] if g else find_pago_gasto_matches(dict(row))
            if mt:
                monto = float(mt[0]["monto"])
                conn.execute("UPDATE pagos SET monto = ? WHERE id = ?", (monto, pago_id))
        conn.execute("UPDATE pagos SET estado = 'pagado' WHERE id = ?", (pago_id,))
        meses = _RECUR_MESES.get(row["recurrencia"])
        if regenerate and meses:
            dia = _dia_serie(row)
            nueva = _add_months_full_date(row["fecha_vencimiento"], meses, dia)
            fin = row["fecha_fin"] if "fecha_fin" in row.keys() else None
            if fin and str(nueva)[:10] > str(fin)[:10]:
                return None  # la próxima caería después de fecha_fin → fin de serie
            sig = _siguiente_pago(conn, row, nueva)
            if sig:
                # Ya se había generado sola al vencer el anterior; con
                # "monto = último pagado" le pasamos el importe realmente pagado.
                if auto and sig["estado"] == "pendiente":
                    conn.execute("UPDATE pagos SET monto = ? WHERE id = ?", (monto, sig["id"]))
                return None
            cur = conn.execute(
                "INSERT INTO pagos (descripcion, monto, moneda, fecha_vencimiento, "
                "recurrencia, categoria, fecha_fin, auto_monto, generado_desde, dia_venc) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (row["descripcion"], monto, row["moneda"], nueva,
                 row["recurrencia"], row["categoria"], fin, 1 if auto else 0, pago_id, dia),
            )
            return {"id": cur.lastrowid, "fecha_vencimiento": nueva}
    return None


def sync_auto_montos(pagos: list[dict]) -> None:
    """
    Para los pagos pendientes con auto_monto=1 que tienen un gasto detectado,
    actualiza `monto` con el del gasto más cercano (in place y en la DB). Se
    llama al listar, así la lista y la home ya muestran el último importe.
    """
    for p in pagos:
        if p.get("estado") != "pendiente" or not p.get("auto_monto"):
            continue
        mt = p.get("matches") or []
        if not mt:
            continue
        nuevo = float(mt[0]["monto"])
        if p.get("monto") is None or abs(float(p["monto"]) - nuevo) > 0.004:
            update_pago(p["id"], {"monto": nuevo})
            p["monto"] = nuevo


def find_pago_gasto_matches(pago: dict) -> list[dict]:
    """
    Busca gastos que posiblemente correspondan a un pago manual pendiente.
    Criterio: moneda igual, monto ≈ pago.monto (±tolerancia configurable),
    fecha dentro de ±N días de fecha_vencimiento, y si el pago tiene categoria
    definida se filtra por ella. Usa la misma config venc_pago_match_* que el
    matcher de tarjetas (Config → Vencimientos).
    """
    from user_config import read_user_config
    cfg = read_user_config()
    try:
        dias = int(cfg.get("venc_pago_match_dias", 8) or 8)
    except (TypeError, ValueError):
        dias = 8
    try:
        tol_ars = float(cfg.get("venc_pago_match_tol_ars", 5000.0) or 5000.0)
    except (TypeError, ValueError):
        tol_ars = 5000.0
    try:
        tol_usd = float(cfg.get("venc_pago_match_tol_usd", 1.0) or 1.0)
    except (TypeError, ValueError):
        tol_usd = 1.0

    monto  = pago.get("monto")
    fecha  = pago.get("fecha_vencimiento")
    moneda = (pago.get("moneda") or "ARS").upper()
    cat    = (pago.get("categoria") or "").strip()

    if monto is None or not fecha:
        return []

    tol       = tol_ars if moneda == "ARS" else tol_usd
    monto_abs = abs(float(monto))
    if pago.get("auto_monto"):
        # Con "monto = último pagado" el importe cambia mes a mes (ajustes,
        # inflación), así que la tolerancia es además un % del monto (config).
        try:
            pct = float(cfg.get("pago_auto_monto_pct", 30.0) or 30.0)
        except (TypeError, ValueError):
            pct = 30.0
        tol = max(tol, monto_abs * pct / 100.0)

    params: dict = {
        "moneda":    moneda,
        "monto_abs": monto_abs,
        "tol":       tol,
        "fecha":     str(fecha)[:10],
        "dias_neg":  f"-{dias} days",
        "dias_pos":  f"+{dias} days",
    }
    cat_clause = ""
    if cat:
        params["cat"] = cat
        cat_clause = "AND LOWER(TRIM(categoria)) = LOWER(TRIM(:cat))"

    with _conn() as conn:
        rows = conn.execute(f"""
            SELECT id, fecha, descripcion, monto, moneda, fuente, categoria
            FROM gastos
            WHERE moneda = :moneda
              AND CAST(monto AS REAL) > 0
              AND CAST(monto AS REAL) BETWEEN :monto_abs - :tol AND :monto_abs + :tol
              AND fecha >= date(:fecha, :dias_neg)
              AND fecha <= date(:fecha, :dias_pos)
              {cat_clause}
            ORDER BY ABS(CAST(monto AS REAL) - :monto_abs), fecha
            LIMIT 5
        """, params).fetchall()

    return [dict(r) for r in rows]


def list_vencimientos() -> list[dict]:
    """
    Return the most-recent import per fuente that has a fecha_venc.

    For each import the query returns:
      total_ars / total_usd  – statement SALDO ACTUAL / TOTAL A PAGAR extracted
                               from the PDF at parse time (may be NULL for older
                               imports or parsers that don't detect it).
      sum_ars   / sum_usd    – gross egresos computed from the gastos table
                               (sum of positive-monto rows for that import_id).
                               Always available; includes the synthetic
                               "Créditos del resumen" adjustment only if it was
                               positive (i.e. an extra charge), never the credit.

    The frontend uses sum_ars as the primary displayed amount so the widget
    always shows something.  When total_ars is present and differs from sum_ars
    the UI flags the discrepancy so the user can investigate.
    """
    # Parámetros de la confirmación heurística de pago (configurables en la UI).
    from user_config import read_user_config
    cfg          = read_user_config()
    match_activo = 1 if cfg.get("venc_pago_match_activo", True) else 0
    try:
        dias = int(cfg.get("venc_pago_match_dias", 8) or 8)
    except (TypeError, ValueError):
        dias = 8
    try:
        tol_ars = float(cfg.get("venc_pago_match_tol_ars", 5000.0) or 5000.0)
    except (TypeError, ValueError):
        tol_ars = 5000.0
    try:
        tol_usd = float(cfg.get("venc_pago_match_tol_usd", 1.0) or 1.0)
    except (TypeError, ValueError):
        tol_usd = 1.0
    # Categorías que cuentan como pago (un pago a veces queda como transferencia).
    cats = [str(c).strip() for c in cfg.get(
        "venc_pago_match_categorias", ["Pago de Tarjeta"],
    ) if str(c).strip()]
    if not cats:
        cats = ["Pago de Tarjeta"]

    params = {
        "match_activo": match_activo,
        "dias_neg":     f"-{dias} days",
        "dias_pos":     f"+{dias} days",
        "tol_ars":      tol_ars,
        "tol_usd":      tol_usd,
    }
    # Placeholders nombrados para el IN de categorías. Los nombres los generamos
    # nosotros (no vienen del usuario), así que no hay riesgo de inyección.
    cat_ph = ",".join(f":cat{i}" for i in range(len(cats)))
    for i, c in enumerate(cats):
        params[f"cat{i}"] = c

    with _conn() as conn:
        rows = conn.execute(f"""
            WITH i AS MATERIALIZED (
                SELECT imp.*,
                       -- Cierre del resumen (su último movimiento): ningún pago
                       -- anterior puede ser el de este resumen.
                       (SELECT MAX(gc.fecha) FROM gastos gc WHERE gc.import_id = imp.id) AS cierre,
                       -- Saldos del resumen usados para reconocer su pago.
                       (SELECT COALESCE(SUM(CASE WHEN ga.moneda='ARS'
                                                      AND UPPER(ga.descripcion) NOT LIKE '%5617%'
                                                 THEN CAST(ga.monto AS REAL) ELSE 0 END), 0)
                          FROM gastos ga WHERE ga.import_id = imp.id) AS saldo_ars,
                       (SELECT COALESCE(SUM(CASE WHEN gu.moneda='USD'
                                                 THEN CAST(gu.monto AS REAL) ELSE 0 END), 0)
                          FROM gastos gu WHERE gu.import_id = imp.id) AS saldo_usd
                  FROM importaciones imp
                 WHERE imp.fecha_venc IS NOT NULL
                 ORDER BY imp.fecha_venc DESC, imp.id
                 LIMIT 20
            )
            SELECT i.id, i.fuente, i.archivo, i.mes_resumen, i.fecha_venc,
                   i.total_ars, i.total_usd, i.proximo_cierre, i.proximo_venc,
                   COALESCE(ROUND(SUM(CASE WHEN g.moneda='ARS' AND CAST(g.monto AS REAL) > 0
                                          THEN CAST(g.monto AS REAL) ELSE 0 END), 2), 0) AS sum_ars,
                   COALESCE(ROUND(SUM(CASE WHEN g.moneda='USD' AND CAST(g.monto AS REAL) > 0
                                          THEN CAST(g.monto AS REAL) ELSE 0 END), 2), 0) AS sum_usd,
                   COALESCE(ROUND(SUM(CASE WHEN g.moneda='ARS'
                                               AND NOT (UPPER(g.descripcion) LIKE '%5617%'
                                                        AND CAST(g.monto AS REAL) < 0)
                                          THEN CAST(g.monto AS REAL) ELSE 0 END), 2), 0) AS net_ars,
                   COALESCE(ROUND(SUM(CASE WHEN g.moneda='USD'
                                          THEN CAST(g.monto AS REAL) ELSE 0 END), 2), 0) AS net_usd,
                   COALESCE(ROUND(SUM(CASE WHEN g.moneda='ARS' AND UPPER(g.descripcion) LIKE '%5617%'
                                               AND CAST(g.monto AS REAL) > 0
                                          THEN CAST(g.monto AS REAL) ELSE 0 END), 2), 0) AS rg5617_ars,
                   -- pago_confirmado = 1: tilde VERDE. Dos casos:
                   -- (a) vínculo explícito banco→TC (transfer_pairs): el egreso del banco
                   --     y el crédito de la TC están emparejados en la misma fuente, Y el
                   --     monto emparejado coincide (±tol_ars) con el saldo/total de ESTE
                   --     resumen (sin esto, un pago viejo de la misma fuente "confirmaba"
                   --     cualquier resumen posterior dentro de la ventana de 100 días).
                   -- (b) pago importado desde los propios movimientos de la TC (scraper o
                   --     parser PDF de esa fuente): la TC misma registró el pago recibido
                   --     y el gasto tiene fuente = i.fuente + categoría "Pago de Tarjeta"
                   --     + monto y fecha compatibles con el vencimiento.
                   -- Distinción con pago_probable (amarillo): probable acepta cualquier
                   -- fuente (ej. pago desde BBVA cuenta); confirmado exige que el registro
                   -- venga de la TC misma o de un par transfer_pairs explícito.
                   CASE WHEN (
                       EXISTS (
                           SELECT 1 FROM transfer_pairs tp
                           JOIN gastos gp ON gp.id = tp.id_in
                           WHERE gp.fuente = i.fuente
                             AND gp.fecha >= COALESCE(i.cierre, date(i.fecha_venc, '-90 days'))
                             AND gp.fecha <= date(i.fecha_venc, '+10 days')
                             -- El monto emparejado debe corresponder a ESTE resumen:
                             -- sin este chequeo, un transfer_pair de un vencimiento
                             -- anterior (mismo fuente, dentro de la ventana de 100
                             -- días) confirmaba como pagado un resumen posterior
                             -- distinto todavía impago.
                             AND (
                                 ABS(ABS(CAST(gp.monto AS REAL)) - i.saldo_ars
                                     ) <= :tol_ars
                                 OR (i.total_ars IS NOT NULL
                                     AND ABS(ABS(CAST(gp.monto AS REAL)) - i.total_ars) <= :tol_ars)
                             )
                       )
                       OR (:match_activo = 1 AND EXISTS (
                           SELECT 1 FROM gastos pa
                           WHERE pa.categoria IN ({cat_ph})
                             AND pa.fuente = i.fuente
                             AND pa.moneda = 'ARS'
                             AND CAST(pa.monto AS REAL) != 0
                             AND pa.fecha >= MAX(date(i.fecha_venc, :dias_neg), COALESCE(i.cierre, ''))
                             AND pa.fecha <= date(i.fecha_venc, :dias_pos)
                             AND (
                                 ABS(ABS(CAST(pa.monto AS REAL)) - i.saldo_ars
                                     ) <= :tol_ars
                                 OR (i.total_ars IS NOT NULL
                                     AND ABS(ABS(CAST(pa.monto AS REAL)) - i.total_ars) <= :tol_ars)
                             )
                       ))
                   ) THEN 1 ELSE 0 END AS pago_confirmado,
                   -- pago_probable = 1: heurística sin emparejado. Es el badge amarillo
                   -- ("pago hecho pero no 100% validado"). Se enciende cuando:
                   --   · hay un gasto 'Pago de Tarjeta' (ARS, egreso) dentro de ±N días
                   --     del vencimiento cuyo monto coincide (±tol_ars) con el saldo
                   --     en pesos SIN RG 5617 (net_ars − rg5617) O con el TOTAL A
                   --     PAGAR del PDF (i.total_ars), y
                   --   · si el resumen tiene saldo en USD, además hay un gasto
                   --     'Pago de Tarjeta' (USD, egreso) en la misma ventana cuyo monto
                   --     coincide (±tol_usd) con el saldo en dólares (net_usd).
                   -- El pago puede venir de la cuenta bancaria (monto > 0, egreso del banco)
                   -- o del scraper de la misma tarjeta (monto < 0, crédito en la CC).
                   -- Por eso se acepta cualquier signo y se compara ABS(monto).
                   CASE WHEN :match_activo = 1
                         AND EXISTS (
                       SELECT 1 FROM gastos pa
                       WHERE pa.categoria IN ({cat_ph})
                         AND pa.moneda = 'ARS'
                         AND CAST(pa.monto AS REAL) != 0
                         AND pa.fecha >= MAX(date(i.fecha_venc, :dias_neg), COALESCE(i.cierre, ''))
                         AND pa.fecha <= date(i.fecha_venc, :dias_pos)
                         AND (
                             -- (a) coincide con el saldo computado sin RG 5617, o
                             ABS(ABS(CAST(pa.monto AS REAL)) - i.saldo_ars
                                 ) <= :tol_ars
                             -- (b) coincide con el TOTAL A PAGAR del PDF (i.total_ars).
                             -- Necesario cuando el saldo computado difiere del total
                             -- real (resúmenes con discrepancia parser/PDF).
                             OR (i.total_ars IS NOT NULL
                                 AND ABS(ABS(CAST(pa.monto AS REAL)) - i.total_ars) <= :tol_ars)
                         )
                   ) AND (
                       -- Lado USD: sólo exigido cuando el resumen tiene saldo en dólares
                       -- (ya sea en el computado o en el total del PDF).
                       (i.saldo_usd <= 0.5
                        AND (i.total_usd IS NULL OR i.total_usd <= 0.5))
                       OR EXISTS (
                           SELECT 1 FROM gastos pu
                           WHERE pu.categoria IN ({cat_ph})
                             AND pu.moneda = 'USD'
                             AND CAST(pu.monto AS REAL) != 0
                             AND pu.fecha >= MAX(date(i.fecha_venc, :dias_neg), COALESCE(i.cierre, ''))
                             AND pu.fecha <= date(i.fecha_venc, :dias_pos)
                             AND (
                                 ABS(ABS(CAST(pu.monto AS REAL)) - i.saldo_usd
                                     ) <= :tol_usd
                                 OR (i.total_usd IS NOT NULL
                                     AND ABS(ABS(CAST(pu.monto AS REAL)) - i.total_usd) <= :tol_usd)
                             )
                       )
                   ) THEN 1 ELSE 0 END AS pago_probable
            FROM i
            LEFT JOIN gastos g ON g.import_id = i.id
            GROUP BY i.id
            ORDER BY i.fecha_venc DESC, i.id
        """, params).fetchall()

    out = [dict(r) for r in rows]
    try:
        tmp = _vencimiento_tarjeta_mp()
    except Exception as exc:
        logger.warning("[vencimientos] Tarjeta MP: %s", exc)
        tmp = None
    if tmp:
        out.append(tmp)
    try:
        out.extend(_vencimientos_estimados(out, cfg, cats))
    except Exception as exc:
        logger.warning("[vencimientos] estimados: %s", exc)
    out.sort(key=lambda v: str(v.get("fecha_venc") or ""), reverse=True)
    return out


def _vencimientos_estimados(filas: list[dict], cfg: dict, cats: list[str]) -> list[dict]:
    """
    Resumen ya cerrado y todavía sin PDF: cuando el último importado de una tarjeta
    está pagado y ya pasó el cierre del siguiente, se arma una fila "estimada" con
    la fecha del próximo vencimiento y lo consumido entre los dos cierres (los
    movimientos que no son del último resumen). Desaparece al importar el PDF, al
    detectarse un pago posterior al cierre o 10 días después del vencimiento.
    Si el resumen no informó el próximo cierre, se supone la misma distancia entre
    cierre y vencimiento que tuvo ese resumen.
    """
    from datetime import date, datetime, timedelta, timezone

    hoy = datetime.now(timezone(timedelta(hours=-3))).date()
    patrones = [str(p).upper() for p in cfg.get(
        "tarjeta_consumo_pago_patrones",
        ["PAGO", "ACREDITAC", "AJUSTE", "PERCEPCION", "RG 5617"]) if p]
    ultimos: dict[str, dict] = {}
    for v in sorted(filas, key=lambda v: str(v.get("fecha_venc") or ""), reverse=True):
        ultimos.setdefault(v["fuente"], v)

    out = []
    with _conn() as conn:
        for fuente, v in ultimos.items():
            if v.get("id") is None or not (v.get("pago_confirmado") or v.get("pago_probable")):
                continue  # sin PDF (MP) o todavía impago: se sigue mostrando ese
            try:
                venc = date.fromisoformat(str(v.get("fecha_venc"))[:10])
                prox = date.fromisoformat(str(v.get("proximo_venc"))[:10])
                desde = date.fromisoformat(conn.execute(
                    "SELECT MAX(fecha) FROM gastos WHERE import_id=?", (v["id"],)).fetchone()[0][:10])
            except (TypeError, ValueError):
                continue
            try:
                cierre = date.fromisoformat(str(v.get("proximo_cierre"))[:10])
            except ValueError:
                cierre = prox - (venc - desde)
            if not (venc < prox and desde < cierre <= hoy <= prox + timedelta(days=10)):
                continue
            rows = conn.execute(
                "SELECT id, monto, moneda, descripcion FROM gastos WHERE fuente=? "
                "AND (import_id IS NULL OR import_id != ?) AND fecha > ? AND fecha <= ?",
                (fuente, v["id"], desde.isoformat(), cierre.isoformat())).fetchall()
            total = {"ARS": 0.0, "USD": 0.0}
            ids = []
            for r in rows:
                monto, desc = float(r["monto"]), (r["descripcion"] or "").upper()
                if r["moneda"] not in total or (monto < 0 and any(p in desc for p in patrones)):
                    continue
                total[r["moneda"]] += monto
                ids.append(r["id"])
            ars, usd = round(max(total["ARS"], 0), 2), round(max(total["USD"], 0), 2)
            if not ars and not usd:
                continue
            marcas = ",".join("?" * len(cats))
            if conn.execute(
                    f"SELECT 1 FROM gastos WHERE fuente=? AND categoria IN ({marcas}) AND fecha > ?",
                    (fuente, *cats, cierre.isoformat())).fetchone():
                continue
            out.append({
                "id": None, "fuente": fuente, "archivo": None,
                "mes_resumen": cierre.strftime("%Y-%m"), "fecha_venc": prox.isoformat(),
                "total_ars": None, "total_usd": None,
                "proximo_cierre": None, "proximo_venc": None,
                "sum_ars": ars, "sum_usd": usd, "net_ars": ars, "net_usd": usd, "rg5617_ars": 0,
                "ids": ids, "pago_confirmado": 0, "pago_probable": 0, "estimado": 1,
            })
    return out


def _vencimiento_tarjeta_mp(fuente: str = "tarjeta_mp") -> Optional[dict]:
    """
    Último resumen cerrado de la Tarjeta Mercado Pago, con la misma forma que una
    fila de list_vencimientos (la tarjeta no tiene PDF). Se arma al vuelo con los
    días de cierre y vencimiento de la config del scraper de MP: monto = cuotas
    entre los dos últimos cierres; pagado si hay pagos detectados en la tarjeta
    (sync_pagos_tarjeta_mp) después del cierre que lo cubren. Sin día de
    vencimiento configurado, o sin cuotas en el resumen, no devuelve nada.
    """
    import calendar
    from datetime import date, datetime, timedelta, timezone
    from scraper_instances_db import get_instance_by_banco_default
    from scrapers.mercadopago import _inicio_periodo_tarjeta, _sumar_meses

    inst = get_instance_by_banco_default("mercadopago")
    cfg  = (inst or {}).get("config") or {}
    try:
        venc = int(str(cfg.get("tarjeta_mp_vencimiento") or "").strip())
        if not 1 <= venc <= 31:
            raise ValueError
    except ValueError:
        return None
    cierre_cfg = cfg.get("tarjeta_mp_cierre")

    def _dia(y, m, d):
        return date(y, m, min(d, calendar.monthrange(y, m)[1]))

    def _venc_despues(c: date) -> date:
        v = _dia(c.year, c.month, venc)
        if v <= c:
            n = _sumar_meses(c.replace(day=1), 1)
            v = _dia(n.year, n.month, venc)
        return v

    hoy    = datetime.now(timezone(timedelta(hours=-3))).date()
    cierre = _inicio_periodo_tarjeta(hoy, cierre_cfg)          # último cierre
    previo = _inicio_periodo_tarjeta(cierre, cierre_cfg)       # el anterior
    # Próximo cierre: el primer día posterior que es cierre de su período.
    prox_c = cierre + timedelta(days=1)
    while _inicio_periodo_tarjeta(prox_c + timedelta(days=1), cierre_cfg) != prox_c:
        prox_c += timedelta(days=1)
    with _conn() as conn:
        if not conn.execute("SELECT 1 FROM cuentas WHERE fuente=?", (fuente,)).fetchone():
            return None
        total = conn.execute(
            "SELECT COALESCE(ROUND(SUM(CAST(monto AS REAL)), 2), 0) FROM gastos "
            "WHERE fuente=? AND moneda='ARS' AND CAST(monto AS REAL) > 0 "
            "AND fecha > ? AND fecha <= ?", (fuente, previo.isoformat(), cierre.isoformat()),
        ).fetchone()[0]
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM gastos WHERE fuente=? AND moneda='ARS' AND CAST(monto AS REAL) > 0 "
            "AND fecha > ? AND fecha <= ?", (fuente, previo.isoformat(), cierre.isoformat()))]
        pagado = conn.execute(
            "SELECT COALESCE(-SUM(CAST(monto AS REAL)), 0) FROM gastos "
            "WHERE fuente=? AND moneda='ARS' AND CAST(monto AS REAL) < 0 AND fecha > ?",
            (fuente, cierre.isoformat()),
        ).fetchone()[0]
    if not total:
        return None
    return {
        "id": None, "fuente": fuente, "archivo": None,
        "mes_resumen": cierre.strftime("%Y-%m"),
        "fecha_venc": _venc_despues(cierre).isoformat(),
        "total_ars": None, "total_usd": None,
        "proximo_cierre": prox_c.isoformat(),
        "proximo_venc": _venc_despues(prox_c).isoformat(),
        "sum_ars": total, "sum_usd": 0, "net_ars": total, "net_usd": 0, "rg5617_ars": 0,
        "ids": ids,
        "pago_confirmado": 1 if pagado >= total - 0.5 else 0,
        "pago_probable": 0,
    }


def list_vencimientos_proximos(dias: int = 30) -> list[dict]:
    """
    Próximos vencimientos pendientes para la home: tarjetas (último resumen por
    fuente) y pagos manuales pendientes con fecha <= hoy + dias. Incluye los
    ya vencidos sin pagar (fecha < hoy) para que no se pierdan de vista.
    Ordenados por fecha. Cada item trae `dias` (negativo = vencido).
    """
    from datetime import datetime, timezone, timedelta, date
    art   = timezone(timedelta(hours=-3))
    hoy   = datetime.now(timezone.utc).astimezone(art).date()
    tope  = hoy + timedelta(days=max(int(dias), 0))
    items: list[dict] = []

    def _dias(fecha: str):
        try:
            return (date.fromisoformat(fecha) - hoy).days
        except ValueError:
            return None

    seen = set()
    for v in list_vencimientos():
        if v["fuente"] in seen:
            continue
        seen.add(v["fuente"])
        if v.get("pago_confirmado") or v.get("pago_probable"):
            continue
        fecha = str(v.get("fecha_venc") or "")[:10]
        d = _dias(fecha)
        if d is None or fecha > tope.isoformat():
            continue
        # Un resumen viejo sin pago detectado no es un "vencido" accionable:
        # solo mostramos vencidos de hasta 10 días.
        if d < -10:
            continue
        items.append({
            "tipo": "tarjeta", "fuente": v["fuente"], "fecha": fecha, "dias": d,
            "monto_ars": v["net_ars"] if v.get("net_ars") is not None else v.get("sum_ars", 0),
            "monto_usd": v["net_usd"] if v.get("net_usd") is not None else v.get("sum_usd", 0),
            "estimado": v.get("estimado", 0),
        })

    for p in list_pagos("pendiente"):
        # "pagado, a confirmar" sigue en la lista (en amarillo) hasta que se concilie
        fecha = str(p.get("fecha_vencimiento") or "")[:10]
        d = _dias(fecha)
        if d is None or fecha > tope.isoformat():
            continue
        moneda = (p.get("moneda") or "ARS").upper()
        monto  = float(p["monto"]) if p.get("monto") is not None else 0.0
        items.append({
            "tipo": "pago", "id": p["id"], "descripcion": p.get("descripcion", ""),
            "categoria": p.get("categoria") or "",
            "fecha": fecha, "dias": d,
            "informado": p.get("pagado_informado") or None,
            "monto_ars": monto if moneda == "ARS" else 0.0,
            "monto_usd": monto if moneda == "USD" else 0.0,
        })

    items.sort(key=lambda x: x["fecha"])
    return items


def contar_pagos_pendientes() -> int:
    """Número del ícono de la app: lo que "Para pagar" muestra sin pagar dentro de
    `badge_dias` (Config → Avisos). Lo marcado "Pagado, a confirmar" no cuenta."""
    from user_config import read_user_config
    try:
        dias = int(read_user_config().get("badge_dias", 30))
    except (TypeError, ValueError):
        dias = 30
    if dias <= 0:
        return 0
    return sum(1 for it in list_vencimientos_proximos(dias) if not it.get("informado"))


# ── Dividir un movimiento en partes ────────────────────────────────────────
# El movimiento (tabla `gastos`) queda intacto: saldos, duplicados, conciliación
# y transferencias lo siguen viendo entero. Las partes solo reparten su monto
# entre categorías; lo no repartido (remanente) conserva la categoría del
# movimiento y se calcula, así que las sumas siempre cierran. Todo lo que agrupa
# o filtra por categoría lee la vista `gastos_lineas`.

def _init_partes(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS gasto_partes (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            gasto_id  INTEGER NOT NULL,
            monto     REAL NOT NULL CHECK (monto > 0),   -- sin signo: hereda el del movimiento
            categoria TEXT,
            nota      TEXT
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_gasto_partes_gasto ON gasto_partes(gasto_id)")
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS trg_gastos_borrar_partes AFTER DELETE ON gastos
        BEGIN DELETE FROM gasto_partes WHERE gasto_id = OLD.id; END
    """)
    cols = ("g.id, g.fecha, g.descripcion, {monto} AS monto, g.moneda, g.fuente, {cat} AS categoria, "
            "g.categoria_fuente, g.archivo_origen, g.usuario, g.import_id, g.descripcion_editada, g.tc_ars, "
            "g.tipo_mov, g.no_cuenta")
    total = "(SELECT SUM(t.monto) FROM gasto_partes t WHERE t.gasto_id = g.id)"
    signo = "(CASE WHEN CAST(g.monto AS REAL) < 0 THEN -1 ELSE 1 END)"
    # Si las partes superaran el monto, se ignoran antes que inventar un remanente negativo.
    valido = f"{total} <= ABS(CAST(g.monto AS REAL)) + 0.005"
    conn.execute("DROP VIEW IF EXISTS gastos_lineas")
    conn.execute(f"""
        CREATE VIEW gastos_lineas AS
        SELECT {cols.format(monto="g.monto", cat="g.categoria")}
          FROM gastos g
         WHERE NOT EXISTS (SELECT 1 FROM gasto_partes x WHERE x.gasto_id = g.id) OR NOT ({valido})
        UNION ALL
        SELECT {cols.format(monto=f"{signo} * p.monto", cat="p.categoria")}
          FROM gasto_partes p JOIN gastos g ON g.id = p.gasto_id
         WHERE {valido}
        UNION ALL
        SELECT {cols.format(monto=f"ROUND(CAST(g.monto AS REAL) - {signo} * {total}, 2)", cat="g.categoria")}
          FROM gastos g
         WHERE g.id IN (SELECT gasto_id FROM gasto_partes)
           AND ABS(CAST(g.monto AS REAL)) - {total} > 0.005
    """)


def set_gasto_partes(gasto_id: int, partes: list[dict]) -> None:
    """Reemplaza las partes de un movimiento (lista vacía = sin dividir).
    Lanza ValueError con un mensaje para el usuario si no son válidas."""
    with _conn() as conn:
        g = conn.execute("SELECT monto FROM gastos WHERE id=?", (gasto_id,)).fetchone()
        if not g:
            raise ValueError("El movimiento no existe.")
        limpias = []
        for p in partes:
            try:
                monto = round(abs(float(p.get("monto"))), 2)
            except (TypeError, ValueError):
                raise ValueError("Cada parte necesita un monto.")
            categoria = str(p.get("categoria") or "").strip()
            if not monto > 0:   # también descarta NaN
                raise ValueError("Cada parte necesita un monto mayor a cero.")
            if not categoria:
                raise ValueError("Cada parte necesita una categoría.")
            limpias.append((gasto_id, monto, categoria, str(p.get("nota") or "").strip() or None))
        if sum(p[1] for p in limpias) > abs(float(g["monto"])) + 0.005:
            raise ValueError("Las partes suman más que el movimiento.")
        conn.execute("DELETE FROM gasto_partes WHERE gasto_id=?", (gasto_id,))
        conn.executemany(
            "INSERT INTO gasto_partes (gasto_id, monto, categoria, nota) VALUES (?,?,?,?)", limpias)


def mover_partes(conn, desde_id: int, hacia_id: int) -> None:
    """Al fusionar duplicados, las partes pasan al movimiento que queda (si no tiene propias)."""
    if not conn.execute("SELECT 1 FROM gasto_partes WHERE gasto_id=?", (hacia_id,)).fetchone():
        conn.execute("UPDATE gasto_partes SET gasto_id=? WHERE gasto_id=?", (hacia_id, desde_id))


def _agregar_partes(conn, gastos: list[dict]) -> None:
    """Completa `partes` (con `resto`) en los movimientos divididos."""
    por_gasto: dict[int, list] = {}
    for p in conn.execute("SELECT * FROM gasto_partes ORDER BY id"):
        por_gasto.setdefault(p["gasto_id"], []).append(
            {"monto": p["monto"], "categoria": p["categoria"], "nota": p["nota"]})
    for g in gastos:
        partes = por_gasto.get(g["id"])
        if partes:
            g["partes"] = partes
            g["resto"] = round(abs(float(g["monto"])) - sum(p["monto"] for p in partes), 2)


def list_gastos(
    fuente: Optional[str] = None,
    categorias: Optional[list] = None,
    usuario: Optional[str] = None,
    mes: Optional[str] = None,
    sin_categoria: bool = False,
    moneda: Optional[str] = None,
    import_id: Optional[int] = None,
    excluir_especiales: bool = False,
    limit: Optional[int] = None,
    offset: int = 0,
) -> list[dict]:
    query = """SELECT g.*,
                      CASE WHEN g.archivo_origen='manual' THEN 'manual'
                           ELSE COALESCE(c.tipo, 'auto')
                      END AS tipo
               FROM gastos g LEFT JOIN cuentas c ON g.fuente = c.fuente
               WHERE 1=1"""
    params: list = []
    if fuente:
        query += " AND g.fuente = ?"; params.append(fuente)
    if moneda:
        query += " AND g.moneda = ?"; params.append(moneda)
    if import_id is not None:
        query += " AND g.import_id = ?"; params.append(import_id)
    # Condiciones de categoría: se evalúan sobre las líneas (un movimiento dividido
    # aparece si alguna de sus partes cumple).
    conds_cat: list[str] = []
    params_cat: list = []
    if excluir_especiales:
        conds_cat.append(_CUENTA_SQL)
    if sin_categoria:
        conds_cat.append("(categoria IS NULL OR categoria = '')")
    elif categorias:
        placeholders = ",".join("?" * len(categorias))
        conds_cat.append(f"categoria IN ({placeholders})"); params_cat.extend(categorias)
    filtro_cat = " AND ".join(conds_cat)
    if filtro_cat:
        query += f" AND g.id IN (SELECT id FROM gastos_lineas WHERE {filtro_cat})"
        params.extend(params_cat)
    if usuario:
        query += " AND g.usuario = ?"; params.append(usuario)
    if mes:
        query += f" AND {_mes_sql('g.fecha')} = ?"; params.append(mes)
    query += " ORDER BY g.fecha DESC"
    if limit is not None:
        query += " LIMIT ? OFFSET ?"; params.extend([int(limit), int(offset)])
    with _conn() as conn:
        rows = conn.execute(query, params).fetchall()
        gastos = [dict(r) for r in rows]
        _agregar_partes(conn, gastos)
        _agregar_par_transferencia(conn, gastos)
        divididos = [g for g in gastos if g.get("partes")]
        if filtro_cat and divididos:
            # Para los totales: cuánto del movimiento entra en el filtro.
            ids = ",".join(str(int(g["id"])) for g in divididos)
            sumas = dict(conn.execute(
                f"SELECT id, ROUND(SUM(CAST(monto AS REAL)), 2) FROM gastos_lineas "
                f"WHERE id IN ({ids}) AND {filtro_cat} GROUP BY id", params_cat).fetchall())
            for g in divididos:
                g["monto_filtrado"] = sumas.get(g["id"], 0)
    return gastos


def _agregar_par_transferencia(conn, gastos: list[dict]) -> None:
    """A cada movimiento de tipo transferencia/pago de tarjeta que tiene su otra punta
    vinculada (tabla transfer_pairs) le agrega `par` = {id, fuente, monto, moneda, fecha},
    para mostrar la transferencia en una sola fila «origen → destino»."""
    # `vinculado`: tiene otra punta, aunque ya no sea de tipo transferencia.
    unidos = {i for r in conn.execute("SELECT id_out, id_in FROM transfer_pairs") for i in r}
    for g in gastos:
        if g["id"] in unidos:
            g["vinculado"] = True
    ids = [int(g["id"]) for g in gastos if g.get("tipo_mov")]
    if not ids:
        return
    ph = ",".join(str(i) for i in ids)
    rows = conn.execute(
        f"""SELECT t.id_out AS me, g.id, g.fuente, g.monto, g.moneda, g.fecha
              FROM transfer_pairs t JOIN gastos g ON g.id = t.id_in WHERE t.id_out IN ({ph})
            UNION ALL
            SELECT t.id_in AS me, g.id, g.fuente, g.monto, g.moneda, g.fecha
              FROM transfer_pairs t JOIN gastos g ON g.id = t.id_out WHERE t.id_in IN ({ph})""").fetchall()
    par = {r["me"]: {"id": r["id"], "fuente": r["fuente"], "monto": r["monto"],
                     "moneda": r["moneda"], "fecha": r["fecha"]} for r in rows}
    for g in gastos:
        if g["id"] in par:
            g["par"] = par[g["id"]]


# ── Efectivo y extracciones ───────────────────────────────────────────────────
# Una extracción es una transferencia del banco a una cuenta de efectivo: son dos
# movimientos (la salida del banco y una entrada manual en Efectivo) unidos por
# transfer_pairs. La cuenta de efectivo predeterminada por moneda y las palabras que
# la detectan se configuran en Config → Importación (user_config).

def _sin_acentos(t: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", t or "") if unicodedata.category(c) != "Mn").lower()


def efectivo_default(moneda: str) -> Optional[str]:
    """Fuente de la cuenta de efectivo de esa moneda: la configurada o, si no hay,
    la única cuenta manual con «efectivo» en el nombre."""
    from user_config import read_user_config
    cfg = read_user_config()
    elegida = (cfg.get("efectivo_default_usd" if moneda == "USD" else "efectivo_default_ars") or "").strip()
    with _conn() as conn:
        cuentas = [dict(r) for r in conn.execute("SELECT fuente, nombre, tipo, moneda FROM cuentas").fetchall()]
    if elegida and any(c["fuente"] == elegida for c in cuentas):
        return elegida
    cands = [c["fuente"] for c in cuentas
             if c.get("tipo") == "manual" and (c.get("moneda") or "ARS") == moneda
             and "efectivo" in _sin_acentos(c.get("nombre") or c["fuente"])]
    return cands[0] if len(cands) == 1 else None


def buscar_extracciones(desde: Optional[str] = None) -> list[dict]:
    """Salidas de cuentas bancarias que parecen una extracción de efectivo y todavía
    no tienen la otra punta. Solo propone: no cambia nada."""
    from user_config import read_user_config, config_default
    _pal = read_user_config().get("extraccion_palabras") or config_default("extraccion_palabras")
    palabras = [_sin_acentos(p).strip() for p in _pal if str(p).strip()]
    if not palabras:
        return []
    dest = {m: efectivo_default(m) for m in ("ARS", "USD")}
    with _conn() as conn:
        nombres = {r["fuente"]: r["nombre"] for r in conn.execute("SELECT fuente, nombre FROM cuentas")}
        rows = conn.execute(
            """SELECT g.* FROM gastos g JOIN cuentas c ON c.fuente = g.fuente
                WHERE c.cuenta_tipo = 'bank' AND CAST(g.monto AS REAL) > 0
                  AND COALESCE(g.no_cuenta, 0) = 0 AND COALESCE(g.tipo_mov, '') != 'pago_tarjeta'
                  AND g.id NOT IN (SELECT id_out FROM transfer_pairs UNION SELECT id_in FROM transfer_pairs)
                  AND g.id NOT IN (SELECT gasto_id FROM extracciones_ignoradas)
                  AND (? IS NULL OR g.fecha >= ?)
                ORDER BY g.fecha DESC""", (desde, desde)).fetchall()
    out = []
    for r in rows:
        d = dest.get(r["moneda"])
        if not d or d == r["fuente"]:
            continue
        txt = _sin_acentos(r["descripcion_editada"] or r["descripcion"])
        if not any(p in txt for p in palabras):
            continue
        out.append({"id": r["id"], "fecha": r["fecha"], "descripcion": r["descripcion_editada"] or r["descripcion"],
                    "monto": r["monto"], "moneda": r["moneda"], "fuente": r["fuente"],
                    "cuenta": nombres.get(r["fuente"]) or r["fuente"], "categoria": r["categoria"],
                    "destino": d, "destino_nombre": nombres.get(d) or d})
    return out


def _crear_punta_destino(gasto: dict, destino: str) -> int:
    """Crea la entrada manual en `destino` y la vincula con `gasto` (salida o entrada)."""
    with _conn() as conn:
        c = conn.execute("SELECT nombre FROM cuentas WHERE fuente = ?", (gasto["fuente"],)).fetchone()
    origen = (c["nombre"] if c else None) or gasto["fuente"]
    monto = float(gasto["monto"])
    if monto > 0:   # salió de `gasto` → entra en destino
        nuevo = insert_movimiento_manual(destino, str(gasto["fecha"])[:10], f"Extracción {origen}" if _es_efectivo(destino) else f"Transferencia desde {origen}",
                                         -abs(monto), gasto["moneda"], None, gasto.get("usuario"))
        mark_transfers([(int(gasto["id"]), nuevo)])
    else:           # entró en `gasto` → salió de destino
        nuevo = insert_movimiento_manual(destino, str(gasto["fecha"])[:10], f"Transferencia hacia {origen}",
                                         abs(monto), gasto["moneda"], None, gasto.get("usuario"))
        mark_transfers([(nuevo, int(gasto["id"]))])
    return nuevo


def _es_efectivo(fuente: str) -> bool:
    return "efectivo" in _sin_acentos(fuente)


def ignorar_extracciones(ids: list) -> int:
    """Saca extracciones de la lista de detectadas: siguen siendo gastos, como hoy."""
    ids = [int(i) for i in ids]
    with _conn() as conn:
        conn.executemany("INSERT OR IGNORE INTO extracciones_ignoradas (gasto_id) VALUES (?)", [(i,) for i in ids])
    return len(ids)


def buscar_puntas(desde: Optional[str] = None) -> list[dict]:
    """Movimientos de banco que son transferencias hacia/desde una cuenta sin depósitos
    ni retiros propios (cuentas con «palabras» en Config → Cuentas, p. ej. IOL) y no tienen
    la otra punta. Solo propone."""
    with _conn() as conn:
        ctas = [dict(r) for r in conn.execute(
            "SELECT fuente, nombre, moneda, punta_palabras FROM cuentas "
            "WHERE TRIM(COALESCE(punta_palabras, '')) != '' AND COALESCE(archivada, 0) = 0")]
        if not ctas:
            return []
        nombres = {r["fuente"]: r["nombre"] for r in conn.execute("SELECT fuente, nombre FROM cuentas")}
        rows = conn.execute(
            """SELECT g.* FROM gastos g JOIN cuentas c ON c.fuente = g.fuente
                WHERE c.cuenta_tipo = 'bank' AND COALESCE(g.no_cuenta, 0) = 0
                  AND COALESCE(g.tipo_mov, '') != 'pago_tarjeta'
                  AND g.id NOT IN (SELECT id_out FROM transfer_pairs UNION SELECT id_in FROM transfer_pairs)
                  AND g.id NOT IN (SELECT gasto_id FROM extracciones_ignoradas)
                  AND (? IS NULL OR g.fecha >= ?)
                ORDER BY g.fecha DESC""", (desde, desde)).fetchall()
    for c in ctas:
        c["pal"] = [_sin_acentos(p).strip() for p in c["punta_palabras"].replace("\n", ",").split(",") if p.strip()]
    propias = {c["fuente"] for c in ctas}
    # Las reservas de Mercado Pago traen su identificador en el movimiento original: es más
    # fiable que el nombre del concepto (una misma reserva puede haberse llamado distinto).
    por_reserva: dict = {}
    try:
        import json as _json
        with _conn() as conn:
            for rr in conn.execute("SELECT gasto_id, raw_data FROM movimientos_raw "
                                   "WHERE gasto_id IS NOT NULL AND raw_data LIKE '%\"reserva_id\"%'"):
                try:
                    rid = (_json.loads(rr["raw_data"]) or {}).get("reserva_id")
                except Exception:
                    rid = None
                if rid:
                    por_reserva[rr["gasto_id"]] = "mp_reserva_" + str(rid).replace("-", "")[:8]
    except sqlite3.OperationalError:
        pass   # sin tabla movimientos_raw (sin scrapers)
    por_fuente = {c["fuente"]: c for c in ctas}
    out = []
    for r in rows:
        if r["fuente"] in propias:
            continue
        txt = _sin_acentos(r["descripcion_editada"] or r["descripcion"])
        exacta = por_fuente.get(por_reserva.get(r["id"], ""))
        for c in ([exacta] if exacta else ctas):
            if (c["moneda"] or "ARS") not in (r["moneda"], "MULTI") or (not exacta and not any(p in txt for p in c["pal"])):
                continue
            out.append({"id": r["id"], "fecha": r["fecha"], "descripcion": r["descripcion_editada"] or r["descripcion"],
                        "monto": r["monto"], "moneda": r["moneda"], "fuente": r["fuente"],
                        "cuenta": nombres.get(r["fuente"]) or r["fuente"], "categoria": r["categoria"],
                        "destino": c["fuente"], "destino_nombre": c["nombre"] or c["fuente"],
                        "sentido": "hacia" if float(r["monto"]) > 0 else "desde"})
            break
    return out


def convertir_puntas(ids: list) -> int:
    """Crea la otra punta (en la cuenta sin movimientos propios) y vincula el par."""
    validas = {e["id"]: e for e in buscar_puntas()}
    n = 0
    for i in ids:
        e = validas.get(int(i))
        g = get_gasto(int(i)) if e else None
        if not g:
            continue
        monto = float(g["monto"])
        etiqueta = (f"Transferencia desde {e['cuenta']}" if monto > 0 else f"Transferencia hacia {e['cuenta']}")
        nuevo = insert_movimiento_manual(e["destino"], str(g["fecha"])[:10], etiqueta,
                                         -abs(monto) if monto > 0 else abs(monto), g["moneda"], None, g.get("usuario"))
        mark_transfers([(int(g["id"]), nuevo)] if monto > 0 else [(nuevo, int(g["id"]))])
        n += 1
    return n


def convertir_extracciones(ids: list) -> int:
    """Convierte las extracciones elegidas en transferencia a la cuenta de efectivo."""
    validas = {e["id"]: e for e in buscar_extracciones()}
    n = 0
    for i in ids:
        e = validas.get(int(i))
        g = get_gasto(int(i)) if e else None
        if g:
            _crear_punta_destino(g, e["destino"]); n += 1
    return n


def aplicar_extracciones_auto() -> int:
    """Si está activado (Config → Importación), convierte solas las extracciones nuevas:
    solo las posteriores al día en que se activó, nunca el historial."""
    try:
        from user_config import read_user_config
        cfg = read_user_config()
        if not cfg.get("extraccion_auto") or not cfg.get("extraccion_auto_desde"):
            return 0
        n = convertir_extracciones([e["id"] for e in buscar_extracciones(cfg["extraccion_auto_desde"])])
        if n:
            logger.info("[extracciones] %d extracción(es) convertida(s) en transferencia a efectivo", n)
        m = convertir_puntas([e["id"] for e in buscar_puntas(cfg["extraccion_auto_desde"])])
        if m:
            logger.info("[extracciones] %d transferencia(s) con reservas/IOL vinculada(s)", m)
        return n + m
    except Exception as e:  # nunca debe romper una importación
        logger.warning("[extracciones] auto: %s", e)
        return 0


def _cuenta_acepta_punta(conn, fuente: str, moneda: str):
    """Cuenta donde se puede crear la otra punta de una transferencia: manual, o con
    «palabras» en Config → Cuentas (no informa sus depósitos y retiros, como IOL)."""
    cta = conn.execute("SELECT fuente, tipo, moneda, punta_palabras FROM cuentas WHERE fuente = ?", (fuente,)).fetchone()
    if not cta or (cta["moneda"] or "ARS") not in (moneda, "MULTI"):
        return None
    if cta["tipo"] != "manual" and not (cta["punta_palabras"] or "").strip():
        return None
    return cta


def set_destino_transferencia(gasto_id: int, destino: str) -> None:
    """Cambia la contraparte de una transferencia: a qué cuenta fue (si `gasto_id` es la
    salida) o de cuál vino (si es la entrada). Solo cuentas manuales o sin movimientos
    propios (IOL), de la misma moneda: la otra punta se crea a mano y en una cuenta con
    resumen o scraper se duplicaría al importar. `destino` vacío = quitar el vínculo."""
    g = get_gasto(gasto_id)
    if not g or g.get("tipo_mov") != "transferencia":
        raise ValueError("Solo se cambia la contraparte de una transferencia.")
    es_salida = float(g["monto"]) > 0
    with _conn() as conn:
        if es_salida:
            par = conn.execute("SELECT id_in AS otra FROM transfer_pairs WHERE id_out = ?", (gasto_id,)).fetchone()
        else:
            par = conn.execute("SELECT id_out AS otra FROM transfer_pairs WHERE id_in = ?", (gasto_id,)).fetchone()
        otra = conn.execute("SELECT * FROM gastos WHERE id = ?", (par["otra"],)).fetchone() if par else None
        if destino and (destino == g["fuente"] or not _cuenta_acepta_punta(conn, destino, g["moneda"])):
            raise ValueError("La cuenta tiene que ser manual (o sin movimientos propios, como IOL), de la misma moneda.")
    if otra is not None and otra["archivo_origen"] != "manual":
        raise ValueError("La otra punta viene de un resumen o scraper: no se puede mover.")
    if otra is not None and destino:
        if otra["fuente"] != destino:
            with _conn() as conn:
                conn.execute("UPDATE gastos SET fuente = ? WHERE id = ?", (destino, otra["id"]))
            recalc_cuenta_saldo(otra["fuente"]); recalc_cuenta_saldo(destino)
    elif otra is not None:
        delete_gasto_any(otra["id"])   # suelta el vínculo y recalcula el saldo
    elif destino:
        _crear_punta_destino(g, destino)


def listar_puntas_creadas() -> list[dict]:
    """Transferencias cuya otra punta se creó a mano (extracciones a efectivo, IOL, etc.)."""
    with _conn() as conn:
        nombres = {r["fuente"]: r["nombre"] for r in conn.execute("SELECT fuente, nombre FROM cuentas")}
        rows = conn.execute(
            """SELECT tp.id_out, tp.id_in, o.fuente fo, o.fecha, o.monto mo, o.moneda, o.archivo_origen ao,
                      o.descripcion dro, i.fuente fi, i.archivo_origen ai, i.descripcion dri
                 FROM transfer_pairs tp JOIN gastos o ON o.id = tp.id_out JOIN gastos i ON i.id = tp.id_in
                WHERE o.archivo_origen = 'manual' OR i.archivo_origen = 'manual'
                ORDER BY o.fecha DESC, tp.rowid DESC""").fetchall()
    out = []
    for r in rows:
        manual_sale = r["ao"] == "manual"        # la punta creada es la salida
        out.append({"id": r["id_out"] if manual_sale else r["id_in"],          # la punta creada (la que se deshace)
                    "real": r["id_in"] if manual_sale else r["id_out"],
                    "fecha": r["fecha"], "monto": abs(float(r["mo"])), "moneda": r["moneda"],
                    "origen": nombres.get(r["fo"]) or r["fo"], "destino": nombres.get(r["fi"]) or r["fi"],
                    "descripcion": r["dri"] if manual_sale else r["dro"]})
    return out


def deshacer_punta(gasto_id: int) -> bool:
    """Borra una punta creada a mano; la otra vuelve a quedar sin emparejar."""
    with _conn() as conn:
        g = conn.execute("SELECT archivo_origen FROM gastos WHERE id = ?", (gasto_id,)).fetchone()
        par = conn.execute("SELECT 1 FROM transfer_pairs WHERE id_out = ? OR id_in = ?", (gasto_id, gasto_id)).fetchone()
    if not g or g["archivo_origen"] != "manual" or not par:
        return False
    return delete_gasto_any(gasto_id)


def set_no_cuenta(ids: list, valor: bool) -> int:
    """Marca o desmarca «No cuenta en mi flujo» en los movimientos dados."""
    ids = [int(i) for i in ids]
    if not ids:
        return 0
    with _conn() as conn:
        cur = conn.execute(
            f"UPDATE gastos SET no_cuenta = ? WHERE id IN ({','.join('?' * len(ids))})",
            [1 if valor else 0, *ids])
        return cur.rowcount


def _sql_punta_creada(a: str) -> str:
    """Condición SQL: el movimiento `a` es la otra punta que creó la app."""
    return (f"({a}.archivo_origen = 'manual' AND ({a}.descripcion LIKE 'Extracción %' "
            f"OR {a}.descripcion LIKE 'Transferencia desde %' OR {a}.descripcion LIKE 'Transferencia hacia %'))")


def _borrar_puntas_creadas_de(conn, where: str, params: tuple) -> set:
    """Antes de borrar los movimientos que cumplen `where`: borra las puntas que la app
    creó para ellos (si no, quedaban como un ingreso o egreso que nunca existió).
    Devuelve las cuentas afectadas, para recalcular su saldo."""
    van = f"SELECT id FROM gastos WHERE {where}"
    rows = conn.execute(
        f"""SELECT o.id, o.fuente FROM transfer_pairs tp
              JOIN gastos x ON x.id IN (tp.id_out, tp.id_in)
              JOIN gastos o ON o.id IN (tp.id_out, tp.id_in) AND o.id <> x.id
             WHERE x.id IN ({van}) AND o.id NOT IN ({van})
               AND {_sql_punta_creada('o')} AND NOT {_sql_punta_creada('x')}""",
        (*params, *params)).fetchall()
    conn.executemany("DELETE FROM gastos WHERE id = ?", [(r["id"],) for r in rows])
    return {r["fuente"] for r in rows}


def delete_gasto_manual(gasto_id: int) -> bool:
    """
    Borra un gasto si pertenece a una cuenta manual O si fue ingresado
    manualmente vía el formulario rápido (archivo_origen='manual').
    """
    gasto = get_gasto(gasto_id)
    if not gasto:
        return False
    # Permitir borrado si la cuenta es manual O si el gasto fue cargado a mano
    if gasto.get("archivo_origen") == "manual":
        return delete_movimiento_manual(gasto_id, gasto["fuente"])
    with _conn() as conn:
        row = conn.execute("SELECT tipo FROM cuentas WHERE fuente=?", (gasto["fuente"],)).fetchone()
    if not row or row[0] != "manual":
        return False
    return delete_movimiento_manual(gasto_id, gasto["fuente"])


def delete_scraper_gastos_batch(ids: list[int]) -> int:
    """Delete gastos that were auto-imported by a scraper (archivo_origen='scraper')."""
    deleted = 0
    for gasto_id in ids:
        gasto = get_gasto(gasto_id)
        if gasto and gasto.get("archivo_origen") == "scraper":
            if delete_movimiento_manual(gasto_id, gasto["fuente"]):
                deleted += 1
    return deleted


def delete_gasto_any(gasto_id: int) -> bool:
    """
    Borra cualquier gasto individual, sin importar el origen (manual, scraper, PDF).
    Borrado genuino: elimina el gasto y su movimiento_raw vinculado (hard delete).

    Pensado para limpiar duplicados o registros mal importados desde la tab de Gastos.
    Comportamiento esperado:
      - Duplicado (ej. 2 filas raw del mismo movimiento por un crash): al borrar un
        gasto se elimina su raw y sobrevive la otra fila, que en el próximo run hace
        que el dedup saltee el movimiento → el duplicado no vuelve.
      - Movimiento real único: si el scraper lo vuelve a traer en la próxima corrida,
        se re-importa — y está bien, porque el gasto existe de verdad.

    No toca la tabla `importaciones`: el flujo de resúmenes PDF (la fuente de verdad)
    queda intacto y sigue gobernado por su propio registro (importacion_exists).

    Devuelve True si borró el gasto, False si no existía.
    """
    with _conn() as conn:
        row = conn.execute("SELECT id, fuente FROM gastos WHERE id=?", (gasto_id,)).fetchone()
        if not row:
            return False
        try:
            conn.execute("DELETE FROM movimientos_raw WHERE gasto_id=?", (gasto_id,))
        except sqlite3.OperationalError:
            pass  # tabla movimientos_raw inexistente (sin scrapers) — nada que borrar
        puntas = _borrar_puntas_creadas_de(conn, "id = ?", (gasto_id,))
        conn.execute("DELETE FROM gastos WHERE id=?", (gasto_id,))
    for f in puntas | {row["fuente"]}:   # cuentas manuales: el saldo sale de sus movimientos
        recalc_cuenta_saldo(f)
    return True


def find_duplicate_gastos() -> list[dict]:
    """
    Detecta grupos de gastos duplicados: misma cuenta (fuente) + fecha + monto +
    moneda + descripción, con 2+ filas. Excluye grupos que el usuario marcó como
    "no es duplicado" (duplicate_ignores) — pensado para movimientos legítimos
    que se repiten igual el mismo día (ej. dos compras idénticas).
    """
    with _conn() as conn:
        rows = conn.execute("""
            SELECT g.*
            FROM gastos g
            JOIN (
                SELECT fuente, fecha, monto, moneda, descripcion
                FROM gastos
                GROUP BY fuente, fecha, monto, moneda, descripcion
                HAVING COUNT(*) > 1
            ) dup ON dup.fuente = g.fuente AND dup.fecha = g.fecha
                 AND dup.monto = g.monto AND dup.moneda = g.moneda
                 AND dup.descripcion = g.descripcion
            LEFT JOIN duplicate_ignores di
                 ON di.fuente = g.fuente AND di.fecha = g.fecha
                AND di.monto = g.monto AND di.moneda = g.moneda
                AND di.descripcion = g.descripcion
            WHERE di.fuente IS NULL
            ORDER BY g.fecha DESC, g.fuente, g.descripcion
        """).fetchall()
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        d = dict(r)
        key = (d["fuente"], d["fecha"], d["monto"], d["moneda"], d["descripcion"])
        groups.setdefault(key, []).append(d)
    def _same_pdf(items: list[dict]) -> bool:
        """True si TODAS las filas vienen del mismo resumen PDF (import_id)."""
        ids = {it.get("import_id") for it in items}
        return (len(ids) == 1 and None not in ids
                and all(it.get("archivo_origen") not in (None, "scraper", "manual")
                        for it in items))

    # El PDF es la ley: dos consumos idénticos del MISMO resumen son compras
    # legítimas repetidas, no duplicados → no se ofrecen para borrar.
    return [
        {
            "fuente": k[0], "fecha": k[1], "monto": k[2], "moneda": k[3],
            "descripcion": k[4], "items": v,
        }
        for k, v in groups.items() if not _same_pdf(v)
    ]


def find_pdf_scraper_pairs(dias: int = 5, tol: float = 0.0,
                           automatico: bool = False) -> list[dict]:
    """
    Pares sospechosos "gasto del resumen PDF" ↔ "gasto del scraper" que son el
    mismo consumo con descripción distinta (ej. PDF 'TIENDASOFICIA 01/12' vs
    scraper 'TIENDASOFICIA'), por lo que `find_duplicate_gastos` (descripción
    exacta) no los ve. Cubre TODOS los gastos, categorizados o no.

    A diferencia de `find_pdf_gasto_for` (que corre solo al importar), acá:
      - la tolerancia de monto y la ventana de días son parámetros (UI);
      - NO se descarta un gasto-PDF ya conciliado con otro raw: justamente ese es
        un caso en que el automático deja pasar el duplicado;
      - es solo lectura: el usuario confirma cada fusión.
    Emparejamiento uno-a-uno, greedy por (|Δmonto|, |Δdías|, similitud).
    Respeta duplicate_ignores (clave del gasto del scraper).

    Entran todas las cuentas salvo las excluidas en Config → Importación.
    `automatico=True` (fusión sin confirmación): fuera de las tarjetas no se usa
    un gasto-PDF que ya tiene otro movimiento del scraper asociado — ahí puede
    haber dos movimientos reales iguales, y lo decide el usuario.
    """
    import difflib
    from user_config import read_user_config
    excluidas = set(read_user_config().get("dedup_pdf_scraper_excluir") or [])
    from datetime import datetime
    cuota_re = re.compile(r"\b(\d{1,2}/\d{1,3})\b")
    dias = max(0, min(31, int(dias)))
    tol = max(0.0, float(tol))   # 0 = mismo monto al centavo (+0,005 de ruido de float)
    with _conn() as conn:
        scr = conn.execute(
            """SELECT g.* FROM gastos g
                LEFT JOIN duplicate_ignores di
                  ON di.fuente=g.fuente AND di.fecha=g.fecha AND di.monto=g.monto
                 AND di.moneda=g.moneda AND di.descripcion=g.descripcion
                WHERE g.archivo_origen='scraper' AND di.fuente IS NULL""").fetchall()
        pdf = conn.execute(
            """SELECT * FROM gastos WHERE archivo_origen IS NOT NULL
               AND archivo_origen NOT IN ('scraper','manual')""").fetchall()
        usados = {r[0] for r in conn.execute(
            "SELECT gasto_id FROM movimientos_raw WHERE estado='matched' AND gasto_id IS NOT NULL")}
    scr = [g for g in scr if g["fuente"] not in excluidas]
    by_key: dict[tuple, list] = {}
    for p in pdf:
        if automatico and p["fuente"] not in _PDF_SCRAPER_FUENTES and p["id"] in usados:
            continue
        by_key.setdefault((p["fuente"], p["moneda"]), []).append(p)

    def _d(x):
        try:
            return datetime.fromisoformat(str(x)[:10])
        except ValueError:
            return None

    cands = []
    for sg in scr:
        sd, sm = _d(sg["fecha"]), float(sg["monto"] or 0)
        if sd is None:
            continue
        cs = cuota_re.search(str(sg["descripcion"] or "").lower())
        for pg in by_key.get((sg["fuente"], sg["moneda"]), []):
            pd_, pm = _d(pg["fecha"]), float(pg["monto"] or 0)
            if pd_ is None or abs(pm - sm) > tol + 0.005:
                continue
            if abs((pd_ - sd).days) > dias and not misma_cuota(
                    sg["descripcion"], sg["fecha"], pg["descripcion"], pg["fecha"]):
                continue
            cp = cuota_re.search(str(pg["descripcion"] or "").lower())
            if cs and cp and cs.group(1) != cp.group(1):
                continue
            ratio = difflib.SequenceMatcher(
                None, str(sg["descripcion"] or "").lower(), str(pg["descripcion"] or "").lower()).ratio()
            cands.append((abs(pm - sm), abs((pd_ - sd).days), -ratio, sg["id"], pg["id"], sg, pg))
    cands.sort(key=lambda c: c[:5])
    used_s: set[int] = set()
    used_p: set[int] = set()
    out = []
    for dm, dd, nr, sid, pid, sg, pg in cands:
        if sid in used_s or pid in used_p:
            continue
        used_s.add(sid); used_p.add(pid)
        out.append({"scraper": dict(sg), "pdf": dict(pg),
                    "dmonto": round(dm, 2), "ddias": dd, "similitud": round(-nr, 2)})
    out.sort(key=lambda x: x["pdf"]["fecha"], reverse=True)
    # Diagnóstico: estado de los movimientos raw de cada lado (explica por qué la
    # conciliación automática no los fusionó) + archivo del resumen.
    with _conn() as conn:
        for pr in out:
            pr["scraper_raws"] = [
                f'#{r["id"]}:{r["estado"]}' for r in conn.execute(
                    "SELECT id, estado FROM movimientos_raw WHERE gasto_id=?",
                    (pr["scraper"]["id"],)).fetchall()]
            pr["pdf_raws"] = [
                f'#{r["id"]}:{r["estado"]}' for r in conn.execute(
                    "SELECT id, estado FROM movimientos_raw WHERE gasto_id=?",
                    (pr["pdf"]["id"],)).fetchall()]
    return out


def auto_merge_pdf_scraper_exact() -> int:
    """
    Fusión automática ESTRICTA de duplicados PDF↔scraper, según la config del
    usuario (Config → Importación): `dedup_pdf_scraper_auto` (on/off),
    `dedup_pdf_scraper_dias` (ventana) y `dedup_pdf_scraper_tol` (monto).
    Pensada con defaults exactos (mismo día, mismo monto): el pareo es uno-a-uno,
    así que una compra legítima extra sin contraparte en el PDF no se toca.
    Devuelve cuántos pares fusionó.
    """
    from user_config import read_user_config, config_default
    try:
        cfg = read_user_config()
    except Exception:
        cfg = {}

    def g(k):
        v = cfg.get(k)
        return config_default(k) if v is None else v

    if not g("dedup_pdf_scraper_auto"):
        return 0
    try:
        pairs = find_pdf_scraper_pairs(dias=int(g("dedup_pdf_scraper_dias")),
                                       tol=float(g("dedup_pdf_scraper_tol")),
                                       automatico=True)
    except Exception as exc:
        logger.warning("[dedup-auto] no pude buscar pares PDF↔scraper: %s", exc)
        return 0
    if any(pr["pdf"]["fuente"] not in _PDF_SCRAPER_FUENTES for pr in pairs):
        try:
            _backup_antes_de_fusionar_cuentas()
        except Exception as exc:
            logger.warning("[dedup-auto] no pude guardar la copia previa (%s): "
                           "no fusiono movimientos de cuentas", exc)
            pairs = [pr for pr in pairs if pr["pdf"]["fuente"] in _PDF_SCRAPER_FUENTES]
    merged = 0
    for pr in pairs:
        if merge_pdf_scraper_pair(pr["scraper"]["id"], pr["pdf"]["id"]):
            merged += 1
            logger.info("[dedup-auto] %s %s %s: scraper id=%d (%s) fusionado en PDF id=%d (%s)",
                        pr["pdf"]["fuente"], pr["pdf"]["fecha"], pr["pdf"]["monto"],
                        pr["scraper"]["id"], (pr["scraper"]["descripcion"] or "")[:30],
                        pr["pdf"]["id"], (pr["pdf"]["descripcion"] or "")[:30])
    return merged


def _backup_antes_de_fusionar_cuentas() -> None:
    """Copia única de la base antes de la primera fusión automática en cuentas,
    para poder recuperar movimientos si alguna fusión no correspondía."""
    destino = os.path.join(os.path.dirname(get_db_path()), "gastos.antes-fusion-cuentas.db")
    if os.path.exists(destino):
        return
    temporal = destino + ".tmp"
    with _conn() as conn:
        copia = sqlite3.connect(temporal)
        try:
            conn.backup(copia)
        finally:
            copia.close()
    os.replace(temporal, destino)
    logger.info("[dedup-auto] copia previa de la base guardada en %s", destino)


def _mover_referencias(conn, viejo: int, nuevo: int) -> None:
    """Lo que apuntaba al movimiento que se fusiona pasa al que queda."""
    conn.execute("UPDATE gastos SET no_cuenta = 1 WHERE id = ? AND EXISTS "
                 "(SELECT 1 FROM gastos WHERE id = ? AND no_cuenta = 1)", (nuevo, viejo))
    conn.execute("UPDATE pagos SET gasto_id = ? WHERE gasto_id = ?", (nuevo, viejo))
    conn.execute("UPDATE pagos SET gasto_descartado = ? WHERE gasto_descartado = ?", (nuevo, viejo))
    conn.execute("UPDATE OR IGNORE extracciones_ignoradas SET gasto_id = ? WHERE gasto_id = ?",
                 (nuevo, viejo))


def heredar_del_scraper(conn, scraper_id: int, pdf_id: int) -> None:
    """
    Pasa al gasto del PDF lo que valga la pena conservar del gasto del scraper que
    se va a borrar: categoría, nombre editado, persona, vínculo de transferencia y
    división en partes. Única regla para toda unificación PDF↔scraper: lo que el
    PDF ya tiene cargado a mano nunca se pisa. No borra el gasto del scraper.
    """
    s = conn.execute("SELECT * FROM gastos WHERE id=?", (scraper_id,)).fetchone()
    p = conn.execute("SELECT * FROM gastos WHERE id=?", (pdf_id,)).fetchone()
    if not s or not p:
        return
    if s["categoria"] and (
        (s["categoria_fuente"] == "manual" and p["categoria_fuente"] != "manual")
        or (s["categoria_fuente"] != "manual" and not p["categoria"])
    ):
        conn.execute("UPDATE gastos SET categoria=?, categoria_fuente=? WHERE id=?",
                     (s["categoria"], s["categoria_fuente"], pdf_id))
    # Lo que el usuario cargó sobre el gasto del scraper pasa al del PDF.
    conn.execute(
        "UPDATE gastos SET descripcion_editada=COALESCE(NULLIF(descripcion_editada,''), ?), "
        "usuario=COALESCE(NULLIF(usuario,''), ?) WHERE id=?",
        (s["descripcion_editada"], s["usuario"], pdf_id))
    # Vínculo de transferencia: se hereda si el del PDF no tenía uno propio.
    vinculado = lambda gid: conn.execute(
        "SELECT 1 FROM transfer_pairs WHERE id_out=? OR id_in=?", (gid, gid)).fetchone()
    if vinculado(scraper_id) and not vinculado(pdf_id):
        conn.execute("UPDATE transfer_pairs SET id_out=? WHERE id_out=?", (pdf_id, scraper_id))
        conn.execute("UPDATE transfer_pairs SET id_in=? WHERE id_in=?", (pdf_id, scraper_id))
        # La categoría acompaña al vínculo, pero nunca pisa una puesta a mano en el PDF.
        if s["categoria"] and p["categoria_fuente"] != "manual":
            conn.execute("UPDATE gastos SET categoria=?, categoria_fuente=? WHERE id=?",
                         (s["categoria"], s["categoria_fuente"], pdf_id))
    conn.execute("DELETE FROM transfer_pairs WHERE id_out=? OR id_in=?", (scraper_id, scraper_id))
    _mover_referencias(conn, scraper_id, pdf_id)
    mover_partes(conn, scraper_id, pdf_id)


def merge_pdf_scraper_pair(scraper_id: int, pdf_id: int) -> bool:
    """Fusiona un par confirmado: gana el gasto del PDF (hereda categoría manual
    del scraper si corresponde), el raw del scraper queda 'matched' al PDF y se
    borra el gasto del scraper."""
    with _conn() as conn:
        s = conn.execute("SELECT * FROM gastos WHERE id=? AND archivo_origen='scraper'",
                         (scraper_id,)).fetchone()
        p = conn.execute(
            "SELECT * FROM gastos WHERE id=? AND archivo_origen IS NOT NULL "
            "AND archivo_origen NOT IN ('scraper','manual')", (pdf_id,)).fetchone()
        if not s or not p:
            return False
        heredar_del_scraper(conn, scraper_id, pdf_id)
        conn.execute("UPDATE movimientos_raw SET estado='matched', gasto_id=? WHERE gasto_id=?",
                     (pdf_id, scraper_id))
        conn.execute("DELETE FROM gastos WHERE id=?", (scraper_id,))
    return True


def find_provisional_pairs() -> list[dict]:
    """
    Pares "provisorio ↔ liquidado" del scraper: mismo fuente + fecha + monto + moneda,
    uno con descripción genérica/temporal (ej. BBVA 'CONSUMO EN PESOS', configurable
    en Config → Importación) y otro con descripción específica. Son la misma compra
    vista en dos momentos; `find_duplicate_gastos` no los ve (descripción distinta) y
    la unificación automática del scraper solo actúa si el monto es único ese día.
    Solo gastos del scraper (el PDF es la ley: nunca se tocan). Es solo lectura:
    el usuario confirma cada fusión. Se empareja uno-a-uno; respeta duplicate_ignores.
    """
    from scrapers_db import _is_generic, _load_dedup_config
    descs, prefixes = _load_dedup_config()
    with _conn() as conn:
        rows = conn.execute(
            """SELECT g.* FROM gastos g
               LEFT JOIN duplicate_ignores di
                 ON di.fuente=g.fuente AND di.fecha=g.fecha AND di.monto=g.monto
                AND di.moneda=g.moneda AND di.descripcion=g.descripcion
               WHERE g.archivo_origen='scraper' AND di.fuente IS NULL
               ORDER BY g.fecha DESC, g.id"""
        ).fetchall()
    groups: dict[tuple, dict] = {}
    for r in rows:
        d = dict(r)
        k = (d["fuente"], d["fecha"], d["monto"], d["moneda"])
        bucket = groups.setdefault(k, {"gen": [], "esp": []})
        bucket["gen" if _is_generic(d["descripcion"] or "", descs, prefixes) else "esp"].append(d)
    out = []
    for b in groups.values():
        for gen, esp in zip(b["gen"], b["esp"]):
            out.append({"provisorio": gen, "liquidado": esp})
    return out


def merge_provisional_pair(provisorio_id: int, liquidado_id: int) -> bool:
    """Fusiona un par confirmado: queda el liquidado (hereda la categoría manual del
    provisorio si corresponde), los raws del provisorio pasan a 'matched' al liquidado
    y se borra el gasto provisorio. Solo gastos del scraper."""
    with _conn() as conn:
        a = conn.execute("SELECT * FROM gastos WHERE id=? AND archivo_origen='scraper'",
                         (provisorio_id,)).fetchone()
        b = conn.execute("SELECT * FROM gastos WHERE id=? AND archivo_origen='scraper'",
                         (liquidado_id,)).fetchone()
        if not a or not b or a["id"] == b["id"]:
            return False
        if a["categoria"] and (
            (a["categoria_fuente"] == "manual" and b["categoria_fuente"] != "manual")
            or not b["categoria"]
        ):
            conn.execute("UPDATE gastos SET categoria=?, categoria_fuente=? WHERE id=?",
                         (a["categoria"], a["categoria_fuente"], liquidado_id))
        conn.execute("UPDATE movimientos_raw SET estado='matched', gasto_id=? WHERE gasto_id=?",
                     (liquidado_id, provisorio_id))
        _mover_referencias(conn, provisorio_id, liquidado_id)
        mover_partes(conn, provisorio_id, liquidado_id)
        conn.execute("DELETE FROM gastos WHERE id=?", (provisorio_id,))
    return True


def ignore_duplicate_group(fuente: str, fecha: str, monto: str, moneda: str,
                            descripcion: str) -> None:
    """Persist a user-dismissed duplicate group so it never reappears."""
    with _conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO duplicate_ignores "
            "(fuente, fecha, monto, moneda, descripcion) VALUES (?,?,?,?,?)",
            (fuente, fecha, monto, moneda, descripcion),
        )


def unignore_duplicate_group(fuente: str, fecha: str, monto: str, moneda: str,
                              descripcion: str) -> None:
    """Remove a previously ignored duplicate group."""
    with _conn() as conn:
        conn.execute(
            "DELETE FROM duplicate_ignores "
            "WHERE fuente=? AND fecha=? AND monto=? AND moneda=? AND descripcion=?",
            (fuente, fecha, monto, moneda, descripcion),
        )


def get_ignored_duplicate_groups() -> list[dict]:
    """Return ignored duplicate groups, with the still-existing member gastos."""
    with _conn() as conn:
        ignored = conn.execute("SELECT * FROM duplicate_ignores").fetchall()
        groups = []
        for ig in ignored:
            items = conn.execute(
                "SELECT * FROM gastos WHERE fuente=? AND fecha=? AND monto=? "
                "AND moneda=? AND descripcion=?",
                (ig["fuente"], ig["fecha"], ig["monto"], ig["moneda"], ig["descripcion"]),
            ).fetchall()
            groups.append({
                "fuente": ig["fuente"], "fecha": ig["fecha"], "monto": ig["monto"],
                "moneda": ig["moneda"], "descripcion": ig["descripcion"],
                "items": [dict(r) for r in items],
            })
    return groups


def monthly_summary(excluir_especiales: bool = True) -> list[dict]:
    """
    Returns month-by-month ARS totals.
    positive monto = egreso for ALL sources.
    Special categories (Transferencia, Transferencia Intercuentas, user-defined) are
    excluded by default.
    """
    base = "WHERE moneda = 'ARS'"
    params: list = []
    if excluir_especiales:
        base += f" AND {_CUENTA_SQL}"
    query = f"""
        SELECT {_mes_sql()} AS mes,
          ROUND(SUM(CASE WHEN CAST(monto AS REAL) > 0 THEN  CAST(monto AS REAL) ELSE 0 END), 2) AS egresos,
          ROUND(SUM(CASE WHEN CAST(monto AS REAL) < 0 THEN -CAST(monto AS REAL) ELSE 0 END), 2) AS ingresos
        FROM gastos_lineas
        {base}
        GROUP BY mes ORDER BY mes
    """
    with _conn() as conn:
        rows = conn.execute(query, params).fetchall()
        neto = {r["dim"]: float(r["total"] or 0)
                for r in conn.execute(_neto_por(_mes_sql(), base), params).fetchall()}
    # Egresos netos de devoluciones (por categoría). Lo que la devolución restó de
    # egresos sale también de ingresos, así ingresos − egresos no cambia.
    out = []
    for r in rows:
        eg_bruto = float(r["egresos"] or 0)
        eg = neto.get(r["mes"], eg_bruto)
        out.append({"mes": r["mes"], "ingresos": round(float(r["ingresos"] or 0) - (eg_bruto - eg), 2),
                    "egresos": round(eg, 2)})
    return out


def _detect_transfer_pairs(
    type_a: str, type_b: str, days_window: int, specials: set, ignored: set
) -> list[dict]:
    """
    Internal helper: find candidate pairs between accounts of the given
    cuenta_tipo values.  type_a must be egreso side (monto > 0),
    type_b must be ingreso side (monto < 0).
    """
    # Se proponen las puntas que todavía no tienen pareja (aunque ya estén tipadas como
    # transferencia): quedan afuera las ya vinculadas y las marcadas «no cuenta».
    # Antes era un JOIN de todos contra todos con cálculos por fila (sin índice posible: ~8
    # millones de comparaciones, ~2 s en la Raspberry). Ahora se traen los dos lados ya
    # filtrados y se cruzan por monto en memoria (lineal). Mismo criterio que el JOIN.
    _vinc = "SELECT id_out FROM transfer_pairs UNION SELECT id_in FROM transfer_pairs"
    lado = f"""
        SELECT g.id, g.fecha, g.descripcion, g.monto, g.fuente
          FROM gastos g JOIN cuentas c ON c.fuente = g.fuente
         WHERE c.cuenta_tipo = ? AND g.moneda = 'ARS' AND CAST(g.monto AS REAL) {{signo}} 0
           AND g.id NOT IN ({_vinc}) AND COALESCE(g.no_cuenta, 0) = 0"""
    with _conn() as conn:
        lado_a = conn.execute(lado.format(signo=">") + " ORDER BY g.fecha DESC, g.id", (type_a,)).fetchall()
        lado_b = conn.execute(lado.format(signo="<") + " ORDER BY g.id", (type_b,)).fetchall()
    from datetime import date as _date
    def _dia(f):
        try: return _date.fromisoformat(str(f)[:10]).toordinal()
        except ValueError: return None
    por_monto: dict = {}
    for r in lado_b:
        por_monto.setdefault(abs(float(r["monto"])), []).append((r, _dia(r["fecha"])))
    rows = []
    for a in lado_a:
        da = _dia(a["fecha"])
        if da is None:
            continue
        for b, db_ in por_monto.get(abs(float(a["monto"])), ()):
            if db_ is None or a["fuente"] == b["fuente"] or abs(da - db_) > days_window:
                continue
            rows.append({"id_out": a["id"], "fecha_out": a["fecha"], "desc_out": a["descripcion"],
                         "monto_out": a["monto"], "fuente_out": a["fuente"],
                         "id_in": b["id"], "fecha_in": b["fecha"], "desc_in": b["descripcion"],
                         "monto_in": b["monto"], "fuente_in": b["fuente"],
                         # primero la fecha más cercana; a igual distancia, la que sale antes de entrar
                         "_cerca": (abs(da - db_), da > db_)})
    # Se reparte por cercanía y no por orden de lista: si no, la salida más nueva se queda
    # con la entrada aunque haya otra del mismo día.
    rows.sort(key=lambda r: r.pop("_cerca"))
    seen: set = set()
    seen_out: set = set()
    seen_in: set = set()
    result = []
    for r in rows:
        key = tuple(sorted([r["id_out"], r["id_in"]]))
        if key in seen or r["id_out"] in seen_out or r["id_in"] in seen_in:
            continue
        if (r["id_out"], r["id_in"]) in ignored:
            continue
        seen.add(key)
        seen_out.add(r["id_out"])
        seen_in.add(r["id_in"])
        result.append(dict(r))
    result.sort(key=lambda r: str(r["fecha_out"]), reverse=True)
    return result


def detect_transfers(days_window: int = 3) -> list[dict]:
    """Find candidate bank→bank inter-account transfer pairs."""
    specials = get_special_categorias()
    with _conn() as conn:
        ignored = {(r[0], r[1]) for r in conn.execute(
            "SELECT id_out, id_in FROM transfer_ignores"
        ).fetchall()}
    return _detect_transfer_pairs("bank", "bank", days_window, specials, ignored)


def detect_card_payments(days_window: int = 1) -> list[dict]:
    """Find candidate bank→credit_card payment pairs (tight ±1 day window)."""
    specials = get_special_categorias()
    with _conn() as conn:
        ignored = {(r[0], r[1]) for r in conn.execute(
            "SELECT id_out, id_in FROM transfer_ignores"
        ).fetchall()}
    return _detect_transfer_pairs("bank", "credit_card", days_window, specials, ignored)


def ignore_transfer_pair(id_out: int, id_in: int) -> None:
    """Persist a user-dismissed transfer suggestion so it never reappears."""
    with _conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO transfer_ignores (id_out, id_in) VALUES (?,?)",
            (id_out, id_in),
        )


def unignore_transfer_pair(id_out: int, id_in: int) -> None:
    """Remove a previously ignored transfer suggestion."""
    with _conn() as conn:
        conn.execute(
            "DELETE FROM transfer_ignores WHERE id_out=? AND id_in=?",
            (id_out, id_in),
        )


def get_ignored_transfer_pairs() -> list[dict]:
    """Return ignored suggestions whose gastos still exist, with gasto details."""
    with _conn() as conn:
        rows = conn.execute("""
            SELECT ti.id_out, ti.id_in,
                   a.fecha AS fecha_out, a.descripcion AS desc_out,
                   a.monto AS monto_out, a.fuente AS fuente_out,
                   b.fecha AS fecha_in,  b.descripcion AS desc_in,
                   b.monto AS monto_in,  b.fuente AS fuente_in
            FROM transfer_ignores ti
            JOIN gastos a ON a.id = ti.id_out
            JOIN gastos b ON b.id = ti.id_in
            ORDER BY a.fecha DESC
        """).fetchall()
    return [dict(r) for r in rows]


def mark_transfers(id_pairs: list[tuple[int, int]],
                   categoria: str = "Transferencia Intercuentas"):
    """Mark both sides of each transfer pair with the given categoria and record
    the explicit link in transfer_pairs."""
    ids = list({i for pair in id_pairs for i in pair})
    if not ids:
        return
    placeholders = ",".join("?" * len(ids))
    with _conn() as conn:
        conn.execute(
            f"UPDATE gastos SET categoria=?, categoria_fuente='auto' WHERE id IN ({placeholders})",
            [categoria] + ids,
        )
        conn.executemany(
            "INSERT OR IGNORE INTO transfer_pairs (id_out, id_in) VALUES (?,?)",
            [(int(p[0]), int(p[1])) for p in id_pairs],
        )


def get_transfer_candidates() -> dict:
    """
    Returns cuenta transactions without special categories for the workspace.
    - egresos / ingresos: bank accounts (monto > 0 / < 0)
    - cc_ingresos: credit card accounts, monto < 0 (payment credits)
    """
    spec_params: list = []
    excl = ("AND g.id NOT IN (SELECT id_out FROM transfer_pairs UNION SELECT id_in FROM transfer_pairs) "
            "AND COALESCE(g.no_cuenta, 0) = 0")
    query = (
        f"SELECT g.id, g.fecha, g.descripcion, g.monto, g.fuente, g.moneda, "
        f"       g.categoria, c.cuenta_tipo "
        f"FROM gastos g JOIN cuentas c ON c.fuente = g.fuente "
        f"WHERE g.moneda='ARS' {excl} ORDER BY g.fecha DESC"
    )
    with _conn() as conn:
        all_rows = conn.execute(query, spec_params).fetchall()
    bank_rows = [dict(r) for r in all_rows if r["cuenta_tipo"] == "bank"]
    cc_rows   = [dict(r) for r in all_rows if r["cuenta_tipo"] == "credit_card"]
    return {
        "egresos":     [r for r in bank_rows if float(r["monto"]) > 0],
        "ingresos":    [r for r in bank_rows if float(r["monto"]) < 0],
        "cc_ingresos": [r for r in cc_rows   if float(r["monto"]) < 0],
    }


def get_existing_transfer_pairs(days_window: int = 60) -> dict:
    """
    Returns existing 'Transferencia Intercuentas' / 'Transferencia' transactions.

    Primary source: transfer_pairs table (explicit links written by mark_transfers).
    Fallback: reconstruction by amount+date proximity for legacy pairs confirmed
    before transfer_pairs existed.
    Returns {"pairs": [{"out": {...}, "in": {...}}, ...], "singles": [{...}, ...]}
    """
    from datetime import datetime as _dt
    with _conn() as conn:
        # 1. Explicit pairs from transfer_pairs table
        explicit_rows = conn.execute("""
            SELECT tp.id_out, tp.id_in,
                   a.fecha AS fecha_out, a.descripcion AS desc_out,
                   a.monto AS monto_out, a.fuente AS fuente_out,
                   b.fecha AS fecha_in,  b.descripcion AS desc_in,
                   b.monto AS monto_in,  b.fuente AS fuente_in,
                   COALESCE(a.categoria, b.categoria) AS categoria
            FROM transfer_pairs tp
            JOIN gastos a ON a.id = tp.id_out
            JOIN gastos b ON b.id = tp.id_in
            ORDER BY a.fecha DESC
        """).fetchall()

        # 2. All marked transactions not already in an explicit pair
        paired_ids = {r["id_out"] for r in explicit_rows} | {r["id_in"] for r in explicit_rows}
        ph = ",".join("?" * len(paired_ids)) if paired_ids else "NULL"
        legacy_rows = conn.execute(
            f"SELECT id, fecha, descripcion, monto, fuente, moneda "
            f"FROM gastos WHERE categoria IN ('Transferencia Intercuentas','Transferencia','Pago de Tarjeta') "
            f"AND moneda='ARS'"
            + (f" AND id NOT IN ({ph})" if paired_ids else "") +
            " ORDER BY fecha DESC",
            list(paired_ids),
        ).fetchall()

    pairs = [{"out": {"id": r["id_out"], "fecha": r["fecha_out"],
                      "descripcion": r["desc_out"], "monto": r["monto_out"],
                      "fuente": r["fuente_out"]},
              "in":  {"id": r["id_in"],  "fecha": r["fecha_in"],
                      "descripcion": r["desc_in"],  "monto": r["monto_in"],
                      "fuente": r["fuente_in"]},
              "categoria": r["categoria"]}
             for r in explicit_rows]

    # Legacy fallback: reconstruct unpaired marked transactions by amount+date.
    # Don't filter by fuente type — "Pago de Tarjeta" pairs have CC on the ingreso side.
    legacy = [dict(r) for r in legacy_rows]
    out_rows = [r for r in legacy if float(r["monto"]) > 0]
    in_rows  = [r for r in legacy if float(r["monto"]) < 0]
    used_out: set = set()
    used_in:  set = set()
    for o in out_rows:
        for i in in_rows:
            if i["id"] in used_in:
                continue
            if abs(abs(float(o["monto"])) - abs(float(i["monto"]))) > 0.01:
                continue
            try:
                d_o = _dt.strptime(o["fecha"], "%Y-%m-%d").date()
                d_i = _dt.strptime(i["fecha"], "%Y-%m-%d").date()
                if abs((d_o - d_i).days) > days_window:
                    continue
            except ValueError:
                pass
            pairs.append({"out": o, "in": i})
            used_out.add(o["id"])
            used_in.add(i["id"])
            break
    singles = [r for r in legacy if r["id"] not in used_out and r["id"] not in used_in]
    return {"pairs": pairs, "singles": singles}


def unmark_transfers(ids: list[int]) -> int:
    """Remove transfer category from given transaction IDs and delete their pair link."""
    if not ids:
        return 0
    ph = ",".join("?" * len(ids))
    with _conn() as conn:
        creadas = conn.execute(
            f"""SELECT c.id, c.fuente, o.id AS original FROM transfer_pairs tp
                  JOIN gastos c ON c.id IN (tp.id_out, tp.id_in)
                  JOIN gastos o ON o.id IN (tp.id_out, tp.id_in) AND o.id <> c.id
                 WHERE (tp.id_out IN ({ph}) OR tp.id_in IN ({ph}))
                   AND {_sql_punta_creada('c')} AND NOT {_sql_punta_creada('o')}""",
            ids + ids).fetchall()
        for r in creadas:   # la punta inventada se va; el original no se vuelve a convertir solo
            conn.execute("DELETE FROM gastos WHERE id = ?", (r["id"],))
            conn.execute("INSERT OR IGNORE INTO extracciones_ignoradas (gasto_id) VALUES (?)",
                         (r["original"],))
        cur = conn.execute(
            f"UPDATE gastos SET categoria=NULL, categoria_fuente=NULL WHERE id IN ({ph})",
            ids,
        )
        # Remove any transfer_pairs rows that involve these IDs
        conn.execute(
            f"DELETE FROM transfer_pairs WHERE id_out IN ({ph}) OR id_in IN ({ph})",
            ids + ids,
        )
        count = cur.rowcount
    for f in {r["fuente"] for r in creadas}:
        recalc_cuenta_saldo(f)
    return count


def get_gasto(gasto_id: int) -> Optional[dict]:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM gastos WHERE id=?", (gasto_id,)).fetchone()
    return dict(row) if row else None


def list_categorias() -> list[str]:
    with _conn() as conn:
        rows = conn.execute("""
            SELECT DISTINCT nombre FROM (
                SELECT categoria AS nombre FROM gastos WHERE categoria IS NOT NULL AND categoria != ''
                UNION
                SELECT categoria FROM gasto_partes WHERE categoria IS NOT NULL AND categoria != ''
                UNION
                SELECT nombre FROM categorias WHERE nombre IS NOT NULL AND nombre != ''
            ) ORDER BY nombre
        """).fetchall()
    return [r[0] for r in rows]


def _soltar_punta_sin_transferencia(gasto_id: int) -> Optional[str]:
    """Un movimiento que deja de ser transferencia (p. ej. una extracción que se gastó
    entera) no puede conservar la entrada creada en la otra cuenta. Se puede categorizar
    cualquiera de las dos puntas: queda el movimiento original (con la categoría), se borra
    la entrada creada y el original sale de la conversión automática para que no vuelva.
    Devuelve el nombre de la cuenta de la entrada borrada."""
    g = get_gasto(gasto_id)
    if not g or not g.get("categoria") or g.get("tipo_mov") in ("transferencia", "pago_tarjeta"):
        return None
    with _conn() as conn:
        fila = conn.execute(
            """SELECT o.id, o.archivo_origen, o.descripcion, o.fuente FROM transfer_pairs tp
                 JOIN gastos o ON o.id = CASE WHEN tp.id_out = ? THEN tp.id_in ELSE tp.id_out END
                WHERE (tp.id_out = ? OR tp.id_in = ?)""",
            (gasto_id, gasto_id, gasto_id)).fetchone()
    if not fila:
        return None

    def creada(m):
        return m["archivo_origen"] == "manual" and str(m["descripcion"]).startswith(
            ("Extracción ", "Transferencia desde ", "Transferencia hacia "))

    otra = dict(fila)
    if creada(otra):
        original_id, entrada = gasto_id, otra
    elif creada(g):
        # Se categorizó la entrada creada: la categoría es del movimiento original.
        original_id, entrada = otra["id"], g
        with _conn() as conn:
            conn.execute("UPDATE gastos SET categoria=?, categoria_fuente='manual' WHERE id=?",
                         (g["categoria"], original_id))
    else:
        return None
    with _conn() as conn:
        c = conn.execute("SELECT nombre FROM cuentas WHERE fuente=?", (entrada["fuente"],)).fetchone()
    ignorar_extracciones([original_id])
    delete_gasto_any(entrada["id"])
    return c["nombre"] if c else None


def update_categoria(gasto_id: int, categoria: str) -> Optional[str]:
    """Devuelve el nombre de la cuenta si al recategorizar se borró la otra punta."""
    # Empty category → clear categoria_fuente so rules can re-apply
    cf = "manual" if categoria and categoria.strip() else None
    with _conn() as conn:
        conn.execute(
            "UPDATE gastos SET categoria = ?, categoria_fuente = ? WHERE id = ?",
            (categoria or None, cf, gasto_id),
        )
    return _soltar_punta_sin_transferencia(gasto_id)


def update_gasto_fecha(gasto_id: int, fecha: str):
    with _conn() as conn:
        conn.execute("UPDATE gastos SET fecha = ? WHERE id = ?", (fecha, gasto_id))


def update_usuario(gasto_id: int, usuario: str):
    with _conn() as conn:
        conn.execute("UPDATE gastos SET usuario = ? WHERE id = ?", (usuario or None, gasto_id))


def update_descripcion_editada(gasto_id: int, descripcion_editada: Optional[str]):
    val = descripcion_editada.strip() if descripcion_editada and descripcion_editada.strip() else None
    with _conn() as conn:
        conn.execute("UPDATE gastos SET descripcion_editada = ? WHERE id = ?", (val, gasto_id))


def rename_categoria_in_gastos(old: str, new: Optional[str]) -> int:
    """Rename (or clear if new=None/empty) a category across gastos + categorias table."""
    new_val  = new.strip() if new and new.strip() else None
    new_cf   = "manual" if new_val else None
    old_str  = old.strip()
    with _conn() as conn:
        ya_existe = new_val and conn.execute(
            "SELECT 1 FROM categorias WHERE nombre=? UNION SELECT 1 FROM gastos WHERE categoria=?",
            (new_val, new_val)).fetchone()
        if new_val and not ya_existe:
            # El tipo (transferencia / pago de tarjeta) pasa al nombre nuevo ANTES de tocar
            # los gastos (el trigger lo lee). El viejo se conserva: la app escribe algunos.
            conn.execute("INSERT OR IGNORE INTO categoria_tipo (nombre, tipo) "
                         "SELECT ?, tipo FROM categoria_tipo WHERE nombre=?", (new_val, old_str))
        conn.execute(
            "UPDATE gastos SET categoria=?, categoria_fuente=? WHERE categoria=?",
            (new_val, new_cf, old_str),
        )
        count = conn.execute("SELECT changes()").fetchone()[0]
        count += conn.execute("UPDATE gasto_partes SET categoria=? WHERE categoria=?",
                              (new_val, old_str)).rowcount
        if not new_val:
            conn.execute("DELETE FROM categorias WHERE nombre=?", (old_str,))
            return count
        conn.execute("UPDATE pagos SET categoria=? WHERE categoria=?", (new_val, old_str))
        # Al unir dos categorías manda lo que ya tenía la de destino.
        for tabla in ("presupuestos", "presupuesto_vigencia"):
            conn.execute(f"UPDATE OR IGNORE {tabla} SET categoria=? WHERE categoria=?", (new_val, old_str))
            conn.execute(f"DELETE FROM {tabla} WHERE categoria=?", (old_str,))
        destino = conn.execute("SELECT id FROM categorias WHERE nombre=?", (new_val,)).fetchone()
        if destino:
            origen = conn.execute("SELECT id FROM categorias WHERE nombre=?", (old_str,)).fetchone()
            if origen and origen["id"] != destino["id"]:
                conn.execute("UPDATE categorias SET parent=? WHERE parent=? AND id<>?",
                             (destino["id"], origen["id"], destino["id"]))
                conn.execute("UPDATE categorias SET parent=NULL WHERE id=? AND parent=?",
                             (destino["id"], origen["id"]))
                conn.execute("DELETE FROM categorias WHERE id=?", (origen["id"],))
        else:
            conn.execute("UPDATE categorias SET nombre=? WHERE nombre=?", (new_val, old_str))
        for r in conn.execute("SELECT id, filtros FROM custom_charts").fetchall():
            try:
                filtros = json.loads(r["filtros"] or "{}")
            except ValueError:
                continue
            if filtros.get("categoria") == old_str:
                filtros["categoria"] = new_val
                conn.execute("UPDATE custom_charts SET filtros=? WHERE id=?",
                             (json.dumps(filtros), r["id"]))
        return count


def rename_usuario_in_gastos(old_name: str, new_name: str) -> int:
    """Rename all occurrences of a persona in the gastos table. Returns rows updated."""
    with _conn() as conn:
        conn.execute(
            "UPDATE gastos SET usuario = ? WHERE usuario = ?",
            (new_name.strip(), old_name.strip()),
        )
        return conn.execute("SELECT changes()").fetchone()[0]


def delete_gastos_by_archivo(archivo: str):
    with _conn() as conn:
        conn.execute("DELETE FROM gastos WHERE archivo_origen = ?", (archivo,))


# ── Stats ──────────────────────────────────────────────────────────────────────

def _base_where(fuente=None, usuario=None, mes=None, meses=None, extra="", moneda='ARS',
                excluir_especiales=True, categoria=None):
    """Build WHERE clause + params for stats queries."""
    conds = []
    params = []
    if excluir_especiales and not categoria:  # skip special-exclusion when drilling into a specific cat
        conds.append(_CUENTA_SQL)
    elif excluir_especiales:  # la categoría especial se muestra, lo marcado «No cuenta» no
        conds.append("COALESCE(no_cuenta, 0) = 0")
    if moneda:
        conds.insert(0, "moneda = ?"); params.insert(0, moneda)
    if fuente:
        conds.append("fuente = ?"); params.append(fuente)
    if usuario:
        conds.append("usuario = ?"); params.append(usuario)
    if categoria:
        conds.append("categoria = ?"); params.append(categoria)
    if mes:
        conds.append(f"{_mes_sql()} = ?"); params.append(mes)
    elif meses:
        conds.append(f"fecha >= date('now', '-{int(meses)} months')")
    if extra:
        conds.append(extra)
    return "WHERE " + " AND ".join(conds), params


def stats_by_category(fuente=None, usuario=None, mes=None, meses=6, moneda='ARS', excluir_especiales=True, categoria=None):
    where, params = _base_where(fuente, usuario, mes, meses if not mes else None, moneda=moneda, excluir_especiales=excluir_especiales, categoria=categoria)
    q = f"""SELECT COALESCE(NULLIF(TRIM(categoria),''),'Sin categoría') AS cat,
              ROUND(SUM({_NETO_EXPR}),2) AS total,
              COUNT(DISTINCT id) AS cnt
            FROM gastos_lineas {where}
            GROUP BY cat HAVING total > 0 ORDER BY total DESC"""
    with _conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [{"categoria": r["cat"], "total": float(r["total"]), "count": r["cnt"]} for r in rows]


def stats_dia(fecha: str, moneda: str = 'ARS', excluir_especiales: bool = True) -> dict:
    """Resumen de un día: total, por categoría, movimientos y comparación con el
    promedio diario de los 30 días previos (solo egresos, mismas exclusiones que
    el resto de las stats)."""
    where, params = _base_where(moneda=moneda, excluir_especiales=excluir_especiales,
                                extra="substr(fecha,1,10) = ? AND CAST(monto AS REAL) > 0")
    params = params + [fecha]
    with _conn() as conn:
        cats = conn.execute(
            f"""SELECT COALESCE(NULLIF(categoria,''),'Sin categoría') AS cat,
                       ROUND(SUM({_EGRESO_EXPR}),2) AS total, COUNT(DISTINCT id) AS cnt
                FROM gastos_lineas {where} GROUP BY cat ORDER BY total DESC""", params).fetchall()
        movs = conn.execute(
            f"""SELECT id, COALESCE(NULLIF(descripcion_editada,''), descripcion) AS descripcion,
                       COALESCE(NULLIF(categoria,''),'Sin categoría') AS categoria,
                       fuente, CAST(monto AS REAL) AS monto
                FROM gastos_lineas {where} ORDER BY monto DESC LIMIT 15""", params).fetchall()
        w2, p2 = _base_where(moneda=moneda, excluir_especiales=excluir_especiales,
                             extra="substr(fecha,1,10) < ? AND substr(fecha,1,10) >= date(?, '-30 days') "
                                   "AND CAST(monto AS REAL) > 0")
        prev = conn.execute(
            f"SELECT COALESCE(SUM({_EGRESO_EXPR}),0) AS t FROM gastos_lineas {w2}",
            p2 + [fecha, fecha]).fetchone()
    total = round(sum(float(c["total"]) for c in cats), 2)
    return {
        "fecha": fecha,
        "total": total,
        "count": sum(c["cnt"] for c in cats),
        "promedio_30d": round(float(prev["t"]) / 30, 2),
        "by_category": [{"categoria": c["cat"], "total": float(c["total"]), "count": c["cnt"]} for c in cats],
        "movimientos": [dict(m) for m in movs],
    }


def stats_by_fuente(usuario=None, mes=None, meses=6, moneda='ARS', excluir_especiales=True, categoria=None):
    where, params = _base_where(None, usuario, mes, meses if not mes else None, moneda=moneda, excluir_especiales=excluir_especiales, categoria=categoria)
    q = f"""SELECT dim AS fuente, total AS egreso FROM ({_neto_por("fuente", where)})
            WHERE egreso > 0 ORDER BY egreso DESC"""
    with _conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [{"fuente": r["fuente"], "total": float(r["egreso"])} for r in rows]


def stats_by_usuario(fuente=None, mes=None, meses=6, moneda='ARS', excluir_especiales=True, categoria=None):
    where, params = _base_where(fuente, None, mes, meses if not mes else None, moneda=moneda, excluir_especiales=excluir_especiales, categoria=categoria)
    q = f"""SELECT dim AS usr, total AS egreso FROM ({_neto_por("COALESCE(usuario,'Sin asignar')", where)})
            WHERE egreso > 0 ORDER BY egreso DESC"""
    with _conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [{"usuario": r["usr"], "total": float(r["egreso"])} for r in rows]


def stats_top_descriptions(fuente=None, usuario=None, mes=None, meses=6, limit=15, moneda='ARS', excluir_especiales=True, categoria=None):
    where, params = _base_where(fuente, usuario, mes, meses if not mes else None, moneda=moneda, excluir_especiales=excluir_especiales, categoria=categoria)
    q = f"""SELECT COALESCE(NULLIF(descripcion_editada,''), descripcion) AS descripcion,
              ROUND(SUM({_NETO_EXPR}),2) AS total,
              COUNT(DISTINCT id) AS cnt
            FROM gastos_lineas {where}
            GROUP BY 1 HAVING total > 0
            ORDER BY total DESC LIMIT {int(limit)}"""
    with _conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [{"descripcion": r["descripcion"], "total": float(r["total"]), "count": r["cnt"]} for r in rows]


def stats_monthly_by_category(fuente=None, usuario=None, meses=6, moneda='ARS', excluir_especiales=True, categoria=None):
    where, params = _base_where(fuente, usuario, meses=meses, moneda=moneda, excluir_especiales=excluir_especiales, categoria=categoria)
    q = f"""SELECT {_mes_sql()} AS mes,
              COALESCE(categoria,'Sin categoría') AS cat,
              ROUND(SUM({_NETO_EXPR}),2) AS total
            FROM gastos_lineas {where}
            GROUP BY mes, cat HAVING total > 0
            ORDER BY mes, total DESC"""
    with _conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [{"mes": r["mes"], "categoria": r["cat"], "total": float(r["total"])} for r in rows]


def ids_de_grafico(fuente=None, usuario=None, mes=None, meses=6, moneda='ARS',
                   excluir_especiales=True, categoria=None, p_cats=None, p_mes=None,
                   p_fuente=None, p_usuario=None, p_desc=None, tipo="egreso") -> list[int]:
    """
    Ids de los movimientos detrás de un punto de un gráfico (clic en una barra o
    porción → Movimientos). Usa el mismo filtro que el gráfico (_base_where) y la
    misma cuenta: los egresos son netos por categoría (_neto_por), así que se
    devuelven todas las líneas de las categorías que quedan en positivo (con sus
    devoluciones, para que la lista sume lo mismo que la barra); para ingresos,
    las que quedan en negativo. `moneda` vacío = pesos y dólares (Presupuesto).
    """
    extra = []
    xp: list = []
    if p_cats:
        extra.append(f"COALESCE(NULLIF(TRIM(categoria),''),'Sin categoría') IN ({','.join('?' * len(p_cats))})")
        xp += list(p_cats)
    if p_mes:
        extra.append(f"{_mes_sql()} = ?"); xp.append(p_mes)
    if p_fuente:
        extra.append("fuente = ?"); xp.append(p_fuente)
    if p_usuario:
        extra.append("COALESCE(usuario,'Sin asignar') = ?"); xp.append(p_usuario)
    if p_desc:
        extra.append("COALESCE(NULLIF(descripcion_editada,''), descripcion) = ?"); xp.append(p_desc)
    # `meses` se respeta aunque haya p_mes: en "mes a mes" el mes más viejo viene
    # cortado por la ventana igual que en el gráfico. meses=0 = sin ventana.
    where, params = _base_where(fuente, usuario, mes, meses if not mes else None,
                                moneda=moneda or None, excluir_especiales=excluir_especiales,
                                categoria=categoria, extra=" AND ".join(extra))
    q = f"""SELECT id, COALESCE(NULLIF(TRIM(categoria),''),'Sin categoría') AS cat_n,
                   CAST(monto AS REAL) AS m, {_NETO_EXPR} AS neto
              FROM gastos_lineas {where}"""
    with _conn() as conn:
        rows = conn.execute(q, params + xp).fetchall()
    neto: dict[str, float] = {}
    for r in rows:
        neto[r["cat_n"]] = neto.get(r["cat_n"], 0) + float(r["neto"] or 0)
    ids = []
    for r in rows:
        n = neto[r["cat_n"]]
        if tipo == "todos":          # gráficos de cantidad: cuentan todas las líneas
            ok = True
        elif tipo == "ingreso":
            ok = n < 0 and float(r["m"]) != 0
        else:
            ok = n > 0 and float(r["neto"] or 0) != 0
        if ok and r["id"] not in ids:
            ids.append(r["id"])
    return ids


# ── Match rules ─────────────────────────────────────────────────────────────────

def apply_match_rules(rules: list[dict]) -> int:
    """
    For each match rule, find transactions matching Lado A (and optionally
    paired with Lado B within the time window) and tag them with the
    specified category.  Manually-categorized rows are never touched.
    Returns the total number of rows updated.
    """
    total = 0
    for rule in rules:
        patron_a  = rule.get("patron_a", "").strip()
        fuente_a  = rule.get("fuente_a", "").strip()
        patron_b  = rule.get("patron_b", "").strip()
        fuente_b  = rule.get("fuente_b", "").strip()
        ventana   = max(0, int(rule.get("ventana_dias", 3)))
        categoria = rule.get("categoria", "Transferencia").strip() or "Transferencia"

        if not patron_a and not fuente_a:
            continue

        # ── Build Side-A query ──────────────────────────────────────────
        q_a = ("SELECT id, fecha FROM gastos "
               "WHERE (categoria_fuente IS NULL OR categoria_fuente != 'manual')")
        p_a: list = []
        if patron_a:
            q_a += " AND UPPER(descripcion) LIKE UPPER(?)"; p_a.append(f"%{patron_a}%")
        if fuente_a:
            q_a += " AND fuente = ?"; p_a.append(fuente_a)

        with _conn() as conn:
            rows_a = conn.execute(q_a, p_a).fetchall()

        ids_to_mark: set[int] = set()

        if patron_b or fuente_b:
            # ── Two-sided: find matching partner in Lado B ──────────────
            q_b = ("SELECT id FROM gastos "
                   "WHERE (categoria_fuente IS NULL OR categoria_fuente != 'manual') "
                   f"AND ABS(julianday(fecha) - julianday(?)) <= {ventana}")
            p_b_base: list = []
            if patron_b:
                q_b += " AND UPPER(descripcion) LIKE UPPER(?)"; p_b_base.append(f"%{patron_b}%")
            if fuente_b:
                q_b += " AND fuente = ?"; p_b_base.append(fuente_b)

            with _conn() as conn:
                for row_a in rows_a:
                    ids_to_mark.add(row_a["id"])
                    p_b = [row_a["fecha"]] + p_b_base
                    for rb in conn.execute(q_b, p_b).fetchall():
                        ids_to_mark.add(rb["id"])
        else:
            ids_to_mark = {r["id"] for r in rows_a}

        if ids_to_mark:
            ph = ",".join("?" * len(ids_to_mark))
            with _conn() as conn:
                conn.execute(
                    f"UPDATE gastos SET categoria=?, categoria_fuente='auto' WHERE id IN ({ph})",
                    [categoria, *ids_to_mark],
                )
            total += len(ids_to_mark)

    return total


def apply_user_rules(reglas: list[dict]) -> int:
    """
    Apply keyword→person rules to all gastos.
    Rules are evaluated in order; the first matching rule wins.
    Returns the number of rows updated.
    """
    import re
    if not reglas:
        return 0
    with _conn() as conn:
        rows = conn.execute("SELECT id, descripcion, fuente FROM gastos").fetchall()

    updates = []
    for row in rows:
        for rule in reglas:
            palabras = rule.get("palabras", [])
            fuentes  = rule.get("fuentes", [])
            if not palabras:
                continue
            if fuentes and row["fuente"] and row["fuente"] not in fuentes:
                continue
            pattern = "(?i)(" + "|".join(r"(?<!\w)" + re.escape(str(p)) + r"(?!\w)" for p in palabras) + ")"
            try:
                if re.search(pattern, row["descripcion"] or ""):
                    usuario = rule.get("usuario", "")
                    if usuario:
                        updates.append((usuario, row["id"]))
                    break
            except re.error:
                continue

    if updates:
        with _conn() as conn:
            conn.executemany("UPDATE gastos SET usuario=? WHERE id=?", updates)
    return len(updates)


def preview_user_rule_matches(
    regla: dict,
    fecha_desde: str,
    fecha_hasta: str,
) -> list[dict]:
    """Return gastos that would match a single user-assignment rule (dry-run)."""
    import re
    palabras     = regla.get("palabras", [])
    usuario_nuevo = regla.get("usuario", "")
    fuentes      = regla.get("fuentes", [])

    if not palabras:
        return []

    pattern = "(?i)(" + "|".join(r"(?<!\w)" + re.escape(str(p)) + r"(?!\w)" for p in palabras) + ")"

    clauses, params = [], []
    if fecha_desde:
        clauses.append("fecha >= ?"); params.append(fecha_desde)
    if fecha_hasta:
        clauses.append("fecha <= ?"); params.append(fecha_hasta)

    sql = "SELECT id, fecha, descripcion, monto, moneda, fuente, usuario FROM gastos"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY fecha DESC"

    with _conn() as conn:
        rows = conn.execute(sql, params).fetchall()

    result = []
    for row in rows:
        row_fuente = row["fuente"] or ""
        if fuentes and row_fuente and row_fuente not in fuentes:
            continue
        try:
            if not re.search(pattern, row["descripcion"] or ""):
                continue
        except re.error:
            continue
        result.append({
            "id":               row["id"],
            "fecha":            str(row["fecha"]),
            "descripcion":      row["descripcion"],
            "monto":            float(row["monto"] or 0),
            "moneda":           row["moneda"],
            "fuente":           row_fuente,
            "categoria_actual": row["usuario"],
            "categoria_nueva":  usuario_nuevo,
        })
    return result


def apply_usuario_to_ids(ids: list, usuario: str) -> int:
    if not ids:
        return 0
    placeholders = ",".join("?" * len(ids))
    with _conn() as conn:
        conn.execute(
            f"UPDATE gastos SET usuario=? WHERE id IN ({placeholders})",
            [usuario, *ids],
        )
    return len(ids)


def apply_rules_to_all(categorize_fn) -> int:
    """
    Apply rule-based categorization to every gasto that was NOT manually
    categorized (categoria_fuente != 'manual').  Rows that match a rule
    get categoria + categoria_fuente='regla'; rows that no longer match
    any rule get both fields cleared (so they don't keep a stale category).
    Returns the number of rows where a rule matched.
    """
    with _conn() as conn:
        rows = conn.execute(
            "SELECT id, descripcion, monto, fuente, categoria_fuente FROM gastos "
            "WHERE categoria_fuente IS NULL OR categoria_fuente NOT IN ('manual', 'auto')"
        ).fetchall()

    updates = []
    matched = 0
    for row in rows:
        cat = categorize_fn(row["descripcion"], monto=float(row["monto"] or 0), fuente=row["fuente"] or "")
        if not cat and row["categoria_fuente"] in ("ia", "historial"):
            continue   # categoría de IA/historial: no la borra que ninguna regla matchee
        updates.append((cat, "regla" if cat else None, row["id"]))
        if cat:
            matched += 1

    if updates:
        with _conn() as conn:
            conn.executemany(
                "UPDATE gastos SET categoria=?, categoria_fuente=? WHERE id=?",
                updates,
            )
    return matched


def apply_rules_to_uncategorized(categorize_fn) -> int:
    """
    Aplica las reglas SOLO a los gastos sin categoría (y no manuales). Barato
    (~0,15s por 500 gastos x 200 reglas vs ~6s de recorrer todo), así que se
    puede correr en cada guardado de reglas. No toca nada ya categorizado.
    """
    with _conn() as conn:
        rows = conn.execute(
            "SELECT id, descripcion, monto, fuente FROM gastos "
            "WHERE (categoria IS NULL OR categoria='') "
            "AND (categoria_fuente IS NULL OR categoria_fuente != 'manual')"
        ).fetchall()
    updates = []
    for row in rows:
        cat = categorize_fn(row["descripcion"] or "", monto=float(row["monto"] or 0),
                            fuente=row["fuente"] or "")
        if cat:
            updates.append((cat, "regla", row["id"]))
    if updates:
        with _conn() as conn:
            conn.executemany("UPDATE gastos SET categoria=?, categoria_fuente=? WHERE id=?", updates)
    return len(updates)


def preview_rule_matches(
    regla: dict,
    fecha_desde: str,
    fecha_hasta: str,
    incluir_manuales: bool,
) -> list[dict]:
    """Return gastos that would match a single rule (dry-run)."""
    import re
    palabras = regla.get("palabras", [])
    patron   = regla.get("patron", "")
    cat_nueva = regla.get("categoria", "")
    fuentes   = regla.get("fuentes", [])
    solo_egresos = regla.get("solo_egresos", False)

    if palabras:
        pattern = "(?i)(" + "|".join(r"(?<!\w)" + re.escape(str(p)) + r"(?!\w)" for p in palabras) + ")"
    elif patron:
        pattern = patron
    else:
        return []

    clauses, params = [], []
    if fecha_desde:
        clauses.append("fecha >= ?"); params.append(fecha_desde)
    if fecha_hasta:
        clauses.append("fecha <= ?"); params.append(fecha_hasta)
    if not incluir_manuales:
        clauses.append("(categoria_fuente IS NULL OR categoria_fuente != 'manual')")

    sql = "SELECT id, fecha, descripcion, monto, moneda, fuente, categoria, categoria_fuente FROM gastos"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY fecha DESC"

    with _conn() as conn:
        rows = conn.execute(sql, params).fetchall()

    result = []
    for row in rows:
        row_fuente = row["fuente"] or ""
        row_monto  = float(row["monto"] or 0)
        if fuentes and row_fuente and row_fuente not in fuentes:
            continue
        if solo_egresos and row_monto <= 0:
            continue
        try:
            if not re.search(pattern, row["descripcion"] or ""):
                continue
        except re.error:
            continue
        result.append({
            "id":                   row["id"],
            "fecha":                str(row["fecha"]),
            "descripcion":          row["descripcion"],
            "monto":                row_monto,
            "moneda":               row["moneda"],
            "fuente":               row_fuente,
            "categoria_actual":     row["categoria"],
            "categoria_fuente_act": row["categoria_fuente"],
            "categoria_nueva":      cat_nueva,
        })
    return result


def apply_categoria_to_ids(ids: list, categoria: str) -> int:
    if not ids:
        return 0
    placeholders = ",".join("?" * len(ids))
    with _conn() as conn:
        conn.execute(
            f"UPDATE gastos SET categoria=?, categoria_fuente='regla' WHERE id IN ({placeholders})",
            [categoria, *ids],
        )
    return len(ids)


# ── Categorias (jerarquía) ────────────────────────────────────────────────────

def _get_categorias_children_map() -> dict[str, list[str]]:
    """Returns {parent_nombre: [child_nombre, ...]} from the categorias table."""
    try:
        with _conn() as conn:
            rows = conn.execute("""
                SELECT c.nombre, p.nombre AS parent_nombre
                FROM categorias c
                JOIN categorias p ON p.id = c.parent
                ORDER BY c.orden, c.nombre
            """).fetchall()
        children: dict[str, list[str]] = {}
        for r in rows:
            children.setdefault(r["parent_nombre"], []).append(r["nombre"])
        return children
    except Exception:
        return {}


def _get_all_descendants(nombre: str, children_map: dict) -> list[str]:
    """BFS over children_map to get all descendants of a category."""
    result: list[str] = []
    queue = list(children_map.get(nombre, []))
    while queue:
        child = queue.pop(0)
        result.append(child)
        queue.extend(children_map.get(child, []))
    return result


def get_categorias_flat() -> list[dict]:
    """All managed categories ordered by orden, with parent_nombre resolved."""
    with _conn() as conn:
        rows = conn.execute("""
            SELECT c.id, c.nombre, c.parent, c.orden, c.especial, c.emoji,
                   p.nombre AS parent_nombre
            FROM categorias c
            LEFT JOIN categorias p ON p.id = c.parent
            ORDER BY c.orden, c.nombre
        """).fetchall()
    return [dict(r) for r in rows]


def save_categorias(items: list[dict]):
    """Full sync of managed categories. Items: [{nombre, parent_nombre, especial, emoji}]."""
    with _conn() as conn:
        # Pass 1: upsert all rows without parent (avoids self-referential FK order issues)
        for i, it in enumerate(items):
            nombre = (it.get("nombre") or "").strip()
            if not nombre:
                continue
            especial = 1 if it.get("especial") else 0
            emoji = (it.get("emoji") or "").strip()[:16] or None
            conn.execute("INSERT OR IGNORE INTO categorias (nombre) VALUES (?)", (nombre,))
            conn.execute(
                "UPDATE categorias SET orden = ?, especial = ?, emoji = ?, parent = NULL WHERE nombre = ?",
                (i, especial, emoji, nombre),
            )
        # Pass 2: set parent references by nombre
        for it in items:
            nombre = (it.get("nombre") or "").strip()
            parent_nombre = (it.get("parent_nombre") or "").strip() or None
            if not nombre or not parent_nombre:
                continue
            conn.execute(
                "UPDATE categorias SET parent = (SELECT id FROM categorias WHERE nombre = ?) "
                "WHERE nombre = ?",
                (parent_nombre, nombre),
            )
        # Delete categories removed from the list
        nombres = [(it.get("nombre") or "").strip() for it in items if (it.get("nombre") or "").strip()]
        if nombres:
            ph = ",".join("?" * len(nombres))
            conn.execute(f"DELETE FROM categorias WHERE nombre NOT IN ({ph})", nombres)
        else:
            conn.execute("DELETE FROM categorias")


def get_categorias_emojis() -> dict:
    """{nombre: emoji} de las categorías que tienen uno elegido."""
    with _conn() as conn:
        rows = conn.execute("SELECT nombre, emoji FROM categorias WHERE emoji IS NOT NULL AND emoji <> ''").fetchall()
    return {r["nombre"]: r["emoji"] for r in rows}


# ── Cuentas ────────────────────────────────────────────────────────────────────

def get_cuentas() -> list[dict]:
    """
    Lista las cuentas con el estado del scraper que las alimenta (si tienen uno).
    Los campos `scraper_*` permiten a la home pintar la barrita de estado del
    último scrape en cada chip (verde=ok, rojo=falló, amarillo=no corrió a horario).
    """
    with _conn() as conn:
        rows = conn.execute(
            "SELECT c.*, "
            "       si.id         AS scraper_estado_inst, "
            "       si.estado     AS scraper_estado, "
            "       si.ultimo_run AS scraper_ultimo_run, "
            "       si.ultimo_ok  AS scraper_ultimo_ok, "
            "       si.schedule   AS scraper_schedule, "
            "       si.enabled    AS scraper_enabled, "
            "       si.error_msg  AS scraper_error_msg "
            "FROM cuentas c "
            # La Tarjeta MP y las Reservas las alimenta el scraper de MP pero no
            # están vinculadas a él (el remap del scheduler les mandaría todos los
            # movimientos de MP): muestran su estado igual.
            "LEFT JOIN scraper_instances si ON si.id = COALESCE(c.scraper_instance_id, "
            "     CASE WHEN c.fuente = 'tarjeta_mp' OR c.fuente LIKE 'mp_reserva_%' THEN "
            "          (SELECT id FROM scraper_instances WHERE banco = 'mercadopago' ORDER BY id LIMIT 1) END) "
            "ORDER BY CASE WHEN c.orden IS NULL THEN 1 ELSE 0 END, c.orden, "
            "         c.activa DESC, c.fuente"
        ).fetchall()
    cuentas = [dict(r) for r in rows]
    for c in cuentas:
        c.pop("consumo_movs", None)   # solo para get_tarjeta_movs
    return cuentas


def set_cuenta_archivada(fuente: str, archivada: bool) -> Optional[dict]:
    """Archiva o desarchiva una cuenta. Al archivar, si ya no queda ninguna cuenta sin archivar
    en su scraper, se pausa (y se anota); al desarchivar se reanuda solo si lo pausó el archivo.
    Devuelve {"scraper": "pausado" | "reanudado" | None} o None si la cuenta no existe."""
    with _conn() as conn:
        row = conn.execute("SELECT scraper_instance_id, COALESCE(archivo_pausa, 0) AS ap FROM cuentas WHERE fuente=?",
                           (fuente,)).fetchone()
        if not row:
            return None
        conn.execute("UPDATE cuentas SET archivada=? WHERE fuente=?", (1 if archivada else 0, fuente))
        inst, scraper = row["scraper_instance_id"], None
        if inst:
            if archivada:
                vivas = conn.execute("SELECT COUNT(*) FROM cuentas WHERE scraper_instance_id=? AND COALESCE(archivada,0)=0",
                                     (inst,)).fetchone()[0]
                si = conn.execute("SELECT enabled FROM scraper_instances WHERE id=?", (inst,)).fetchone()
                if vivas == 0 and si and si["enabled"]:
                    conn.execute("UPDATE scraper_instances SET enabled=0 WHERE id=?", (inst,))
                    conn.execute("UPDATE cuentas SET archivo_pausa=1 WHERE scraper_instance_id=?", (inst,))
                    scraper = "pausado"
            elif row["ap"]:
                conn.execute("UPDATE scraper_instances SET enabled=1 WHERE id=?", (inst,))
                conn.execute("UPDATE cuentas SET archivo_pausa=0 WHERE scraper_instance_id=?", (inst,))
                scraper = "reanudado"
    return {"scraper": scraper}


def _next_orden(conn) -> int:
    """Devuelve el siguiente `orden` libre (para cuentas nuevas: van al final)."""
    row = conn.execute("SELECT MAX(orden) AS m FROM cuentas").fetchone()
    return (row["m"] + 1) if row and row["m"] is not None else 0


def reorder_cuentas(fuentes: list[str]) -> None:
    """
    Reasigna el `orden` de las cuentas según la lista `fuentes` (de primera a
    última).  Las fuentes no incluidas conservan su orden relativo, después de
    las listadas.
    """
    with _conn() as conn:
        existentes = {
            r[0] for r in conn.execute("SELECT fuente FROM cuentas").fetchall()
        }
        i = 0
        for f in fuentes:
            if f in existentes:
                conn.execute("UPDATE cuentas SET orden=? WHERE fuente=?", (i, f))
                i += 1
        # Resto (no listadas) detrás, en su orden previo
        restantes = conn.execute(
            "SELECT fuente FROM cuentas WHERE fuente NOT IN ({}) "
            "ORDER BY CASE WHEN orden IS NULL THEN 1 ELSE 0 END, orden, fuente".format(
                ",".join("?" * len(fuentes))
            ),
            list(fuentes),
        ).fetchall() if fuentes else conn.execute(
            "SELECT fuente FROM cuentas ORDER BY orden, fuente"
        ).fetchall()
        for r in restantes:
            conn.execute("UPDATE cuentas SET orden=? WHERE fuente=?", (i, r[0]))
            i += 1


def adjust_cuenta_saldo(fuente: str, delta: float, moneda: str = "ARS") -> None:
    """Suma delta al saldo de la cuenta (sólo si auto_saldo=1).

    Usado cuando el scraper no obtiene saldo de la API: aplica el neto
    de los movimientos nuevos para mantener el saldo aproximado.
    """
    if not delta:
        return
    field = "saldo_usd" if moneda == "USD" else "saldo"
    with _conn() as conn:
        conn.execute(
            f"UPDATE cuentas SET {field}={field}+?, fecha_actualizacion=date('now') "
            "WHERE fuente=? AND auto_saldo=1",
            (round(delta, 2), fuente),
        )


def get_cuenta_saldo(fuente: str, moneda: str = "ARS") -> Optional[float]:
    """Devuelve el saldo actual de la cuenta (None si no existe o auto_saldo=0)."""
    field = "saldo_usd" if moneda == "USD" else "saldo"
    try:
        with _conn() as conn:
            row = conn.execute(
                f"SELECT {field} FROM cuentas WHERE fuente=? AND auto_saldo=1",
                (fuente,),
            ).fetchone()
        return float(row[field]) if row and row[field] is not None else None
    except Exception:
        return None


def upsert_cuenta_saldo(fuente: str, saldo: float, moneda: str = "ARS", fecha: str = None):
    from datetime import date
    fecha = fecha or str(date.today())
    # Update the right field based on the currency of this balance reading
    field = "saldo_usd" if moneda == "USD" else "saldo"
    with _conn() as conn:
        conn.execute(
            f"UPDATE cuentas SET {field}=?, fecha_actualizacion=? WHERE fuente=? AND auto_saldo=1",
            (saldo, fecha, fuente),
        )


def set_tarjeta_consumo(fuente: str, ars: float, usd: float, fecha: str = None,
                        movs: list = None) -> None:
    """Guarda el consumo del período abierto de una tarjeta de crédito.

    Para las cuentas `cuenta_tipo='credit_card'` reutilizamos las columnas
    `saldo`/`saldo_usd` como "consumo acumulado scrappeado del período en curso"
    (suma de egresos del último snapshot del scraper). A diferencia de
    `upsert_cuenta_saldo`/`adjust_cuenta_saldo`, NO exige `auto_saldo=1`: las
    tarjetas vienen con `auto_saldo=0` y aún así queremos pisar su consumo.
    El guard por `cuenta_tipo='credit_card'` evita tocar cuentas bancarias.
    """
    import json
    from datetime import date
    fecha = fecha or str(date.today())
    # movs: [[fecha, monto, moneda, descripcion]]. Sin lista se borra la anterior,
    # para no mostrar movimientos que no corresponden al total nuevo.
    detalle = None if movs is None else json.dumps(movs, ensure_ascii=False)
    with _conn() as conn:
        conn.execute(
            "UPDATE cuentas SET saldo=?, saldo_usd=?, fecha_actualizacion=?, consumo_movs=? "
            "WHERE fuente=? AND cuenta_tipo='credit_card'",
            (round(ars, 2), round(usd, 2), fecha, detalle, fuente),
        )


def get_tarjeta_movs(fuente: str, moneda: str = None, resumen: int = None) -> dict:
    """
    Ids de los movimientos que forman un monto de la tarjeta: el de un resumen
    importado (`resumen` = import_id) o el consumo del período abierto.
    Devuelve {"ids": [...], "faltan": n}; ids=None si todavía no hay detalle del
    consumo (lo guarda la próxima corrida del scraper).
    """
    import json
    from datetime import date
    with _conn() as conn:
        if resumen is not None:
            # Mismas filas que el neto del resumen (sin las devoluciones RG 5617).
            rows = conn.execute(
                "SELECT id FROM gastos WHERE import_id=? AND fuente=? AND (? IS NULL OR moneda=?) "
                "AND NOT (UPPER(descripcion) LIKE '%5617%' AND CAST(monto AS REAL) < 0)",
                (resumen, fuente, moneda, moneda)).fetchall()
            return {"ids": [r["id"] for r in rows], "faltan": 0}
        cta = conn.execute("SELECT consumo_movs FROM cuentas WHERE fuente=?", (fuente,)).fetchone()
        if not cta or cta["consumo_movs"] is None:
            return {"ids": None, "faltan": 0}
        movs = [m for m in json.loads(cta["consumo_movs"]) if not moneda or m[2] == moneda]
        libres = [dict(r) for r in conn.execute(
            "SELECT id, fecha, monto, moneda, descripcion, import_id FROM gastos WHERE fuente=?",
            (fuente,))]

    def _dias(a, b):
        try:
            return abs((date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days)
        except ValueError:
            return 9999

    def _desc(t):
        return " ".join((t or "").upper().split())

    ids, faltan = [], 0
    # Primero las coincidencias exactas de todos, para que una aproximada no se las quite.
    pendientes = list(movs)
    for tolerancia in (0, 7):
        resto = []
        for fecha, monto, mon, desc in pendientes:
            cand = [g for g in libres
                    if g["moneda"] == mon and abs(float(g["monto"]) - monto) < 0.005
                    and (_dias(g["fecha"], fecha) <= tolerancia
                         or (tolerancia and not g["import_id"] and _desc(g["descripcion"]) == _desc(desc)))]
            if not cand:
                resto.append((fecha, monto, mon, desc))
                continue
            g = min(cand, key=lambda g: (bool(g["import_id"]), _desc(g["descripcion"]) != _desc(desc),
                                         _dias(g["fecha"], fecha)))
            libres.remove(g)
            ids.append(g["id"])
        pendientes = resto
    faltan = len(pendientes)
    return {"ids": ids, "faltan": faltan}


def get_credit_card_fuentes() -> set:
    """Devuelve el conjunto de `fuente` cuyo `cuenta_tipo='credit_card'`.

    Incluye tanto las canónicas (_CC_FUENTES) como cualquier fuente custom que
    el usuario haya marcado como tarjeta. El scheduler lo usa para decidir si a
    una fuente emitida le aplica el cálculo de consumo (en vez del delta de saldo).
    """
    with _conn() as conn:
        rows = conn.execute(
            "SELECT fuente FROM cuentas WHERE cuenta_tipo='credit_card'"
        ).fetchall()
    return {r["fuente"] for r in rows}


def update_cuenta(fuente: str, saldo: float, saldo_usd: float, moneda: str,
                  activa: int, auto_saldo: int, cuenta_tipo: str = "bank",
                  color: str = None, short_name: str = None):
    if cuenta_tipo not in ("bank", "credit_card"):
        cuenta_tipo = "bank"
    with _conn() as conn:
        conn.execute(
            "UPDATE cuentas SET saldo=?, saldo_usd=?, moneda=?, activa=?, auto_saldo=?, cuenta_tipo=?, color=?, short_name=? WHERE fuente=?",
            (saldo, saldo_usd, moneda, activa, auto_saldo, cuenta_tipo, color or None, short_name or None, fuente),
        )


def rename_cuenta(fuente: str, nombre: str) -> None:
    with _conn() as conn:
        conn.execute("UPDATE cuentas SET nombre=? WHERE fuente=?", (nombre.strip(), fuente))


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower().strip()).strip("_")
    return f"manual_{slug}" if slug else "manual_cuenta"


def create_cuenta_manual(nombre: str, moneda: str = "ARS") -> dict:
    """Create a new manual account. Returns the created row as dict."""
    base = _slugify(nombre)
    with _conn() as conn:
        fuente = base
        i = 2
        while conn.execute("SELECT 1 FROM cuentas WHERE fuente=?", (fuente,)).fetchone():
            fuente = f"{base}_{i}"; i += 1
        conn.execute(
            "INSERT INTO cuentas (fuente,nombre,saldo,saldo_usd,moneda,activa,auto_saldo,tipo,orden) "
            "VALUES (?,?,0,0,?,1,0,'manual',?)",
            (fuente, nombre, moneda, _next_orden(conn)),
        )
    return {"fuente": fuente, "nombre": nombre, "saldo": 0.0, "saldo_usd": 0.0,
            "moneda": moneda, "activa": 1, "auto_saldo": 0, "tipo": "manual",
            "fecha_actualizacion": None}


def ensure_cuenta_tarjeta_mp(fuente: str, nombre: str) -> bool:
    """
    Crea la cuenta de la Tarjeta Mercado Pago si no existe (tarjeta de crédito,
    visible en Hoy). SIN scraper_instance_id a propósito: la instancia de MP es
    single-product y el remap del scheduler mandaría todos sus movimientos a la
    primera cuenta mapeada. Devuelve True si la creó.
    """
    with _conn() as conn:
        if conn.execute("SELECT 1 FROM cuentas WHERE fuente=?", (fuente,)).fetchone():
            return False
        conn.execute(
            "INSERT INTO cuentas (fuente,nombre,saldo,saldo_usd,moneda,fecha_actualizacion,"
            " activa,auto_saldo,tipo,cuenta_tipo,orden) "
            "VALUES (?,?,0,0,'ARS',date('now'),1,0,'auto','credit_card',?)",
            (fuente, nombre, _next_orden(conn)),
        )
    return True


def sync_pagos_tarjeta_mp(fuente_tarjeta: str = "tarjeta_mp", log_fn=None) -> int:
    """
    Pagos del resumen de la Tarjeta Mercado Pago. MP no los informa como pagos:
    llegan sólo por el reporte de liquidaciones, como un débito sin descripción
    («Egreso») en la cuenta MercadoPago. Un «Egreso» es el pago de la tarjeta si
    su monto es exactamente lo adeudado a esa fecha: la suma de las cuotas hasta
    algún día anterior al pago (el cierre) menos lo ya pagado. No necesita saber
    el día de cierre.

    Al detectarlo: el egreso pasa a «Pago Tarjeta MP» / Pago de Tarjeta, se crea
    la acreditación en la cuenta de la tarjeta y quedan vinculados (como los pagos
    de BBVA o Amex). Idempotente: un egreso ya vinculado no se vuelve a tocar.
    Devuelve cuántos pagos marcó.
    """
    from itertools import groupby
    with _conn() as conn:
        if not conn.execute("SELECT 1 FROM cuentas WHERE fuente=?", (fuente_tarjeta,)).fetchone():
            return 0
        cuotas = conn.execute(
            "SELECT fecha, CAST(monto AS REAL) m FROM gastos WHERE fuente=? AND moneda='ARS' "
            "AND CAST(monto AS REAL) > 0 ORDER BY fecha", (fuente_tarjeta,)).fetchall()
        pagos = [(r["fecha"], -float(r["m"])) for r in conn.execute(
            "SELECT fecha, CAST(monto AS REAL) m FROM gastos WHERE fuente=? AND moneda='ARS' "
            "AND CAST(monto AS REAL) < 0", (fuente_tarjeta,))]
        if not cuotas:
            return 0
        _vinc = "SELECT id_out FROM transfer_pairs UNION SELECT id_in FROM transfer_pairs"
        cands = conn.execute(
            f"SELECT id, fecha, CAST(monto AS REAL) m, usuario, descripcion_editada FROM gastos "
            f"WHERE fuente='mercadopago' AND descripcion='Egreso' AND moneda='ARS' "
            f"AND CAST(monto AS REAL) > 0 AND fecha > ? AND id NOT IN ({_vinc}) "
            f"ORDER BY fecha, id", (cuotas[0]["fecha"],)).fetchall()
        nombre = (conn.execute("SELECT nombre FROM cuentas WHERE fuente=?", (fuente_tarjeta,))
                  .fetchone()["nombre"] or fuente_tarjeta)
    # Acumulado de cuotas al final de cada día con compras.
    acum, tot = [], 0.0
    for f, grupo in groupby(cuotas, key=lambda r: str(r["fecha"])[:10]):
        tot += sum(float(r["m"]) for r in grupo)
        acum.append((f, round(tot, 2)))
    marcados = 0
    for c in cands:
        fecha = str(c["fecha"])[:10]
        pagado = sum(m for f, m in pagos if str(f)[:10] < fecha)
        monto = round(float(c["m"]), 2)
        corte = next((f for f, a in acum if f < fecha and abs(a - pagado - monto) < 0.015), None)
        if not corte:
            continue
        nuevo = insert_movimiento_manual(fuente_tarjeta, fecha, "Pago desde MercadoPago",
                                         -monto, "ARS", "Pago de Tarjeta", c["usuario"])
        with _conn() as conn:
            conn.execute(
                "UPDATE gastos SET descripcion = CASE WHEN descripcion_editada IS NULL "
                "THEN ? ELSE descripcion END WHERE id=?", (f"Pago {nombre}", c["id"]))
        mark_transfers([(int(c["id"]), nuevo)], "Pago de Tarjeta")
        pagos.append((fecha, monto))
        marcados += 1
        if log_fn:
            log_fn(f"{nombre}: el egreso del {fecha} por ${monto:,.2f} es el pago del resumen "
                   f"(compras hasta el {corte}) → marcado como Pago de Tarjeta")
    return marcados


def sync_reservas_mp(inserted: list, log_fn=None) -> None:
    """
    Cuentas de las Reservas de MercadoPago («Reserva Guita», …), una por
    reserva_id que traen los movimientos (raw_data.reserva_id/_nombre/_dir).

    · Reserva nueva → se crea la cuenta (auto_saldo=1, oculta en Hoy: activa=0)
      con saldo = neto de todos sus movimientos ya guardados (hacia suma,
      desde resta). Es un punto de partida: no conoce lo que había antes del
      primer movimiento importado ni los rendimientos; se corrige con ✎ Editar
      saldo.
    · Reserva existente → se aplica el neto de los movimientos insertados en
      este run (los únicos que todavía no cuentan en su saldo).
    · Reserva vaciada → si un retiro deja el saldo en 0 o menos, la Reserva se
      vació (al borrarla, MP devuelve todo con un «desde Reserva»): saldo a 0 y
      cuenta inactivada (activa=0, sale de Hoy). Puede quedar negativo porque
      los rendimientos no se ven. MP no tiene API que liste las Reservas, así
      que vaciada es la única señal de que ya no está.

    Convención de monto (gastos): hacia Reserva = egreso de la cuenta (+) =
    ingreso a la Reserva, así que el saldo de la Reserva suma `monto`.
    """
    def _log(msg):
        if log_fn:
            log_fn(msg)

    def _info(raw):
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except Exception:
                return None
        raw = raw or {}
        rid = raw.get("reserva_id")
        return (rid, raw.get("reserva_nombre") or "") if rid else None

    with _conn() as conn:
        rows = conn.execute(
            "SELECT monto, raw_data FROM movimientos_raw "
            "WHERE fuente='mercadopago' AND raw_data LIKE '%\"reserva_id\"%' "
            "AND estado IN ('new','imported','matched','ignored')"
        ).fetchall()
        historial: dict = {}
        nombres: dict = {}
        for r in rows:
            inf = _info(r["raw_data"])
            if not inf:
                continue
            rid, nombre = inf
            historial[rid] = historial.get(rid, 0.0) + float(r["monto"])
            if nombre:
                nombres[rid] = nombre

        nuevos_run: dict = {}
        for d in inserted or []:
            inf = _info(d.get("raw_data"))
            if inf:
                nuevos_run[inf[0]] = nuevos_run.get(inf[0], 0.0) + float(d["monto"])

        for rid, neto in historial.items():
            fuente = f"mp_reserva_{rid.replace('-', '')[:8]}"
            nombre = f"Reserva {nombres.get(rid) or rid[:8]}"
            existe = conn.execute(
                "SELECT auto_saldo FROM cuentas WHERE fuente=?", (fuente,)
            ).fetchone()
            if not existe:
                inicial = max(round(neto, 2), 0.0)
                conn.execute(
                    "INSERT INTO cuentas (fuente,nombre,saldo,saldo_usd,moneda,"
                    " fecha_actualizacion,activa,auto_saldo,tipo,cuenta_tipo,orden,punta_palabras) "
                    "VALUES (?,?,?,0,'ARS',date('now'),0,1,'auto','bank',?,?)",
                    (fuente, nombre, inicial, _next_orden(conn), nombre),   # sus transferencias se emparejan por el nombre
                )
                _log(f"Reserva: cuenta «{nombre}» creada (oculta en Hoy) con saldo "
                     f"inicial ${inicial:,.2f} (neto de sus movimientos; ajustalo con ✎ si hace falta)")
            elif rid in nuevos_run and existe["auto_saldo"]:
                delta = round(nuevos_run[rid], 2)
                conn.execute(
                    "UPDATE cuentas SET saldo=saldo+?, fecha_actualizacion=date('now') "
                    "WHERE fuente=?", (delta, fuente),
                )
                _log(f"Reserva: «{nombre}» {'+' if delta >= 0 else '-'}${abs(delta):,.2f}")
                # Un retiro que la deja en 0 o menos = Reserva vaciada/borrada.
                saldo = conn.execute(
                    "SELECT saldo FROM cuentas WHERE fuente=?", (fuente,)
                ).fetchone()["saldo"]
                if delta < 0 and float(saldo) <= 0:
                    conn.execute(
                        "UPDATE cuentas SET saldo=0, activa=0 WHERE fuente=?", (fuente,)
                    )
                    _log(f"Reserva: «{nombre}» quedó vacía (${float(saldo):,.2f} estimado) "
                         f"— saldo en 0 y cuenta inactivada")


def create_cuenta_auto(nombre: str, moneda: str = "ARS",
                       scraper_instance_id: Optional[int] = None,
                       scraper_product_key: Optional[str] = None) -> dict:
    """
    Crea una cuenta auto-fed con slug derivado del nombre.  Opcionalmente la
    linkea a una scraper_instance (con product_key).  Usado por el wizard de
    "Nueva cuenta auto" en la tab Cuentas (v0.4.1+).
    """
    base = _slugify(nombre)
    with _conn() as conn:
        fuente = base
        i = 2
        while conn.execute("SELECT 1 FROM cuentas WHERE fuente=?", (fuente,)).fetchone():
            fuente = f"{base}_{i}"; i += 1
        conn.execute(
            "INSERT INTO cuentas "
            "(fuente,nombre,saldo,saldo_usd,moneda,activa,auto_saldo,tipo,"
            " scraper_instance_id,scraper_product_key,orden) "
            "VALUES (?,?,0,0,?,1,1,'auto',?,?,?)",
            (fuente, nombre, moneda, scraper_instance_id, scraper_product_key,
             _next_orden(conn)),
        )
    return {
        "fuente": fuente, "nombre": nombre,
        "saldo": 0.0, "saldo_usd": 0.0,
        "moneda": moneda, "activa": 1, "auto_saldo": 1, "tipo": "auto",
        "scraper_instance_id": scraper_instance_id,
        "scraper_product_key": scraper_product_key,
        "fecha_actualizacion": None,
    }


def split_iol_multi_to_ars(instance_id: int) -> None:
    """
    Convierte la cuenta MULTI de una instancia IOL en una cuenta ARS pura.

    Se invoca al crear la cuenta USD de InvertirOnline: la cuenta preexistente
    (que mostraba ARS+USD en un solo chip) pasa a moneda='ARS' con
    product_key='ARS', y se limpia su `saldo_usd` (ese saldo ahora vive en la
    cuenta USD nueva y lo escribirá el próximo run del scraper).
    """
    with _conn() as conn:
        conn.execute(
            "UPDATE cuentas "
            "SET moneda='ARS', scraper_product_key='ARS', saldo_usd=0 "
            "WHERE scraper_instance_id=? AND moneda='MULTI'",
            (instance_id,),
        )


def delete_cuenta_manual(fuente: str) -> bool:
    with _conn() as conn:
        row = conn.execute("SELECT tipo FROM cuentas WHERE fuente=?", (fuente,)).fetchone()
        if not row or row["tipo"] != "manual":
            return False
        puntas = _borrar_puntas_creadas_de(conn, "fuente = ?", (fuente,))
        conn.execute("DELETE FROM gastos  WHERE fuente=?", (fuente,))
        conn.execute("DELETE FROM cuentas WHERE fuente=?", (fuente,))
    for f in puntas:
        recalc_cuenta_saldo(f)
    return True


def delete_cuenta_any(fuente: str, delete_gastos: bool = True) -> dict:
    """
    Borra cualquier cuenta (manual o auto), opcionalmente con sus gastos.
    Devuelve {'deleted': bool, 'gastos_deleted': int, 'tipo': str}.
    Para cuentas auto linkeadas a una scraper_instance, se desconecta el link
    pero la instancia NO se borra (otras cuentas podrían usarla).
    """
    with _conn() as conn:
        row = conn.execute(
            "SELECT tipo, scraper_instance_id FROM cuentas WHERE fuente=?",
            (fuente,),
        ).fetchone()
        if not row:
            return {"deleted": False, "gastos_deleted": 0, "tipo": None}

        gastos_count = 0
        puntas = set()
        if delete_gastos:
            puntas = _borrar_puntas_creadas_de(conn, "fuente = ?", (fuente,))
            cur = conn.execute("DELETE FROM gastos WHERE fuente=?", (fuente,))
            gastos_count = cur.rowcount
            # También las filas en movimientos_raw (importadas por el scraper)
            conn.execute("DELETE FROM movimientos_raw WHERE fuente=?", (fuente,))

        conn.execute("DELETE FROM cuentas WHERE fuente=?", (fuente,))
    for f in puntas:
        recalc_cuenta_saldo(f)
    return {"deleted": True, "gastos_deleted": gastos_count, "tipo": row["tipo"]}


def count_gastos_cuenta(fuente: str) -> int:
    """Cantidad de gastos asociados a una cuenta (para confirmaciones de delete)."""
    with _conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM gastos WHERE fuente=?", (fuente,)
        ).fetchone()
    return int(row["n"] or 0)


def update_cuenta_parser(fuente: str, parser_type: Optional[str]) -> bool:
    """Asigna/desasigna el `parser_type` de una cuenta."""
    with _conn() as conn:
        cur = conn.execute(
            "UPDATE cuentas SET parser_type=? WHERE fuente=?",
            (parser_type or None, fuente),
        )
        return cur.rowcount > 0


def recalc_cuenta_saldo(fuente: str):
    """Recompute saldo for a manual account from the sum of its movements.

    positive monto = egreso.
    Balance = income - expenses = -SUM(monto).
    """
    with _conn() as conn:
        cuenta = conn.execute("SELECT moneda FROM cuentas WHERE fuente=?", (fuente,)).fetchone()
        if not cuenta:
            return
        moneda = cuenta["moneda"] or "ARS"
        row = conn.execute(
            "SELECT ROUND(SUM(CAST(monto AS REAL)),2) AS t FROM gastos WHERE fuente=?",
            (fuente,),
        ).fetchone()
        total = -float(row["t"] or 0)  # negate: income adds to balance, expense subtracts
        field = "saldo_usd" if moneda == "USD" else "saldo"
        conn.execute(
            f"UPDATE cuentas SET {field}=?, fecha_actualizacion=date('now') "
            "WHERE fuente=? AND tipo='manual'",
            (total, fuente),
        )


def get_movimientos_cuenta(fuente: str) -> list[dict]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM gastos WHERE fuente=? ORDER BY fecha DESC, id DESC",
            (fuente,),
        ).fetchall()
    return [dict(r) for r in rows]


def set_categoria_si_vacia(gasto_id: int, categoria: str, categoria_fuente: str):
    """Categoría automática, sin pisar una que ya se haya puesto."""
    with _conn() as conn:
        conn.execute(
            "UPDATE gastos SET categoria = ?, categoria_fuente = ? "
            "WHERE id = ? AND (categoria IS NULL OR categoria = '')",
            (categoria, categoria_fuente, gasto_id),
        )


def alta_previa(clave: str) -> Optional[int]:
    with _conn() as conn:
        row = conn.execute("SELECT gasto_id FROM altas WHERE clave=?", (clave,)).fetchone()
    return row[0] if row else None


def update_monto_manual(gasto_id: int, monto: float) -> Optional[str]:
    """Cambia el monto (con signo) de un movimiento cargado a mano. Devuelve por qué
    no se puede, o None si se cambió."""
    with _conn() as conn:
        g = conn.execute("SELECT fuente, archivo_origen, tipo_mov FROM gastos WHERE id=?",
                         (gasto_id,)).fetchone()
        if not g or g["archivo_origen"] != "manual":
            return "Solo se puede cambiar el monto de lo cargado a mano."
        if g["tipo_mov"] or conn.execute("SELECT 1 FROM transfer_pairs WHERE id_out=? OR id_in=?",
                                         (gasto_id, gasto_id)).fetchone():
            return "Es parte de una transferencia o un pago: desvinculalo primero."
        if conn.execute("SELECT 1 FROM gasto_partes WHERE gasto_id=?", (gasto_id,)).fetchone():
            return "Está dividido en partes: quitá la división primero."
        conn.execute("UPDATE gastos SET monto=? WHERE id=?", (str(monto), gasto_id))
    recalc_cuenta_saldo(g["fuente"])
    return None


def insert_movimiento_manual(
    fuente: str, fecha: str, descripcion: str,
    monto: float, moneda: str, categoria: str = None, usuario: str = None,
    categoria_fuente: str = "manual", clave: Optional[str] = None,
) -> int:
    with _conn() as conn:
        conn.execute(
            "INSERT INTO gastos "
            "(fecha,descripcion,monto,moneda,fuente,categoria,categoria_fuente,archivo_origen,usuario) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (fecha, descripcion.strip(), str(monto), moneda, fuente,
             categoria or None, categoria_fuente if categoria else None, "manual", usuario or None),
        )
        new_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        if clave:
            conn.execute("INSERT INTO altas (clave, gasto_id) VALUES (?,?)", (clave, new_id))
    recalc_cuenta_saldo(fuente)
    return new_id


def delete_movimiento_manual(gasto_id: int, fuente: str) -> bool:
    with _conn() as conn:
        puntas = _borrar_puntas_creadas_de(conn, "id = ? AND fuente = ?", (gasto_id, fuente))
        conn.execute("DELETE FROM gastos WHERE id=? AND fuente=?", (gasto_id, fuente))
        changed = bool(conn.execute("SELECT changes()").fetchone()[0])
        if changed:
            # Actualizar el movimiento_raw vinculado según su origen:
            # - /quick (manual_quick): borrar completamente (no hay razón para guardar sentinel)
            # - scraper: marcar 'ignored' para que no reimporte en el próximo run
            raw_row = conn.execute(
                "SELECT id, raw_data FROM movimientos_raw WHERE gasto_id=?", (gasto_id,)
            ).fetchone()
            if raw_row:
                import json as _json
                is_manual_quick = False
                try:
                    rd = _json.loads(raw_row["raw_data"]) if raw_row["raw_data"] else {}
                    is_manual_quick = bool(rd.get("manual_quick"))
                except Exception:
                    pass
                if is_manual_quick:
                    conn.execute("DELETE FROM movimientos_raw WHERE id=?", (raw_row["id"],))
                else:
                    conn.execute(
                        "UPDATE movimientos_raw SET estado='ignored', gasto_id=NULL WHERE id=?",
                        (raw_row["id"],),
                    )
    if changed:
        for f in puntas | {fuente}:
            recalc_cuenta_saldo(f)
    return changed


# ── Presupuestos ───────────────────────────────────────────────────────────────

def _current_month() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y-%m")


def _resolve_presup_rows(conn, table: str, key_col: str, mes: str | None,
                         strict_before: bool = False) -> dict[str, dict]:
    """Presupuesto effective-dated: devuelve {clave: {monto_mensual, moneda}}
    vigente en `mes`. Por clave, toma la fila con el mayor desde_mes <= mes
    (o < mes si strict_before). Las bajas (monto_mensual IS NULL, tombstone) se
    excluyen del resultado. mes=None → la última vigencia por clave (el "default").
    En la de categorías devuelve además `periodo` ('mensual' | 'anual').
    `table`/`key_col` son constantes internas (no input de usuario)."""
    extra = ", v.periodo AS pe" if table == "presupuesto_vigencia" else ""
    if mes:
        op = "<" if strict_before else "<="
        q = f"""
            SELECT v.{key_col} AS k, v.monto_mensual AS m, v.moneda AS mo{extra}
            FROM {table} v
            WHERE v.desde_mes {op} ?
              AND v.desde_mes = (
                  SELECT MAX(v2.desde_mes) FROM {table} v2
                  WHERE v2.{key_col} = v.{key_col} AND v2.desde_mes {op} ?
              )
        """
        rows = conn.execute(q, (mes, mes)).fetchall()
    else:
        q = f"""
            SELECT v.{key_col} AS k, v.monto_mensual AS m, v.moneda AS mo{extra}
            FROM {table} v
            WHERE v.desde_mes = (
                SELECT MAX(v2.desde_mes) FROM {table} v2
                WHERE v2.{key_col} = v.{key_col}
            )
        """
        rows = conn.execute(q).fetchall()
    out: dict[str, dict] = {}
    for r in rows:
        if r["m"] is None:          # tombstone → sin presupuesto desde ese mes
            continue
        out[r["k"]] = {"monto_mensual": float(r["m"]), "moneda": (r["mo"] or "ARS")}
        if extra:
            out[r["k"]]["periodo"] = r["pe"] or "mensual"
    return out


def _save_presup_vigencia(conn, table: str, key_col: str, incoming: dict, mes: str):
    """Guarda `incoming` ({clave: (monto, moneda)}; en categorías, además el
    período) como vigencia en `mes`,
    delta-aware: sólo persiste una fila cuando el valor difiere del heredado
    (desde_mes < mes); si iguala al heredado, borra la fila redundante. Las claves
    que estaban vigentes en `mes` y ya no vienen en `incoming` se dan de baja con
    un tombstone (monto NULL) desde `mes` en adelante, preservando la historia."""
    prior = _resolve_presup_rows(conn, table, key_col, mes, strict_before=True)
    shown = _resolve_presup_rows(conn, table, key_col, mes)  # lo que el usuario veía en M
    anual_col = table == "presupuesto_vigencia"
    for k, valores in incoming.items():
        monto, moneda = valores[0], valores[1]
        periodo = valores[2] if anual_col else None
        inh = prior.get(k)
        if (inh is not None and abs(inh["monto_mensual"] - monto) < 1e-9 and inh["moneda"] == moneda
                and inh.get("periodo") == periodo):
            conn.execute(f"DELETE FROM {table} WHERE {key_col}=? AND desde_mes=?", (k, mes))
            continue
        conn.execute(
            f"""INSERT INTO {table} ({key_col}, desde_mes, monto_mensual, moneda)
                VALUES (?,?,?,?)
                ON CONFLICT({key_col}, desde_mes)
                DO UPDATE SET monto_mensual=excluded.monto_mensual, moneda=excluded.moneda""",
            (k, mes, monto, moneda),
        )
        if anual_col:
            conn.execute(f"UPDATE {table} SET periodo=? WHERE {key_col}=? AND desde_mes=?",
                         (periodo, k, mes))
    for k in shown:
        if k in incoming:
            continue
        if k in prior:              # heredaba un valor de antes de M → tombstone en M
            conn.execute(
                f"""INSERT INTO {table} ({key_col}, desde_mes, monto_mensual, moneda)
                    VALUES (?,?,NULL,'ARS')
                    ON CONFLICT({key_col}, desde_mes) DO UPDATE SET monto_mensual=NULL""",
                (k, mes),
            )
        else:                        # sólo existía desde M → borrar la fila de M
            conn.execute(f"DELETE FROM {table} WHERE {key_col}=? AND desde_mes=?", (k, mes))


def get_presupuestos(mes: str | None = None) -> list[dict]:
    with _conn() as conn:
        m = _resolve_presup_rows(conn, "presupuesto_vigencia", "categoria", mes)
    return [{"categoria": k, "monto_mensual": v["monto_mensual"], "moneda": v["moneda"],
             "periodo": v["periodo"]}
            for k, v in sorted(m.items())]


def save_presupuestos(items: list[dict], mes: str | None = None):
    mes = mes or _current_month()
    incoming: dict[str, tuple] = {}
    for it in items:
        cat = it.get("categoria")
        if not cat:
            continue
        periodo = "anual" if it.get("periodo") == "anual" else "mensual"
        incoming[cat] = (float(it.get("monto_mensual") or 0), it.get("moneda") or "ARS", periodo)
    with _conn() as conn:
        _save_presup_vigencia(conn, "presupuesto_vigencia", "categoria", incoming, mes)


def completar_tc_usd(tipo: str | None = None) -> dict:
    """
    A los gastos en dólares SIN dólar guardado (`tc_ars`) les guarda el de su
    fecha, del tipo elegido en Config (o `tipo`), y marca el tipo en `tc_tipo`.
    Si después cambia el tipo, los que completó la app se recalculan. Los que
    vinieron con su dólar del resumen (`tc_tipo` NULL) no se tocan: prevalece.
    La red se consulta fuera del lock de la base.
    Devuelve {"actualizados", "sin_dato", "tipo"}.
    """
    from tc import tc_de_fecha, tipo_configurado
    tipo = tipo or tipo_configurado()
    with _conn() as conn:
        rows = conn.execute(
            "SELECT id, substr(fecha,1,10) AS f FROM gastos "
            "WHERE moneda='USD' AND fecha IS NOT NULL "
            "  AND (tc_ars IS NULL OR (tc_tipo IS NOT NULL AND tc_tipo != ?))", (tipo,)
        ).fetchall()
    if not rows:
        return {"actualizados": 0, "sin_dato": 0, "tipo": tipo}
    por_fecha: dict[str, float | None] = {}
    upd = []
    for r in rows:
        f = r["f"]
        if f not in por_fecha:
            por_fecha[f] = tc_de_fecha(f, tipo)
        if por_fecha[f]:
            upd.append((por_fecha[f], tipo, r["id"]))
    if upd:
        with _conn() as conn:
            conn.executemany("UPDATE gastos SET tc_ars=?, tc_tipo=? WHERE id=?", upd)
    return {"actualizados": len(upd), "sin_dato": len(rows) - len(upd), "tipo": tipo}


def ingresos_periodo(mes: str, categorias: list[str], tc_actual: float | None = None) -> float:
    """
    Ingresos del período `mes` (respeta el ciclo de cobro, como el presupuesto):
    créditos (monto < 0) en las `categorias` elegidas y sus subcategorías, sin las
    especiales. Los dólares se pasan a pesos con el tc de cada movimiento (o
    `tc_actual`). Devuelve un número positivo.
    """
    children_map = _get_categorias_children_map()
    cats: set[str] = set()
    for c in categorias:
        c = (c or "").strip()
        if c:
            cats.add(c)
            cats.update(_get_all_descendants(c, children_map))
    if not cats:
        return 0.0
    ph = ",".join("?" * len(cats))
    total = 0.0
    with _conn() as conn:
        for moneda in ("ARS", "USD"):
            if moneda == "USD" and not tc_actual:
                continue
            where, params = _base_where(mes=mes, moneda=moneda,
                                        extra=f"CAST(monto AS REAL) < 0 AND TRIM(categoria) IN ({ph})")
            factor = "1" if moneda == "ARS" else "COALESCE(tc_ars, ?)"
            pre = [] if moneda == "ARS" else [tc_actual]
            row = conn.execute(
                f"SELECT COALESCE(SUM(-CAST(monto AS REAL) * {factor}), 0) AS t FROM gastos_lineas {where}",
                pre + params + sorted(cats)).fetchone()
            total += float(row["t"] or 0)
        total += _sobrante_devoluciones(conn, mes, cats, tc_actual)
    return round(total, 2)


def _sobrante_devoluciones(conn, mes: str, excluir: set, tc_actual: float | None) -> float:
    """
    Devoluciones que superan lo gastado en su categoría en el período `mes` (p. ej.
    la compra fue el mes anterior): ese sobrante cuenta como ingreso del período.
    Mismo neto por categoría que stats_presupuesto_vs_actual (pesos + dólares
    pasados a pesos), sin especiales ni las categorías de `excluir` (las de ingresos).
    """
    neto: dict[str, float] = {}
    for moneda in ("ARS", "USD"):
        if moneda == "USD" and not tc_actual:
            continue
        where, params = _base_where(mes=mes, moneda=moneda,
                                    extra="NULLIF(TRIM(categoria),'') IS NOT NULL")
        factor = "1" if moneda == "ARS" else "COALESCE(tc_ars, ?)"
        pre = [] if moneda == "ARS" else [tc_actual]
        for r in conn.execute(
                f"SELECT TRIM(categoria) AS cat, SUM(CAST(monto AS REAL) * {factor}) AS t "
                f"FROM gastos_lineas {where} GROUP BY 1", pre + params).fetchall():
            if r["cat"] not in excluir:
                neto[r["cat"]] = neto.get(r["cat"], 0) + float(r["t"] or 0)
    return sum(-v for v in neto.values() if v < 0)


def gastado_usd_periodo(mes: str, tc_actual: float | None = None,
                        excluir: set | None = None) -> tuple[float, float]:
    """
    Lo gastado en dólares en el período `mes`, neto de devoluciones, con el mismo
    filtro que stats_presupuesto_vs_actual (sin especiales): (dólares, equivalente en pesos
    con el dólar de cada gasto o `tc_actual`). Lo usa Hoy para el desglose.
    `excluir`: categorías que no se cuentan (las de presupuesto anual).
    """
    if not tc_actual:
        return (0.0, 0.0)
    # Neto por categoría (las devoluciones restan) y piso en cero por categoría.
    where, params = _base_where(mes=mes, moneda="USD")
    with _conn() as conn:
        rows = conn.execute(
            f"""SELECT COALESCE(NULLIF(TRIM(categoria),''),'Sin categoría') AS cat,
                       SUM({_NETO_EXPR}) AS usd,
                       SUM(({_NETO_EXPR}) * COALESCE(tc_ars, ?)) AS ars
                  FROM gastos_lineas {where}
                 GROUP BY COALESCE(NULLIF(TRIM(categoria),''),'Sin categoría')""",
            [tc_actual] + params).fetchall()
    pos = [r for r in rows if float(r["usd"] or 0) > 0 and r["cat"] not in (excluir or set())]
    return (round(sum(float(r["usd"]) for r in pos), 2),
            round(sum(float(r["ars"] or 0) for r in pos), 2))


def presup_anual_activo() -> bool:
    """Config → Pagos y período → Presupuestos anuales."""
    from user_config import read_user_config
    return bool(read_user_config().get("presup_anual_activo", False))


def _gastado_neto_categorias(mes: str, tc_actual: float | None):
    """
    Neto gastado por categoría en el período `mes` (las devoluciones restan; el
    piso en cero lo pone quien llama): (pesos con los dólares convertidos,
    dólares gastados, esos dólares en pesos).
    """
    where_ars, params_ars = _base_where(mes=mes, moneda='ARS')
    q_actual = f"""
        SELECT COALESCE(NULLIF(TRIM(categoria),''),'Sin categoría') AS cat,
               ROUND(SUM({_NETO_EXPR}), 2) AS gastado
        FROM gastos_lineas {where_ars}
        GROUP BY cat
    """
    with _conn() as conn:
        actual = {r["cat"]: float(r["gastado"] or 0)
                  for r in conn.execute(q_actual, params_ars).fetchall()}
    usd_raw: dict[str, float] = {}   # cat → sum USD (raw)
    usd_ars: dict[str, float] = {}   # cat → sum ARS equiv
    if tc_actual:   # sin tipo de cambio los gastos en dólares quedan afuera
        where_usd, params_usd = _base_where(mes=mes, moneda='USD')
        # El dólar guardado en cada gasto (tc_ars); si no hay, el actual.
        q_usd = f"""
            SELECT COALESCE(NULLIF(TRIM(categoria),''),'Sin categoría') AS cat,
                   ROUND(SUM(({_NETO_EXPR}) * COALESCE(tc_ars, ?)), 2) AS gastado_ars,
                   ROUND(SUM({_NETO_EXPR}), 2) AS gastado_usd
            FROM gastos_lineas {where_usd}
            GROUP BY cat
        """
        with _conn() as conn:
            usd_rows = conn.execute(q_usd, [tc_actual] + params_usd).fetchall()
        for r in usd_rows:
            g_ars = float(r["gastado_ars"] or 0)
            g_usd = float(r["gastado_usd"] or 0)
            if g_usd > 0:
                usd_raw[r["cat"]] = g_usd
                usd_ars[r["cat"]] = g_ars
            if g_usd:
                actual[r["cat"]] = actual.get(r["cat"], 0) + g_ars
    return actual, usd_raw, usd_ars


def stats_presupuesto_vs_actual(mes: str, tc_actual: float | None = None) -> list[dict]:
    """
    Returns categories with a budget OR actual spending in `mes`.
    Parent categories roll up the gastado of all their descendants.
    Each row includes `parent` (parent category name or None) and
    `tiene_hijos` (bool) so the frontend can render the tree.
    Ordered: top-level items (gastado DESC) then their children right after.

    tc_actual: tipo de cambio ARS/USD actual; used to convert USD budget entries
    to ARS for display and to convert USD gastos without a stored tc_ars.
    """
    with _conn() as conn:
        budget_map  = _resolve_presup_rows(conn, "presupuesto_vigencia", "categoria", mes)
    children_map = _get_categorias_children_map()

    # Presupuestos anuales: con la opción prendida van aparte (no suman al mes);
    # apagada, cuentan como la doceava parte por mes.
    anuales: dict[str, dict] = {}
    if presup_anual_activo():
        anuales = {k: budget_map.pop(k) for k, v in list(budget_map.items())
                   if v["periodo"] == "anual" and not children_map.get(k)}
    for v in budget_map.values():
        if v["periodo"] == "anual":
            v["monto_mensual"] = round(v["monto_mensual"] / 12, 2)

    # Split budgets by currency (presupuesto vigente en `mes`)
    budget_ars = {k: v["monto_mensual"] for k, v in budget_map.items() if v["moneda"] == "ARS"}
    budget_usd = {k: v["monto_mensual"] for k, v in budget_map.items() if v["moneda"] == "USD"}
    budget = {**budget_ars}  # ARS budget for the tree logic (presupuesto column = ARS value)
    # USD budgets contribute their ARS-equivalent to budget (tc_actual required)
    if budget_usd and tc_actual:
        for cat, monto_usd in budget_usd.items():
            budget[cat] = round(monto_usd * tc_actual, 2)

    actual, actual_usd_raw, actual_usd_ars = _gastado_neto_categorias(mes, tc_actual)
    del_mes = {c: (actual.pop(c, 0.0), actual_usd_raw.pop(c, 0.0), actual_usd_ars.pop(c, 0.0))
               for c in anuales}
    # Piso en cero por categoría (las de ingresos quedan en 0, no restan)
    actual = {c: round(v, 2) for c, v in actual.items() if v > 0}

    parent_of: dict[str, str] = {}
    for par, kids in children_map.items():
        for kid in kids:
            parent_of[kid] = par

    # Include leaf categories with spending/budget + their ancestor chain
    all_cats: set[str] = set(actual) | set(budget)
    for cat in list(all_cats):
        anc = parent_of.get(cat)
        while anc:
            all_cats.add(anc)
            anc = parent_of.get(anc)

    result = []
    for cat in sorted(all_cats):
        descendants = _get_all_descendants(cat, children_map)
        g = round(sum(actual.get(c, 0.0) for c in [cat] + descendants), 2)
        b = budget.get(cat, 0.0)
        # Mostrar la categoría si tiene gasto, monto presupuestado, o si ella o
        # alguno de sus descendientes fue agregado explícitamente al presupuesto
        # (existe en la tabla `presupuestos`, aunque con monto 0 — categoría
        # "trackeada"). Lo de los descendientes garantiza que el PADRE siempre
        # aparezca cuando se presupuesta una subcategoría, para poder anidarla.
        budget_in_subtree = any(c in budget or c in budget_usd for c in [cat] + descendants)
        if g == 0 and b == 0 and not budget_in_subtree:
            continue
        row: dict = {
            "categoria":   cat,
            "presupuesto": b,
            "gastado":     g,
            "diferencia":  round(b - g, 2),
            "pct":         round(g / b * 100, 1) if b > 0 else None,
            "parent":      parent_of.get(cat),
            "tiene_hijos": bool(children_map.get(cat)),
        }
        # Add raw USD fields for any category with USD spending or USD budget
        g_usd = round(sum(actual_usd_raw.get(c, 0.0) for c in [cat] + descendants), 2)
        if cat in budget_usd:
            row["moneda_presup"] = "USD"
            row["monto_usd"]     = budget_usd[cat]
        if g_usd > 0 or cat in budget_usd:
            row["gastado_usd"] = g_usd
            row["tc_actual"]   = tc_actual
        result.append(row)

    # Derive parent budget = sum of children's budgets (always, ignoring any
    # individually stored budget on the parent). Iterate until stable so that
    # deep trees (grandparent → parent → child) converge correctly.
    result_by_cat = {r["categoria"]: r for r in result}
    for _ in range(8):
        changed = False
        for r in result:
            if not r.get("tiene_hijos"):
                continue
            children_sum = round(sum(
                result_by_cat[child]["presupuesto"]
                for child in children_map.get(r["categoria"], [])
                if child in result_by_cat
            ), 2)
            if r["presupuesto"] != children_sum:
                r["presupuesto"] = children_sum
                r["diferencia"]  = round(children_sum - r["gastado"], 2)
                r["pct"]         = round(r["gastado"] / children_sum * 100, 1) if children_sum > 0 else None
                changed = True
        if not changed:
            break

    # Order: top-level items (gastado DESC) each followed by their children
    top_level = [r for r in result if not r.get("parent")]
    top_level.sort(key=lambda r: -r["gastado"])
    ordered: list[dict] = []
    for row in top_level:
        ordered.append(row)
        children = [r for r in result if r.get("parent") == row["categoria"]]
        children.sort(key=lambda r: -r["gastado"])
        ordered.extend(children)
    # Orphans: have a parent set but the parent is not in the result
    seen = {r["categoria"] for r in ordered}
    for r in sorted(result, key=lambda r: -r["gastado"]):
        if r["categoria"] not in seen:
            ordered.append(r)
    if anuales:
        ordered += _filas_anuales(mes, anuales, del_mes, parent_of, tc_actual)
    return ordered


def stats_presupuesto_anual(anio: int, tc_actual: float | None = None) -> dict:
    """
    Presupuesto y gasto de cada categoría en los 12 períodos de `anio`, con la
    misma cuenta que la vista de un mes. Cada fila trae `meses` (12 dicts con
    `presupuesto` en pesos, `gastado`, `monto` en su moneda, `moneda` y `anual`)
    y `cambios` (desde qué meses tiene un monto cargado).
    """
    meses = [f"{anio}-{m:02d}" for m in range(1, 13)]
    filas: dict[str, dict] = {}
    vacio = {"presupuesto": 0, "gastado": 0, "monto": 0, "moneda": "ARS", "anual": False}
    for i, mes in enumerate(meses):
        with _conn() as conn:
            vig = _resolve_presup_rows(conn, "presupuesto_vigencia", "categoria", mes)
        for r in stats_presupuesto_vs_actual(mes, tc_actual):
            cat = r["categoria"]
            f = filas.setdefault(cat, {
                "categoria": cat, "parent": r.get("parent"),
                "tiene_hijos": bool(r.get("tiene_hijos")),
                "meses": [dict(vacio) for _ in meses],
            })
            v = vig.get(cat)
            anual = bool(r.get("anual"))
            f["meses"][i] = {
                "presupuesto": r["presupuesto"],
                # En una anual, lo de ese período (la fila trae el acumulado).
                "gastado": r["gastado_mes"] if anual else r["gastado"],
                "monto": v["monto_mensual"] if v else r["presupuesto"],
                "moneda": v["moneda"] if v else "ARS",
                "anual": anual,
            }
    with _conn() as conn:
        for r in conn.execute("SELECT categoria, desde_mes FROM presupuesto_vigencia ORDER BY desde_mes"):
            if r["categoria"] in filas:
                filas[r["categoria"]].setdefault("cambios", []).append(r["desde_mes"])
    for f in filas.values():
        f.setdefault("cambios", [])
    return {"anio": anio, "meses": meses, "filas": list(filas.values())}


def guardar_presupuesto_celda(categoria: str, mes: str, monto: float,
                              moneda: str, solo_mes: bool, persona: bool = False) -> None:
    """
    Cambia el monto mensual de una categoría desde `mes`: hasta el próximo cambio
    ya cargado, o (`solo_mes`) solo en ese período, dejando en el siguiente lo que
    regía antes. ValueError si la categoría no admite un monto mensual propio.
    """
    if not persona and _get_categorias_children_map().get(categoria):
        raise ValueError("El presupuesto de esa categoría es la suma de sus subcategorías")
    anio, m = int(mes[:4]), int(mes[5:7])
    siguiente = f"{anio + (m == 12)}-{m % 12 + 1:02d}"
    # Con `persona`, `categoria` es el nombre de la persona (esa tabla no tiene período).
    tabla, clave_col = (("presupuesto_usuario_vigencia", "usuario") if persona
                        else ("presupuesto_vigencia", "categoria"))
    extra = "" if persona else ", periodo"
    upsert = f"""INSERT INTO {tabla} ({clave_col}, desde_mes, monto_mensual, moneda{extra})
                 VALUES (?,?,?,?{"" if persona else ",?"})
                 ON CONFLICT({clave_col}, desde_mes) DO UPDATE SET
                   monto_mensual=excluded.monto_mensual, moneda=excluded.moneda
                   {"" if persona else ", periodo=excluded.periodo"}"""

    def fila_de(mes_, monto_, moneda_, periodo_):
        base = (categoria, mes_, monto_, moneda_)
        return base if persona else base + (periodo_,)

    with _conn() as conn:
        antes = _resolve_presup_rows(conn, tabla, clave_col, mes).get(categoria)
        if antes and antes.get("periodo") == "anual" and presup_anual_activo():
            raise ValueError("Esa categoría tiene presupuesto anual en ese mes")
        hay_siguiente = conn.execute(
            f"SELECT 1 FROM {tabla} WHERE {clave_col}=? AND desde_mes=?",
            (categoria, siguiente)).fetchone()
        if solo_mes and not hay_siguiente:
            conn.execute(upsert, fila_de(siguiente,
                                         antes["monto_mensual"] if antes else None,
                                         antes["moneda"] if antes else "ARS",
                                         antes.get("periodo", "mensual") if antes else "mensual"))
        conn.execute(upsert, fila_de(mes, monto, moneda, "mensual"))
        # Sin filas repetidas: las que dicen lo mismo que ya venía rigiendo.
        for clave in (mes, siguiente):
            previo = _resolve_presup_rows(conn, tabla, clave_col, clave,
                                          strict_before=True).get(categoria)
            fila = conn.execute(
                f"SELECT monto_mensual AS m, moneda{extra} FROM {tabla} "
                f"WHERE {clave_col}=? AND desde_mes=?", (categoria, clave)).fetchone()
            if not fila:
                continue
            if fila["m"] is None:
                repetida = previo is None
            else:
                repetida = (previo is not None
                            and abs(previo["monto_mensual"] - fila["m"]) < 1e-9
                            and previo["moneda"] == fila["moneda"]
                            and (persona or previo["periodo"] == (fila["periodo"] or "mensual")))
            if repetida:
                conn.execute(f"DELETE FROM {tabla} WHERE {clave_col}=? AND desde_mes=?",
                             (categoria, clave))


def stats_presupuesto_usuario_anual(anio: int, tc_actual: float | None = None) -> list[dict]:
    """Como stats_presupuesto_anual, pero por persona (montos solo en pesos)."""
    meses = [f"{anio}-{m:02d}" for m in range(1, 13)]
    vacio = {"presupuesto": 0, "gastado": 0, "monto": 0, "moneda": "ARS", "anual": False}
    filas: dict[str, dict] = {}
    for i, mes in enumerate(meses):
        for r in stats_presupuesto_usuario_vs_actual(mes, tc_actual):
            f = filas.setdefault(r["usuario"], {
                "usuario": r["usuario"], "meses": [dict(vacio) for _ in meses], "cambios": []})
            f["meses"][i] = {**vacio, "presupuesto": r["presupuesto"], "monto": r["presupuesto"],
                             "gastado": r["gastado"]}
    with _conn() as conn:
        for r in conn.execute("SELECT usuario, desde_mes FROM presupuesto_usuario_vigencia ORDER BY desde_mes"):
            if r["usuario"] in filas:
                filas[r["usuario"]]["cambios"].append(r["desde_mes"])
    return list(filas.values())


def _filas_anuales(mes: str, anuales: dict, del_mes: dict, parent_of: dict,
                   tc_actual: float | None) -> list[dict]:
    """
    Filas de las categorías con presupuesto anual (`anual: True`): `gastado` es lo
    acumulado del año hasta el período `mes`; `gastado_mes` (y los `_usd_mes`),
    solo lo de ese período.
    """
    acum = {c: [0.0, 0.0] for c in anuales}   # [pesos, dólares]
    for m in range(1, int(mes[5:7]) + 1):
        actual, usd, _ = _gastado_neto_categorias(f"{mes[:4]}-{m:02d}", tc_actual)
        for c in acum:
            acum[c][0] += actual.get(c, 0.0)
            acum[c][1] += usd.get(c, 0.0)
    filas = []
    for cat, v in anuales.items():
        es_usd = v["moneda"] == "USD"
        b = v["monto_mensual"]
        if es_usd:
            b = round(b * tc_actual, 2) if tc_actual else 0.0
        g = round(max(0.0, acum[cat][0]), 2)
        mes_ars, mes_usd, mes_usd_ars = del_mes.get(cat, (0.0, 0.0, 0.0))
        row = {
            "categoria": cat, "anual": True, "tiene_hijos": False, "parent": parent_of.get(cat),
            "presupuesto": b, "gastado": g, "diferencia": round(b - g, 2),
            "pct": round(g / b * 100, 1) if b > 0 else None,
            "gastado_mes": round(max(0.0, mes_ars), 2),
            "gastado_usd_mes": round(mes_usd, 2), "gastado_usd_mes_ars": round(mes_usd_ars, 2),
        }
        if es_usd:
            row["moneda_presup"] = "USD"
            row["monto_usd"] = v["monto_mensual"]
        if acum[cat][1] > 0 or es_usd:
            row["gastado_usd"] = round(acum[cat][1], 2)
            row["tc_actual"] = tc_actual
        filas.append(row)
    return sorted(filas, key=lambda r: -r["gastado"])


def get_presupuestos_usuario(mes: str | None = None) -> list[dict]:
    with _conn() as conn:
        m = _resolve_presup_rows(conn, "presupuesto_usuario_vigencia", "usuario", mes)
    return [{"usuario": k, "monto_mensual": v["monto_mensual"], "moneda": v["moneda"]}
            for k, v in sorted(m.items())]


def save_presupuestos_usuario(items: list[dict], mes: str | None = None):
    mes = mes or _current_month()
    incoming: dict[str, tuple] = {}
    for it in items:
        usr = it.get("usuario")
        if not usr:
            continue
        incoming[usr] = (float(it.get("monto_mensual") or 0), it.get("moneda") or "ARS")
    with _conn() as conn:
        _save_presup_vigencia(conn, "presupuesto_usuario_vigencia", "usuario", incoming, mes)


_DEFAULT_LAYOUT = ["category", "top_desc", "monthly_cat", "fuente", "usuario", "forecast"]

_INGRESO_EXPR = "CASE WHEN CAST(monto AS REAL) < 0 THEN -CAST(monto AS REAL) ELSE 0 END"


def get_chart_layout() -> list[str]:
    with _conn() as conn:
        rows = conn.execute("SELECT chart_id FROM chart_layout ORDER BY position").fetchall()
    return [r["chart_id"] for r in rows] if rows else _DEFAULT_LAYOUT[:]


def save_chart_layout(layout: list[str]):
    with _conn() as conn:
        conn.execute("DELETE FROM chart_layout")
        conn.executemany(
            "INSERT INTO chart_layout (position, chart_id) VALUES (?,?)",
            [(i, cid) for i, cid in enumerate(layout)],
        )


def get_custom_charts() -> list[dict]:
    with _conn() as conn:
        rows = conn.execute("SELECT * FROM custom_charts ORDER BY id").fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["filtros"] = json.loads(d.get("filtros") or "{}")
        result.append(d)
    return result


def create_custom_chart(data: dict) -> int:
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO custom_charts (nombre,tipo,dimension,metrica,filtros) VALUES (?,?,?,?,?)",
            (data["nombre"], data.get("tipo","bar"), data.get("dimension","categoria"),
             data.get("metrica","egresos"), json.dumps(data.get("filtros",{}))),
        )
        return cur.lastrowid


def update_custom_chart(id: int, data: dict):
    with _conn() as conn:
        conn.execute(
            "UPDATE custom_charts SET nombre=?,tipo=?,dimension=?,metrica=?,filtros=? WHERE id=?",
            (data["nombre"], data.get("tipo","bar"), data.get("dimension","categoria"),
             data.get("metrica","egresos"), json.dumps(data.get("filtros",{})), id),
        )


def delete_custom_chart(id: int):
    with _conn() as conn:
        conn.execute("DELETE FROM custom_charts WHERE id=?", (id,))


def stats_pivot(dimension="categoria", metrica="egresos", fuente=None, usuario=None,
                mes=None, meses=6, moneda="ARS", excluir_especiales=True, categoria=None) -> list[dict]:
    """Generic pivot query: group gastos by any dimension, aggregate by any metric."""
    DIM_MAP = {
        "categoria": "COALESCE(categoria,'Sin categoría')",
        "fuente":    "fuente",
        "usuario":   "COALESCE(usuario,'Sin asignar')",
        "mes":       _mes_sql(),
    }
    MET_MAP = {
        "egresos":  None,   # neto por categoría dentro de cada valor de la dimensión (_neto_por)
        "ingresos": "INGRESO_NETO",   # _ingreso_por: créditos sin lo que netearon devoluciones
        "cantidad": "COUNT(DISTINCT id)",
    }
    dim_expr = DIM_MAP.get(dimension, DIM_MAP["categoria"])
    met_expr = MET_MAP.get(metrica, MET_MAP["egresos"])
    order_by = "dim ASC" if dimension == "mes" else "valor DESC"
    where, params = _base_where(
        fuente, usuario, mes, meses if not mes else None,
        moneda=moneda, excluir_especiales=excluir_especiales, categoria=categoria,
    )
    if met_expr is None:
        q = f"""SELECT dim, total AS valor FROM ({_neto_por(dim_expr, where)})
                WHERE valor > 0 ORDER BY {order_by}"""
    elif met_expr == "INGRESO_NETO":
        q = f"""SELECT dim, total AS valor FROM ({_ingreso_por(dim_expr, where)})
                WHERE valor > 0 ORDER BY {order_by}"""
    else:
        q = f"""SELECT {dim_expr} AS dim, {met_expr} AS valor
                FROM gastos_lineas {where}
                GROUP BY dim HAVING valor > 0 ORDER BY {order_by}"""
    with _conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [{"label": r["dim"], "valor": float(r["valor"])} for r in rows]


def stats_presupuesto_usuario_vs_actual(mes: str, tc_actual: float | None = None) -> list[dict]:
    """
    Presupuesto por persona vs gasto real del mes, en pesos. Los dólares se
    convierten con el dólar guardado en cada gasto (o `tc_actual`), igual que
    en el presupuesto por categoría; sin `tc_actual` quedan afuera. El neto y
    el piso en cero son por persona y categoría, con las dos monedas juntas.
    """
    where, params = _base_where(mes=mes, moneda=None if tc_actual else 'ARS')
    factor = "CASE WHEN moneda = 'USD' THEN COALESCE(tc_ars, ?) ELSE 1 END" if tc_actual else "1"
    q_actual = f"""
        SELECT usr, ROUND(SUM(MAX(t, 0)), 2) AS gastado FROM (
            SELECT COALESCE(usuario, 'Sin asignar') AS usr,
                   COALESCE(NULLIF(TRIM(categoria),''),'Sin categoría') AS cat_n,
                   SUM(({_NETO_EXPR}) * {factor}) AS t
              FROM gastos_lineas {where} GROUP BY usr, cat_n)
         GROUP BY usr
    """
    with _conn() as conn:
        actual_rows = conn.execute(q_actual, ([tc_actual] if tc_actual else []) + params).fetchall()
        budget_map  = _resolve_presup_rows(conn, "presupuesto_usuario_vigencia", "usuario", mes)

    actual = {r["usr"]: float(r["gastado"]) for r in actual_rows if float(r["gastado"]) > 0}
    budget = {k: v["monto_mensual"] for k, v in budget_map.items()}

    users = sorted(set(list(actual) + list(budget)))
    result = []
    for usr in users:
        g = actual.get(usr, 0.0)
        b = budget.get(usr, 0.0)
        result.append({
            "usuario":     usr,
            "presupuesto": b,
            "gastado":     g,
            "diferencia":  round(b - g, 2),
            "pct":         round(g / b * 100, 1) if b > 0 else None,
        })
    result.sort(key=lambda r: -r["gastado"])
    return result


# ── Forecast ───────────────────────────────────────────────────────────────────

def _add_months(ym: str, n: int) -> str:
    y, m = map(int, ym.split("-"))
    m += n
    while m > 12: m -= 12; y += 1
    return f"{y:04d}-{m:02d}"


def _expand_cats_with_descendants(cats: list) -> list:
    """Expand a list of category names to include all their descendants."""
    cm = _get_categorias_children_map()
    expanded = set(cats)
    for cat in cats:
        expanded.update(_get_all_descendants(cat, cm))
    return list(expanded)


def stats_forecast(
    meses_futuro: int = 6,
    meses_historico: int = 6,
    exclude_income_cats: list = None,
) -> dict:
    """
    Median forecast over the last `meses_historico` closed months.
    Returns historical monthly data + projected future months.

    If ``exclude_income_cats`` is provided, those categories (and all their
    descendants) are subtracted from each month's income total before taking
    the median (useful to ignore one-off windfalls like bonuses).

    The current (incomplete) billing period is excluded from the historical
    series and becomes the first forecast point instead.
    """
    # Expand excluded categories to include subcategories
    if exclude_income_cats:
        exclude_income_cats = _expand_cats_with_descendants(exclude_income_cats)

    historical = monthly_summary()

    if exclude_income_cats:
        placeholders = ",".join("?" * len(exclude_income_cats))
        excl_q = f"""
            SELECT {_mes_sql()} AS mes,
              ROUND(SUM(CASE WHEN CAST(monto AS REAL) < 0 THEN -CAST(monto AS REAL) ELSE 0 END), 2) AS ingreso_excl
            FROM gastos_lineas
            WHERE moneda = 'ARS'
              AND categoria IN ({placeholders})
            GROUP BY mes
        """
        with _conn() as conn:
            rows = conn.execute(excl_q, list(exclude_income_cats)).fetchall()
        excl_map = {r["mes"]: float(r["ingreso_excl"]) for r in rows}
        historical = [
            {**h, "ingresos": max(0.0, h["ingresos"] - excl_map.get(h["mes"], 0.0))}
            for h in historical
        ]

    current_ym = periodo_actual()
    # Closed months only: exclude current (incomplete) period from both the
    # historical display and the median base.  The current period becomes
    # the first forecast point so the chart shows no bache.
    closed = [h for h in historical if h["mes"] < current_ym]

    if len(closed) < 2:
        return {"historical": historical, "forecast": []}

    recent = closed[-max(2, meses_historico):]

    # Mes típico: la mediana de cada serie. Un mes atípico (un bono, un gasto
    # grande) no la mueve, a diferencia de una recta de tendencia.
    egreso  = round(max(0, median(r["egresos"]  for r in recent)), 2)
    ingreso = round(max(0, median(r["ingresos"] for r in recent)), 2)

    last_mes = closed[-1]["mes"]
    forecast = [
        {"mes": _add_months(last_mes, k), "egresos": egreso, "ingresos": ingreso}
        for k in range(1, meses_futuro + 1)
    ]

    return {"historical": closed, "forecast": forecast}


def stats_forecast_v2(
    meses_futuro: int = 6,
    meses_historico: int = 3,
    exclude_income_cats: list = None,
    tc_actual: float | None = None,
) -> dict:
    """
    Budget-aware forecast:
    - Budgeted categories (and their ancestors): use monthly budget amount.
    - Unbudgeted categories: use simple average of last `meses_historico`
      closed months.
    - Ingresos: simple average of recent closed months.
    Each forecast point includes a `breakdown` with the two egreso components.

    Excluded income categories are expanded to include all descendants.
    The current (incomplete) billing period is excluded from historical and
    becomes the first forecast point.
    """
    # Expand excluded categories to include subcategories
    if exclude_income_cats:
        exclude_income_cats = _expand_cats_with_descendants(exclude_income_cats)

    historical = monthly_summary()

    if exclude_income_cats:
        placeholders = ",".join("?" * len(exclude_income_cats))
        excl_q = f"""
            SELECT {_mes_sql()} AS mes,
              ROUND(SUM(CASE WHEN CAST(monto AS REAL) < 0 THEN -CAST(monto AS REAL) ELSE 0 END), 2) AS ingreso_excl
            FROM gastos_lineas
            WHERE moneda = 'ARS'
              AND categoria IN ({placeholders})
            GROUP BY mes
        """
        with _conn() as conn:
            rows = conn.execute(excl_q, list(exclude_income_cats)).fetchall()
        excl_map = {r["mes"]: float(r["ingreso_excl"]) for r in rows}
        historical = [
            {**h, "ingresos": max(0.0, h["ingresos"] - excl_map.get(h["mes"], 0.0))}
            for h in historical
        ]

    current_ym = periodo_actual()
    closed = [h for h in historical if h["mes"] < current_ym]

    if len(closed) < 2:
        return {"historical": historical, "forecast": []}

    recent = closed[-max(2, meses_historico):]
    n = len(recent)
    recent_keys = {r["mes"] for r in recent}

    # ── Budget ────────────────────────────────────────────────────────────────
    budget_rows = get_presupuestos()
    budget: dict[str, float] = {
        r["categoria"]: float(r["monto_mensual"]) * (tc_actual if r.get("moneda") == "USD" else 1)
                        / (12 if r.get("periodo") == "anual" else 1)
        for r in budget_rows
        if r.get("monto_mensual") and float(r["monto_mensual"]) > 0
        and (r.get("moneda") != "USD" or tc_actual)
    }

    # Build parent_of map to walk the hierarchy upward
    children_map = _get_categorias_children_map()
    parent_of: dict[str, str] = {}
    for par, kids in children_map.items():
        for kid in kids:
            parent_of[kid] = par

    def _has_budget_ancestor(cat: str) -> bool:
        node: str | None = cat
        while node:
            if node in budget:
                return True
            node = parent_of.get(node)
        return False

    # ── Per-category historical avg (recent closed months only) ───────────────
    months_needed = max(meses_historico + 2, 6)
    sp_clause = f"AND {_CUENTA_SQL}"
    cat_q = f"""
        SELECT {_mes_sql()} AS mes,
               COALESCE(categoria, 'Sin categoría') AS cat,
               ROUND(SUM({_NETO_EXPR}), 2) AS total
        FROM gastos_lineas
        WHERE moneda = 'ARS'
          AND fecha >= date('now', '-{months_needed} months')
          {sp_clause}
        GROUP BY mes, cat
        HAVING total > 0
    """
    with _conn() as conn:
        cat_rows = conn.execute(cat_q).fetchall()

    cat_totals: dict[str, float] = {}
    for r in cat_rows:
        if r["mes"] not in recent_keys:
            continue
        cat_totals[r["cat"]] = cat_totals.get(r["cat"], 0.0) + float(r["total"])

    cat_avg: dict[str, float] = {cat: total / n for cat, total in cat_totals.items()}

    # ── Compose forecast components ───────────────────────────────────────────
    # Only count leaf-level budget entries: if a category has any descendant
    # with its own budget, the parent value is a roll-up and must be skipped
    # to avoid double-counting parent + children.
    budgeted_cats = set(budget.keys())
    def _is_leaf_budget(cat: str) -> bool:
        return not any(d in budgeted_cats for d in _get_all_descendants(cat, children_map))

    leaf_budget = {cat: amt for cat, amt in budget.items() if _is_leaf_budget(cat)}

    budget_total    = round(sum(leaf_budget.values()), 2)
    hist_unbudgeted = round(
        sum(avg for cat, avg in cat_avg.items() if not _has_budget_ancestor(cat)),
        2,
    )
    avg_ingresos    = round(sum(r["ingresos"] for r in recent) / n, 2)
    forecast_egreso = round(budget_total + hist_unbudgeted, 2)

    last_mes = closed[-1]["mes"]
    forecast = []
    for k in range(1, meses_futuro + 1):
        forecast.append({
            "mes":      _add_months(last_mes, k),
            "egresos":  forecast_egreso,
            "ingresos": avg_ingresos,
            "breakdown": {
                "presupuesto":               budget_total,
                "historico_sin_presupuesto": hist_unbudgeted,
            },
        })

    return {"historical": closed, "forecast": forecast}


def delete_all_gastos(fuente: str = None, import_id: int = None) -> int:
    with _conn() as conn:
        puntas = set()
        if import_id:
            puntas = _borrar_puntas_creadas_de(conn, "import_id = ?", (import_id,))
        elif fuente:
            puntas = _borrar_puntas_creadas_de(conn, "fuente = ?", (fuente,))
        if import_id:
            conn.execute("DELETE FROM gastos WHERE import_id = ?", (import_id,))
        elif fuente:
            conn.execute("DELETE FROM gastos WHERE fuente = ?", (fuente,))
        else:
            conn.execute("DELETE FROM gastos")
        deleted = conn.execute("SELECT changes()").fetchone()[0]
        # Remove import batch records that no longer have any gastos
        conn.execute("""
            DELETE FROM importaciones
            WHERE id NOT IN (SELECT DISTINCT import_id FROM gastos WHERE import_id IS NOT NULL)
        """)
        # Reset movimientos_raw that now point to non-existent gastos
        conn.execute("""
            UPDATE movimientos_raw SET estado='unmatched', gasto_id=NULL
            WHERE estado IN ('imported', 'matched')
              AND gasto_id IS NOT NULL
              AND gasto_id NOT IN (SELECT id FROM gastos)
        """)
    for f in puntas:
        recalc_cuenta_saldo(f)
    return deleted
