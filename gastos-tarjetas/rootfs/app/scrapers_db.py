"""
Acceso directo a la DB para el servicio de scraping (background job).

Usa el ContextVar de userctx cuando está disponible (jobs con contexto de usuario
seteado por el scheduler). Si no hay contexto, escanea /data/*/gastos.db como
fallback para mantener compatibilidad.
"""

import json
import logging
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Optional

from db import DB_LOCK_TIMEOUT, _get_db_lock

logger = logging.getLogger(__name__)

_DATA_DIR = os.environ.get("DATA_DIR", "/data")

# Paths de DBs ya inicializadas en este proceso — evita correr _ensure_scraper_tables
# (que hace writes) en cada apertura de conexión.
_initialized_dbs: set[str] = set()

# Fallback hardcoded — usado cuando las tablas multi-instancia (v0.4.0) todavía
# no existen (DB recién creada antes del primer run de migraciones).  Después
# de la migración, fuentes_for_banco() resuelve por query a `cuentas` /
# `scraper_instances`, que captura cualquier alias custom que el usuario haya
# creado en la tab Cuentas.
_BANCO_FUENTES_FALLBACK: dict[str, list[str]] = {
    "bbva":           ["bbva", "bbva_cuenta", "bbva_visa", "bbva_mc"],
    "amex":           ["amex"],
    "galicia":        ["galicia", "galicia_mc"],
    "mercadopago":    ["mercadopago"],
    "invertironline": ["invertironline"],
}

def fuentes_for_banco(banco_or_fuente: str) -> list[str]:
    """
    Devuelve todas las `fuente` (columna en cuentas/gastos/movimientos_raw)
    asociadas al argumento.

    - Si `banco_or_fuente` es una banco-key conocida (bbva/amex/galicia/...):
      devuelve todas las fuentes de cuentas linkeadas a instancias de ese banco.
    - Si es una fuente específica (ej. "bbva_cuenta", "mis_pesos_bbva"):
      devuelve [fuente] (pasa por single match).

    Hace fallback al mapping hardcoded si las tablas multi-instancia todavía
    no están creadas (primer arranque, pre-migración).
    """
    try:
        with _conn() as conn:
            # Primero: probar como banco-key — recoger fuentes de cuentas
            # linkeadas a instancias de ese banco.
            rows = conn.execute(
                "SELECT c.fuente FROM cuentas c "
                "JOIN scraper_instances si ON si.id = c.scraper_instance_id "
                "WHERE si.banco = ?",
                (banco_or_fuente,),
            ).fetchall()
            fuentes = sorted({r["fuente"] for r in rows})
            if fuentes:
                # Incluir el banco-key como alias por si quedan datos legacy
                # con fuente=banco-key (pre-migración).
                if banco_or_fuente not in fuentes:
                    fuentes.append(banco_or_fuente)
                return fuentes
            # No matchea como banco — devolver como fuente específica
            return [banco_or_fuente]
    except Exception:
        # Tablas todavía no creadas → fallback hardcoded
        return _BANCO_FUENTES_FALLBACK.get(banco_or_fuente, [banco_or_fuente])


def _find_db_path() -> str:
    """
    Localiza la DB del usuario activo vía el ContextVar de userctx.

    Si NO hay contexto, **no** se elige una DB de usuario arbitraria (eso
    mezclaría datos entre usuarios — el viejo `candidates[0]` agarraba la del
    primer usuario alfabético).  Se cae al `/data/gastos.db` raíz (huérfano) y
    se loguea, porque todos los llamadores legítimos (middleware HTTP, scheduler,
    find_all_enabled_configs) setean el contexto antes de llamar.
    """
    try:
        from userctx import _user_data_dir
        data_dir = _user_data_dir.get()
        if data_dir:
            return os.path.join(data_dir, "gastos.db")
    except Exception:
        pass

    # Antes se caía al /data/gastos.db raíz y se logueaba — pero eso creaba un
    # DB huérfano que acumulaba escrituras sin dueño. Ahora se falla fuerte: el
    # bug del llamador (no setear contexto) sale a la luz en vez de corromper.
    raise RuntimeError(
        "[scrapers_db] _find_db_path() llamado SIN contexto de usuario. "
        "El llamador debe setear el contexto (userctx.set_user_context) antes "
        "de acceder a la DB. Se evita escribir al /data/gastos.db raíz huérfano."
    )


def _ensure_scraper_tables(conn: sqlite3.Connection) -> None:
    """Crea las tablas del scraper si no existen (idempotente)."""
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
        "CREATE INDEX IF NOT EXISTS idx_raw_estado "
        "ON movimientos_raw(estado)"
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
            movimientos_nuevos  INTEGER DEFAULT 0,
            last_log            TEXT
        )
    """)
    # Migración: agregar last_log si la tabla ya existe sin esa columna
    cols = {r[1] for r in conn.execute("PRAGMA table_info(scraper_status)").fetchall()}
    if "last_log" not in cols:
        conn.execute("ALTER TABLE scraper_status ADD COLUMN last_log TEXT")



@contextmanager
def _conn():
    # Mismo registro de locks que db.py (misma clave = mismo archivo gastos.db):
    # serializa los writes de este módulo contra los de db.py, no solo entre sí.
    path = _find_db_path()
    lock = _get_db_lock(path)
    if not lock.acquire(timeout=DB_LOCK_TIMEOUT):
        raise TimeoutError(
            f"No se pudo obtener el lock de DB para {path} tras {DB_LOCK_TIMEOUT}s "
            "(posible deadlock en otro thread/job)"
        )
    from db import _conn_tl   # misma cuenta de anidamiento que db._conn (ver en_conexion)
    _conn_tl.depth = getattr(_conn_tl, "depth", 0) + 1
    try:
        conn = sqlite3.connect(path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=15000")
        try:
            if path not in _initialized_dbs:
                _ensure_scraper_tables(conn)
                _initialized_dbs.add(path)
            yield conn
            conn.commit()
        finally:
            conn.close()
    finally:
        _conn_tl.depth -= 1
        lock.release()
        if _conn_tl.depth == 0:
            try:   # logs emitidos con la transacción abierta: se escriben ahora
                from app_log import flush_pendientes
                flush_pendientes()
            except Exception:
                pass


# ── scraper_status ────────────────────────────────────────────────────────────

def reset_stale_running() -> int:
    """
    Marca como 'idle' los scrapers que quedaron en estado 'running'.

    Un scrape que muere sin cerrar su estado (p.ej. por un update/reinicio del
    add-on, que para el contenedor) deja `estado='running'` colgado para siempre.
    Esta función se llama una vez por usuario por arranque del proceso: como es un
    proceso nuevo, cualquier 'running' es de un run anterior ya muerto → se limpia.
    Devuelve cuántas filas se resetearon.
    """
    with _conn() as conn:
        cur = conn.execute(
            "UPDATE scraper_status SET estado='idle' WHERE estado='running'"
        )
        return cur.rowcount or 0


def upsert_scraper_status(fuente: str, **kwargs) -> None:
    """Actualiza campos de scraper_status para un banco dado."""
    if not kwargs:
        return
    set_clause = ", ".join(f"{k}=?" for k in kwargs)
    with _conn() as conn:
        conn.execute(
            f"INSERT OR IGNORE INTO scraper_status (fuente) VALUES (?)", (fuente,)
        )
        conn.execute(
            f"UPDATE scraper_status SET {set_clause} WHERE fuente=?",
            list(kwargs.values()) + [fuente],
        )


def get_scraper_statuses() -> list[dict]:
    with _conn() as conn:
        rows = conn.execute("SELECT * FROM scraper_status ORDER BY fuente").fetchall()
    return [dict(r) for r in rows]


def get_scraper_status(fuente: str) -> Optional[dict]:
    with _conn() as conn:
        row = conn.execute(
            "SELECT * FROM scraper_status WHERE fuente=?", (fuente,)
        ).fetchone()
    return dict(row) if row else None


# ── movimientos_raw ───────────────────────────────────────────────────────────

def get_unresolved_transfer_descriptions(fuente: str) -> list[dict]:
    """
    Devuelve movimientos_raw cuya descripción tiene el patrón '[id:NNN]'
    y cuyo raw_data contiene collector_id (candidatos a enriquecimiento retroactivo).
    """
    with _conn() as conn:
        rows = conn.execute(
            """SELECT id, descripcion, raw_data, gasto_id
               FROM movimientos_raw
               WHERE fuente = ?
                 AND descripcion LIKE '%[id:%'
                 AND raw_data LIKE '%collector_id%'""",
            (fuente,),
        ).fetchall()
        return [dict(r) for r in rows]


def update_transfer_description(raw_id: int, gasto_id: Optional[int], new_desc: str) -> None:
    """
    Actualiza descripcion en movimientos_raw y, si hay gasto vinculado,
    también en gastos (solo si el usuario no editó la descripción manualmente).
    """
    with _conn() as conn:
        conn.execute(
            "UPDATE movimientos_raw SET descripcion=? WHERE id=?",
            (new_desc, raw_id),
        )
        if gasto_id:
            conn.execute(
                """UPDATE gastos SET descripcion=?
                   WHERE id=?
                     AND (descripcion_editada IS NULL OR descripcion_editada='')""",
                (new_desc, gasto_id),
            )


def get_unverified_reserva_raws(fuente: str) -> list:
    """Movimientos de Reserva (partition_transfer) sin dirección verificada."""
    with _conn() as conn:
        return conn.execute(
            """SELECT id, gasto_id, fecha, descripcion, monto, raw_data
                 FROM movimientos_raw
                WHERE fuente=?
                  AND raw_data LIKE '%"partition_transfer"%'
                  AND raw_data NOT LIKE '%"reserva_dir"%'""",
            (fuente,),
        ).fetchall()


def fix_reserva_movimiento(raw_id: int, gasto_id: Optional[int], monto: float,
                           desc: str, raw_data_json: str,
                           update_amount: bool = True) -> None:
    """
    Corrige signo y descripción de un movimiento de Reserva en movimientos_raw y
    en su gasto (solo si el gasto es de la misma fuente; la descripción, solo si
    el usuario no la editó). Siempre guarda raw_data (marca de verificado).
    gasto_partes no cambia: sus montos no tienen signo, heredan el del gasto.
    """
    with _conn() as conn:
        if update_amount:
            conn.execute(
                "UPDATE movimientos_raw SET monto=?, descripcion=?, raw_data=? WHERE id=?",
                (str(monto), desc, raw_data_json, raw_id),
            )
            if gasto_id:
                conn.execute(
                    """UPDATE gastos SET monto=?
                        WHERE id=? AND fuente=(SELECT fuente FROM movimientos_raw WHERE id=?)""",
                    (str(monto), gasto_id, raw_id),
                )
                conn.execute(
                    """UPDATE gastos SET descripcion=?
                        WHERE id=? AND fuente=(SELECT fuente FROM movimientos_raw WHERE id=?)
                          AND (descripcion_editada IS NULL OR descripcion_editada='')""",
                    (desc, gasto_id, raw_id),
                )
        else:
            conn.execute("UPDATE movimientos_raw SET raw_data=? WHERE id=?",
                         (raw_data_json, raw_id))


def insert_movimiento_raw_single(m: dict) -> int:
    """
    Inserta un único movimiento y devuelve su ID.
    Útil para entradas manuales donde se necesita el ID para follow-up.
    """
    now = datetime.utcnow().isoformat()
    with _conn() as conn:
        cur = conn.execute(
            """INSERT INTO movimientos_raw
               (fuente, tarjeta, fecha, fecha_proceso, descripcion, monto, moneda,
                scraped_at, estado, raw_data)
               VALUES (?,?,?,?,?,?,?,?,'new',?)""",
            (
                m["fuente"],
                m.get("tarjeta"),
                m["fecha"],
                m.get("fecha_proceso"),
                m["descripcion"],
                str(m["monto"]),
                m.get("moneda", "ARS"),
                now,
                json.dumps(m.get("raw_data")) if m.get("raw_data") else None,
            ),
        )
        return cur.lastrowid


# Descripciones exactas genéricas/temporales que BBVA puede reemplazar por
# una más específica en corridas posteriores.
_GENERIC_DESCS = frozenset({
    "TRANSFERENCIA",
    "Transferencia inmediata",
    "Movimiento BBVA",
    "DEPOSITO",
    "DEBITO",
    # BBVA tarjetas de crédito: descripción provisoria hasta que la transacción liquide
    "CONSUMO EN PESOS",
    "CONSUMO EN DOLARES",
    "CONSUMO EN DÓLARES",
})

# Prefijos de descripciones temporales de BBVA (match por startswith).
# Ejemplos: "BANELCO Nro:003164"      → reemplazado por "OPERACION EN EFECTIVO TARJE..."
#           "PAGO SERVICIOS Nro:XXXX" → reemplazado por "PAGO DE SERVICIOS TARJETA..."
#           "DB TRF INM COE Nro:XXXX" → reemplazado por desc estable
#           "TRANSF DEBITO Nro:XXXX"  → ídem
# Nota: "CR TRF INM COE Nro:" y "TRANSF CREDITO Nro:" NO están aquí porque son
# la versión estable/liquidada (se mantienen, no se reemplazan).
_GENERIC_PREFIXES = (
    "BANELCO Nro:",
    "PAGO SERVICIOS Nro:",
    "DB TRF",
    "TRANSF DEBITO",
)


def _parse_ar_amount(s) -> Optional[float]:
    """
    Parsea un monto/saldo en formato AR ('123.456,78', '-1.234,56', '100,00')
    a float. Devuelve None si no es parseable o está vacío.

    Usado para dedup por saldo corriente real: en modo filtro_fecha_api=False BBVA
    devuelve el saldo resultante de cada movimiento, que es único por operación y
    estable entre runs (sobrevive a cambios de descripción y de fecha contable).
    """
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    s = str(s).strip()
    if not s:
        return None
    s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


# El banco informa primero «… Nro:009999» (provisoria, prefijo de «Empiezan con») y
# días después la definitiva, que trae el mismo número como «OP9999».
_NRO_PROVISORIO = re.compile(r"Nro:\s*(\d+)\s*$", re.IGNORECASE)
_NRO_DEFINITIVO = re.compile(r"\bOP\s?(\d+)\b")


def _numero_de_operacion(desc: str, prefixes: tuple) -> tuple[Optional[int], bool]:
    """(número, es_provisoria) según la descripción; (None, False) si no trae."""
    if _is_generic(desc, frozenset(), prefixes):
        m = _NRO_PROVISORIO.search(desc or "")
        return (int(m.group(1)) or None, True) if m else (None, False)
    m = _NRO_DEFINITIVO.search(desc or "")
    return (int(m.group(1)) or None, False) if m else (None, False)


def _buscar_por_numero(conn, fuente, fecha, moneda, monto, desc, prefixes, dias, usados):
    """La otra versión (provisoria o definitiva) de un movimiento: misma cuenta, mismo
    importe y mismo número de operación, a `dias` de distancia como mucho."""
    numero, provisoria = _numero_de_operacion(desc, prefixes)
    if not numero or dias <= 0:
        return None
    filas = conn.execute(
        """SELECT id, descripcion, fecha FROM movimientos_raw
           WHERE fuente = ? AND moneda = ? AND CAST(monto AS REAL) = CAST(? AS REAL)
             AND ABS(julianday(fecha) - julianday(?)) <= ?
           ORDER BY ABS(julianday(fecha) - julianday(?)), id""",
        (fuente, moneda, monto, fecha, dias, fecha),
    ).fetchall()
    for f in filas:
        otro, otra_provisoria = _numero_de_operacion(f["descripcion"], prefixes)
        if otro == numero and otra_provisoria != provisoria and f["id"] not in usados:
            return f
    return None


def _load_dedup_config() -> tuple[frozenset, tuple]:
    """
    Carga los sets de dedup desde user_config.json.
    Usa los defaults hardcodeados si no hay configuración guardada o falla la lectura.
    Se llama una vez por invocación de insert_movimientos_raw para no leer el
    archivo en cada iteración del loop.
    """
    try:
        from user_config import read_user_config
        cfg = read_user_config()
        descs    = frozenset(cfg["dedup_exactos"])  if cfg.get("dedup_exactos")  else _GENERIC_DESCS
        prefixes = tuple(cfg["dedup_prefijos"])      if cfg.get("dedup_prefijos") else _GENERIC_PREFIXES
        return descs, prefixes
    except Exception:
        return _GENERIC_DESCS, _GENERIC_PREFIXES


def _is_generic(desc: str, descs: frozenset = None, prefixes: tuple = None) -> bool:
    """True si la descripción es genérica/temporal (puede ser reemplazada por una específica)."""
    d = descs    if descs    is not None else _GENERIC_DESCS
    p = prefixes if prefixes is not None else _GENERIC_PREFIXES
    return desc in d or any(desc.startswith(px) for px in p)


def _generic_sql_cond(col: str = "descripcion",
                      descs: frozenset = None,
                      prefixes: tuple = None) -> tuple[str, tuple]:
    """Devuelve (fragmento_sql, params) para WHERE que matchea descripciones genéricas."""
    d = descs    if descs    is not None else _GENERIC_DESCS
    p = prefixes if prefixes is not None else _GENERIC_PREFIXES
    ph    = ",".join("?" * len(d))
    likes = " OR ".join(f"{col} LIKE ?" for _ in p)
    sql   = f"({col} IN ({ph}) OR {likes})" if p else f"({col} IN ({ph}))"
    return sql, (*d, *(px + "%" for px in p))


def _not_generic_sql_cond(col: str = "descripcion",
                           descs: frozenset = None,
                           prefixes: tuple = None) -> tuple[str, tuple]:
    """Inverso de _generic_sql_cond — matchea descripciones NO genéricas."""
    d = descs    if descs    is not None else _GENERIC_DESCS
    p = prefixes if prefixes is not None else _GENERIC_PREFIXES
    ph    = ",".join("?" * len(d))
    likes = " AND ".join(f"{col} NOT LIKE ?" for _ in p)
    sql   = f"({col} NOT IN ({ph}) AND {likes})" if p else f"({col} NOT IN ({ph}))"
    return sql, (*d, *(px + "%" for px in p))


def _backfill_cardholder(conn, raw_id: int, cardholder: str, fuente: str) -> bool:
    """
    Completa el `cardholder` en raw_data de un movimiento ya existente que no lo
    tenía, y propaga el usuario al gasto vinculado (si ya fue importado) cuando:
      • hay un mapeo cardholder→persona configurado para ese titular, y
      • el gasto todavía tiene el usuario por defecto de la fuente (o NULL),
        para no pisar una asignación manual o por regla.
    Devuelve True si actualizó algo. El `cardholder` del scrape es la fuente de
    verdad (no es editable por el usuario): si el almacenado difiere, se pisa —
    esto corrige movimientos que corridas viejas estamparon con un titular
    incorrecto. El caller solo invoca con `cardholder` no vacío.
    """
    row = conn.execute(
        "SELECT raw_data, gasto_id FROM movimientos_raw WHERE id=?", (raw_id,)
    ).fetchone()
    if not row:
        return False
    rd = {}
    if row["raw_data"]:
        try:
            rd = json.loads(row["raw_data"]) or {}
        except Exception:
            rd = {}

    changed = False
    # Setear/corregir el cardholder en el raw si difiere del scrapeado.
    if (rd.get("cardholder") or "").strip() != cardholder:
        rd["cardholder"] = cardholder
        conn.execute(
            "UPDATE movimientos_raw SET raw_data=? WHERE id=?",
            (json.dumps(rd), raw_id),
        )
        changed = True

    # Propagar el usuario al gasto SIEMPRE que haya mapeo y el gasto siga con el
    # default de la fuente (o NULL) — incluso si el cardholder del raw ya estaba.
    # Esto permite que, si el usuario configura el mapeo DESPUÉS de que el raw ya
    # tenía cardholder, una corrida posterior corrija el usuario del gasto.
    gid = row["gasto_id"]
    if gid:
        try:
            from user_config import read_user_config
            ucfg   = read_user_config()
            mapped = (ucfg.get("cardholder_usuario", {}) or {}).get(cardholder)
            mapped = str(mapped).strip() if mapped else ""
            if mapped:
                src_default = (ucfg.get("fuente_usuario", {}) or {}).get(fuente)
                g = conn.execute("SELECT usuario FROM gastos WHERE id=?", (gid,)).fetchone()
                if g is not None:
                    cur_u = g["usuario"]
                    if (cur_u is None or cur_u == src_default) and cur_u != mapped:
                        conn.execute(
                            "UPDATE gastos SET usuario=? WHERE id=?", (mapped, gid)
                        )
                        changed = True
        except Exception:
            pass
    return changed


def _comercio_prefijo(desc: str) -> str:
    """Primeros 4 alfanuméricos del comercio, sin el prefijo DLO*/DLOCAL*."""
    d = re.sub(r"^\s*DLO(CAL)?\*", "", desc or "", flags=re.IGNORECASE)
    return "".join(c for c in d.upper() if c.isalnum())[:4]


def _buscar_autorizado(conn, fuente: str, fecha: str, moneda: str, monto: str,
                       desc: str, tarjeta, excluir: set[int]):
    """
    Fila AUTHORIZED de la que el consumo liquidado (PURCHASE) es la segunda
    versión: BBVA reescribe el texto al liquidar ("help.hbomax.com" →
    "help hbomax com", "AUTOPISTAS URBANAS" → "AUTOPISTAS URBAN 0000...").
    La fila no se modifica: las corridas siguientes la vuelven a encontrar igual.
    """
    prefijo = _comercio_prefijo(desc)
    if not prefijo:
        return None
    rows = conn.execute(
        """SELECT id, descripcion, raw_data FROM movimientos_raw
           WHERE fuente = ? AND fecha = ? AND moneda = ?
             AND CAST(monto AS REAL) = CAST(? AS REAL)
           ORDER BY id""",
        (fuente, fecha, moneda, monto),
    ).fetchall()
    for r in rows:
        if r["id"] in excluir or _comercio_prefijo(r["descripcion"]) != prefijo:
            continue
        try:
            rd = json.loads(r["raw_data"] or "{}")
        except ValueError:
            continue
        if rd.get("tx_type") == "AUTHORIZED" and rd.get("tarjeta") == tarjeta:
            return r
    return None


def _buscar_uid_cocos(conn, fuente: str, fecha: str, uid: str):
    """
    El mismo movimiento de Cocos, aunque se haya guardado con otra cuenta.

    El id "cm_" es único en Cocos: vale en cualquier fuente y fecha.  "tk_" y
    "syn_" se buscan el mismo día, en la cuenta y en "cocos" (la fuente que
    quedaba cuando la instancia corría sin cuenta vinculada).
    """
    sql = ("SELECT id FROM movimientos_raw WHERE CASE WHEN json_valid(raw_data) "
           "THEN json_extract(raw_data, '$.transaction_id') END = ?")
    if uid.startswith("cm_"):
        return conn.execute(sql + " LIMIT 1", (uid,)).fetchone()
    return conn.execute(sql + " AND fecha = ? AND fuente IN (?, 'cocos') LIMIT 1",
                        (uid, fecha, fuente)).fetchone()


def _buscar_refechado_cocos(conn, fuente: str, fecha: str, moneda: str, monto: str,
                            uid: str, en_tanda: set):
    """
    Una operación todavía sin id (p. ej. una compra sin liquidar) Cocos la vuelve a
    informar con otra fecha, y el "syn_" armado con la fecha cambia. Es la misma si
    la cuenta y la cantidad coinciden, la fecha guardada es anterior (hasta 7 días:
    cubre fin de semana largo) y Cocos ya no devuelve la anterior en esta consulta.
    Actualiza la fecha y devuelve la fila, o None.
    """
    from datetime import date, timedelta
    try:
        dia = date.fromisoformat(fecha)
    except ValueError:
        return None
    partes = uid.split("_")            # syn_<cuenta>_<fecha>_<cantidad>
    rows = conn.execute(
        """SELECT id, fecha, gasto_id, raw_data FROM movimientos_raw
           WHERE fuente IN (?, 'cocos') AND moneda = ?
             AND CAST(monto AS REAL) = CAST(? AS REAL)
             AND fecha >= ? AND fecha < ?
           ORDER BY fecha DESC, id""",
        (fuente, moneda, monto, (dia - timedelta(days=7)).isoformat(), fecha),
    ).fetchall()
    for r in rows:
        try:
            rd = json.loads(r["raw_data"] or "{}")
        except ValueError:
            continue
        otro = str(rd.get("transaction_id") or "")
        p = otro.split("_")
        if not otro.startswith("syn_") or otro in en_tanda or (p[1], p[-1]) != (partes[1], partes[-1]):
            continue
        rd["transaction_id"] = uid
        conn.execute("UPDATE movimientos_raw SET fecha=?, raw_data=? WHERE id=?",
                     (fecha, json.dumps(rd), r["id"]))
        if r["gasto_id"]:
            # La fecha del movimiento sigue a la de Cocos salvo que se la haya cambiado a mano.
            conn.execute("UPDATE gastos SET fecha=? WHERE id=? AND fecha=?",
                         (fecha, r["gasto_id"], r["fecha"]))
        return r
    return None


def _buscar_gemelo_cocos(conn, fuente: str, fecha: str, moneda: str, monto: str,
                         desc: str, uid: str):
    """
    Cocos informa un movimiento primero sin id (el scraper arma uno "syn_...") y
    días después con su id real ("cm_"/"tk_"), a veces con otra fecha y otro
    texto. Devuelve la fila ya guardada que es la otra versión de éste, o None.

    Uno a uno: la fila se queda con el id real en transaction_id (y el provisorio
    en syn_id), así no puede absorber un segundo movimiento del mismo importe.
    """
    from datetime import date, timedelta
    provisorio = uid.startswith("syn_")
    try:
        dia = date.fromisoformat(fecha)
    except ValueError:
        return None
    rows = conn.execute(
        """SELECT id, fecha, gasto_id, raw_data FROM movimientos_raw
           WHERE fuente IN (?, 'cocos') AND moneda = ?
             AND CAST(monto AS REAL) = CAST(? AS REAL)
             AND fecha BETWEEN ? AND ?
           ORDER BY ABS(julianday(fecha) - julianday(?)), id""",
        (fuente, moneda, monto, (dia - timedelta(days=3)).isoformat(),
         (dia + timedelta(days=3)).isoformat(), fecha),
    ).fetchall()
    for r in rows:
        try:
            rd = json.loads(r["raw_data"] or "{}")
        except ValueError:
            continue
        otro = str(rd.get("transaction_id") or "")
        if provisorio:
            # Llega la versión provisoria de uno ya guardado con id real.
            if otro.startswith(("cm_", "tk_")) and rd.get("syn_id") in (None, uid):
                rd["syn_id"] = uid
                conn.execute("UPDATE movimientos_raw SET raw_data=? WHERE id=?",
                             (json.dumps(rd), r["id"]))
                return r
        elif otro.startswith("syn_"):
            # Llega el id real de uno guardado como provisorio.
            rd["syn_id"], rd["transaction_id"] = otro, uid
            conn.execute(
                "UPDATE movimientos_raw SET fecha=?, descripcion=?, raw_data=? WHERE id=?",
                (fecha, desc, json.dumps(rd), r["id"]),
            )
            if r["gasto_id"]:
                # Solo el nombre de relleno: cualquier otro texto se respeta.
                conn.execute(
                    "UPDATE gastos SET descripcion=? WHERE id=? AND descripcion='Movimiento Cocos'",
                    (desc, r["gasto_id"]),
                )
            return r
    return None


def insert_movimientos_raw(
    movimientos: list[dict],
    _out_inserted: list[dict] | None = None,
    _log_fn=None,
) -> int:
    """
    Inserta una tanda de movimientos scrapeados.
    Cada dict debe tener: fuente, fecha, descripcion, monto, moneda.
    Campos opcionales: tarjeta, fecha_proceso, raw_data.

    DEDUP: si ya existe una fila con misma (fuente, fecha, monto, descripción,
    moneda) en cualquier estado (new/unmatched/matched/imported/ignored), se
    skipea — el scraper es idempotente, correr 2 veces el mismo día no debería
    crear duplicados.  Si el scraper tiene un identificador único en raw_data
    (ej. numero_operacion para BBVA, payment_id para MP), se usa eso en lugar
    del descriptor para mejor precisión.

    _out_inserted: si se pasa una lista, se le agregan los dicts efectivamente
    insertados (útil para calcular delta de saldo solo sobre los reales nuevos).
    _log_fn: función opcional para loguear skips/inserts en el log del run.

    Devuelve cantidad de filas EFECTIVAMENTE insertadas (excluye duplicados).
    """
    if not movimientos:
        return 0
    now = datetime.utcnow().isoformat()

    # Cargar config de dedup una sola vez (no en cada iteración del loop)
    _eff_descs, _eff_prefixes = _load_dedup_config()

    inserted = 0
    # IDs de movimientos_raw ya usados como match en este run.
    # Evita que N transacciones idénticas (mismo día, monto, descripción sin
    # timestamp) collapsen todas al mismo registro vía fallback_descriptor.
    _used_raw_ids: set[int] = set()
    _usados_numero: set[int] = set()
    from user_config import read_user_config, config_default
    _dias_numero = read_user_config().get("dedup_numero_dias")
    if _dias_numero is None:
        _dias_numero = config_default("dedup_numero_dias")
    # Identificadores que vienen en esta tanda (ver _buscar_refechado_cocos).
    en_tanda = {str(m["raw_data"].get("transaction_id")) for m in movimientos
                if isinstance(m.get("raw_data"), dict)}
    with _conn() as conn:
        for m in movimientos:
            fuente = m["fuente"]
            fecha  = m["fecha"]
            monto  = str(m["monto"])
            desc   = m["descripcion"]
            moneda = m.get("moneda", "ARS")
            raw    = m.get("raw_data") or {}

            # Identificador único del scraper si existe (BBVA: numero_operacion,
            # MP: payment_id, etc.).  Buscar por ese ID es más preciso que por
            # descriptor + monto.
            scraper_uid = None
            for k in ("numero_operacion", "payment_id", "operation_id", "transaction_id"):
                v = raw.get(k) if isinstance(raw, dict) else None
                if v:
                    scraper_uid = (k, str(v))
                    break

            existing = None
            existing_check_name = None  # trackear cuál check encontró el existing
            es_cocos = bool(scraper_uid and scraper_uid[0] == "transaction_id"
                            and scraper_uid[1].startswith(("syn_", "cm_", "tk_")))
            if es_cocos:
                existing = _buscar_uid_cocos(conn, fuente, fecha, scraper_uid[1])
                if existing:
                    existing_check_name = "cocos_uid"
            if scraper_uid and not existing:
                # Buscar por scraper UID dentro de raw_data.
                # IMPORTANTE: Filtrar también por fecha, porque algunos UIDs son genéricos
                # (ej. numero_operacion="00001") y pueden repetirse en múltiples días.
                # Matching tanto string ("123") como integer (123) porque
                # json.dumps() serializa enteros sin comillas, pero la versión
                # anterior del código los almacenaba como strings.
                k, v = scraper_uid
                existing = conn.execute(
                    """SELECT id FROM movimientos_raw
                       WHERE fuente = ? AND fecha = ? AND (
                         raw_data LIKE ? OR raw_data LIKE ? OR
                         raw_data LIKE ? OR raw_data LIKE ?
                       )
                       LIMIT 1""",
                    (
                        fuente,
                        fecha,
                        f'%"{k}": "{v}"%',   # string con espacio
                        f'%"{k}":"{v}"%',    # string sin espacio
                        f'%"{k}": {v},%',    # entero seguido de coma
                        f'%"{k}":{v},%',     # entero sin espacio, coma
                    ),
                ).fetchone()
                if existing:
                    existing_check_name = "scraper_uid"
                # Edge case: el campo es el último del objeto (termina en })
                if not existing:
                    existing = conn.execute(
                        """SELECT id FROM movimientos_raw
                           WHERE fuente = ? AND fecha = ? AND (raw_data LIKE ? OR raw_data LIKE ?)
                           LIMIT 1""",
                        (fuente, fecha, f'%"{k}": {v}' + '}%', f'%"{k}":{v}' + '}%'),
                    ).fetchone()
                    if existing:
                        existing_check_name = "scraper_uid_edge_case"

            # Cocos: el mismo movimiento con id provisorio y con id real.
            if not existing and es_cocos:
                existing = _buscar_gemelo_cocos(
                    conn, fuente, fecha, moneda, monto, desc, scraper_uid[1])
                if existing:
                    existing_check_name = "cocos_provisorio"
            # Provisoria → definitiva con el mismo número de operación (BANELCO/OP).
            if not existing and not scraper_uid:
                existing = _buscar_por_numero(conn, fuente, fecha, moneda, monto, desc,
                                              _eff_prefixes, _dias_numero, _usados_numero)
                if existing:
                    existing_check_name = "numero_operacion"
                    _usados_numero.add(existing["id"])
                    if not _is_generic(desc, _eff_descs, _eff_prefixes):
                        conn.execute("UPDATE movimientos_raw SET descripcion = ?, fecha = ? WHERE id = ?",
                                     (desc, fecha, existing["id"]))

            if not existing and es_cocos and scraper_uid[1].startswith("syn_"):
                existing = _buscar_refechado_cocos(
                    conn, fuente, fecha, moneda, monto, scraper_uid[1], en_tanda)
                if existing:
                    existing_check_name = "cocos_refechado"

            # Dedup por saldo corriente real (modo filtro_fecha_api=False).
            # BBVA devuelve el saldo RESULTANTE de cada movimiento: para el MISMO
            # movimiento es estable entre runs, así que identifica el mismo registro
            # aunque cambie la descripción (enriquecimiento de detalleservicio,
            # temp→estable) o la fecha contable.  Clave: (fuente, moneda, monto, saldo).
            #
            # IMPORTANTE: el saldo NO es globalmente único — la cuenta puede volver
            # al mismo saldo en otra fecha (sube y baja al mismo valor).  Por eso se
            # acota a una ventana de ±2 días alrededor de la fecha del movimiento:
            # cubre el corrimiento de fecha contable de BBVA (±1 día) sin permitir
            # que un movimiento se concilie con otro de otra fecha que casualmente
            # tenga el mismo monto y saldo (típico al importar rangos largos).
            saldo_in = _parse_ar_amount(raw.get("saldo")) if isinstance(raw, dict) else None
            if not existing and not scraper_uid and saldo_in not in (None, 0.0):
                from datetime import date as _date, timedelta as _td
                try:
                    _sfd     = _date.fromisoformat(fecha)
                    _s_from  = (_sfd - _td(days=2)).isoformat()
                    _s_to    = (_sfd + _td(days=2)).isoformat()
                except ValueError:
                    _s_from = _s_to = fecha
                _cands = conn.execute(
                    """SELECT id, descripcion, raw_data FROM movimientos_raw
                       WHERE fuente = ? AND moneda = ?
                         AND CAST(monto AS REAL) = CAST(? AS REAL)
                         AND fecha BETWEEN ? AND ?""",
                    (fuente, moneda, monto, _s_from, _s_to),
                ).fetchall()
                # El banco puede repetir el saldo entre movimientos distintos: con
                # números de operación diferentes nunca son el mismo.
                _num = _numero_de_operacion(desc, _eff_prefixes)[0]
                for _c in _cands:
                    _otro = _numero_de_operacion(_c["descripcion"], _eff_prefixes)[0]
                    if _num and _otro and _num != _otro:
                        continue
                    try:
                        _c_raw = json.loads(_c["raw_data"]) if _c["raw_data"] else {}
                    except Exception:
                        _c_raw = {}
                    _c_saldo = _parse_ar_amount(_c_raw.get("saldo"))
                    if _c_saldo is not None and abs(_c_saldo - saldo_in) < 0.005:
                        # Mismo movimiento real. Conservar la descripción más
                        # específica (la más larga gana: el sufijo de detalleservicio
                        # y la versión estable son más largos que la provisoria).
                        if len(desc) > len(_c["descripcion"] or ""):
                            conn.execute(
                                "UPDATE movimientos_raw SET descripcion = ?, fecha = ? WHERE id = ?",
                                (desc, fecha, _c["id"]),
                            )
                        existing = _c
                        existing_check_name = "saldo"
                        break

            # Dedup de contraasientos (movimientos opuestos el mismo día).
            # SOLO en modo legacy sin saldo real (saldo=0): cuando BBVA filtra
            # server-side devuelve saldo=0 y no se puede distinguir un egreso de un
            # ingreso del mismo monto el mismo día por saldo.  Con saldo real este
            # heurístico NO debe correr porque colapsa pares legítimos (una extracción
            # y una transferencia entrante del mismo importe son movimientos distintos).
            # Ej legacy: -1.000 (pago en cajero) y +1.000 (acreditación/reversión).
            if not existing and not scraper_uid and not saldo_in:
                monto_float = float(monto) if monto else 0.0
                monto_opuesto = -monto_float
                monto_opuesto_str = str(monto_opuesto)

                _cand_opuesto = conn.execute(
                    """SELECT id, descripcion FROM movimientos_raw
                       WHERE fuente = ? AND fecha = ? AND moneda = ?
                         AND CAST(monto AS REAL) = CAST(? AS REAL)
                       LIMIT 1""",
                    (fuente, fecha, moneda, monto_opuesto_str),
                ).fetchone()

                if _cand_opuesto:
                    # Existe el opuesto. Decidir: ¿UPDATE al nuevo o SKIP?
                    desc_existente = _cand_opuesto["descripcion"] or ""
                    es_existente_generico = _is_generic(desc_existente, _eff_descs, _eff_prefixes)
                    es_nuevo_generico = _is_generic(desc, _eff_descs, _eff_prefixes)

                    if not es_nuevo_generico and es_existente_generico:
                        # Nuevo es específico, existente es genérico → UPDATE
                        conn.execute(
                            "UPDATE movimientos_raw SET descripcion = ?, monto = ? WHERE id = ?",
                            (desc, monto, _cand_opuesto["id"]),
                        )
                        if _log_fn:
                            _log_fn(
                                f"  [dedup-opuesto-update] {fecha} {moneda} {monto:>14} "
                                f"→ reemplaza opuesto genérico (id={_cand_opuesto['id']})"
                            )
                        existing = _cand_opuesto
                    else:
                        # Nuevo es genérico o existente es igual/más específico → SKIP
                        if _log_fn:
                            _log_fn(
                                f"  [dedup-opuesto-skip] {fecha} {moneda} {monto:>14} "
                                f"— existe opuesto {-monto_float:>14} (id={_cand_opuesto['id']})"
                            )
                        existing = _cand_opuesto

            if not existing and not scraper_uid:
                # Fallback descriptor solo cuando no hay UID único del scraper.
                # Si hay scraper_uid y no se encontró, es un movimiento nuevo aunque
                # coincida en fecha+monto+desc con otro (ej. dos SUBE el mismo día).
                # Excluir IDs ya usados en este run: permite que N transacciones
                # idénticas (mismo día/monto/desc, sin timestamp) generen N filas
                # distintas en vez de colapsar todas al mismo registro.
                _excl = list(_used_raw_ids)
                _excl_sql = f" AND id NOT IN ({','.join('?' * len(_excl))})" if _excl else ""
                existing = conn.execute(
                    f"""SELECT id FROM movimientos_raw
                       WHERE fuente = ? AND fecha = ? AND moneda = ?
                         AND CAST(monto AS REAL) = CAST(? AS REAL)
                         AND descripcion = ?
                         {_excl_sql}
                       LIMIT 1""",
                    (fuente, fecha, moneda, monto, desc, *_excl),
                ).fetchone()
                if existing:
                    existing_check_name = "fallback_descriptor"

            # Consumo de tarjeta que pasó de autorizado a liquidado.
            if not existing and not scraper_uid and raw.get("tx_type") == "PURCHASE":
                existing = _buscar_autorizado(
                    conn, fuente, fecha, moneda, monto, desc,
                    raw.get("tarjeta"), _used_raw_ids,
                )
                if existing:
                    existing_check_name = "autorizado_liquidado"

            # Cross-run: mismo día + mismo monto pero la descripción cambió de
            # mayúsculas o le agregaron un sufijo (típico de tarjetas de crédito
            # BBVA: el consumo llega "HOYTS"/"PERSONAL" recién autorizado y una
            # corrida posterior lo devuelve "Hoyts"/"PERSONAL PERSFLOW49010001 0"
            # ya liquidado — sin numero_operacion en el raw_data de bbva_tarjetas.py
            # para dedupar por UID). Comparamos case-insensitive y por prefijo en
            # cualquier dirección; solo si el monto es único ese día (misma regla
            # de seguridad que los demás cross-run de más abajo: 2+ candidatos con
            # igual importe no se pueden distinguir sin ambigüedad).
            if not existing and not scraper_uid:
                _same_day_total = conn.execute(
                    """SELECT COUNT(*) FROM movimientos_raw
                       WHERE fuente = ? AND fecha = ? AND moneda = ?
                         AND CAST(monto AS REAL) = CAST(? AS REAL)""",
                    (fuente, fecha, moneda, monto),
                ).fetchone()[0]
                if _same_day_total == 1:
                    _cand = conn.execute(
                        """SELECT id, descripcion FROM movimientos_raw
                           WHERE fuente = ? AND fecha = ? AND moneda = ?
                             AND CAST(monto AS REAL) = CAST(? AS REAL)
                           LIMIT 1""",
                        (fuente, fecha, moneda, monto),
                    ).fetchone()
                    if _cand:
                        _d_old = (_cand["descripcion"] or "").strip().upper()
                        _d_new = desc.strip().upper()
                        if _d_old and _d_new and (_d_old.startswith(_d_new) or _d_new.startswith(_d_old)):
                            if len(desc) > len(_cand["descripcion"] or ""):
                                conn.execute(
                                    "UPDATE movimientos_raw SET descripcion = ? WHERE id = ?",
                                    (desc, _cand["id"]),
                                )
                            existing = _cand
                            existing_check_name = "desc_normalizada"

            # Cross-run: descripción específica que reemplaza una genérica existente.
            # Solo actuamos si el monto aparece exactamente una vez en esa fecha
            # (unicidad), para no fusionar dos movimientos distintos del mismo importe
            # el mismo día (p.ej. dos retiros de cajero de $1.000).
            # Nota: BBVA devuelve saldo=0 en todos los movimientos, por lo que no
            # podemos usar el saldo corriente como discriminador adicional.
            if not existing and not scraper_uid and not _is_generic(desc, _eff_descs, _eff_prefixes):
                _same_day_total = conn.execute(
                    """SELECT COUNT(*) FROM movimientos_raw
                       WHERE fuente = ? AND fecha = ? AND moneda = ?
                         AND CAST(monto AS REAL) = CAST(? AS REAL)""",
                    (fuente, fecha, moneda, monto),
                ).fetchone()[0]
                if _same_day_total == 1:
                    _g_cond, _g_params = _generic_sql_cond(descs=_eff_descs, prefixes=_eff_prefixes)
                    generic_candidate = conn.execute(
                        f"""SELECT id FROM movimientos_raw
                           WHERE fuente = ? AND fecha = ? AND moneda = ?
                             AND CAST(monto AS REAL) = CAST(? AS REAL)
                             AND {_g_cond}
                           LIMIT 1""",
                        (fuente, fecha, moneda, monto, *_g_params),
                    ).fetchone()
                    if generic_candidate:
                        conn.execute(
                            "UPDATE movimientos_raw SET descripcion = ?, fecha = ? WHERE id = ?",
                            (desc, fecha, generic_candidate["id"]),
                        )
                        existing = generic_candidate   # no insertar fila nueva

            # Cross-run dedup para descripciones genéricas/temporales:
            # Solo skipear si el monto es único en esa fecha (mismo razonamiento:
            # si hay 2+ registros del mismo monto el mismo día, no podemos saber
            # cuál es el que ya importamos).
            if not existing and not scraper_uid and _is_generic(desc, _eff_descs, _eff_prefixes):
                _same_day_total = conn.execute(
                    """SELECT COUNT(*) FROM movimientos_raw
                       WHERE fuente = ? AND fecha = ? AND moneda = ?
                         AND CAST(monto AS REAL) = CAST(? AS REAL)""",
                    (fuente, fecha, moneda, monto),
                ).fetchone()[0]
                if _same_day_total == 1:
                    existing = conn.execute(
                        """SELECT id FROM movimientos_raw
                           WHERE fuente = ? AND fecha = ? AND moneda = ?
                             AND CAST(monto AS REAL) = CAST(? AS REAL)
                           LIMIT 1""",
                        (fuente, fecha, moneda, monto),
                    ).fetchone()

            # Cross-date match con unicidad de monto (ventana ±1 día):
            # BBVA a veces cambia la fecha contable de un movimiento entre runs,
            # rompiendo el match exacto por fecha.  Si el monto aparece exactamente
            # una vez en ±1 día (es único → no hay ambigüedad), aplicamos la misma
            # lógica de actualización/skip que el match mismo-día.
            # Si hay 2+ registros con el mismo monto en la ventana NO actuamos
            # para evitar fusionar movimientos distintos que coinciden en importe.
            if not existing and not scraper_uid:
                try:
                    from datetime import date as _date, timedelta as _td
                    _fd     = _date.fromisoformat(fecha)
                    _d_from = (_fd - _td(days=1)).isoformat()
                    _d_to   = (_fd + _td(days=1)).isoformat()

                    _total = conn.execute(
                        """SELECT COUNT(*) FROM movimientos_raw
                           WHERE fuente = ? AND moneda = ?
                             AND CAST(monto AS REAL) = CAST(? AS REAL)
                             AND fecha BETWEEN ? AND ?""",
                        (fuente, moneda, monto, _d_from, _d_to),
                    ).fetchone()[0]

                    if _total == 1:   # monto único en la ventana → match seguro
                        _gc, _gp   = _generic_sql_cond(descs=_eff_descs, prefixes=_eff_prefixes)
                        _ngc, _ngp = _not_generic_sql_cond(descs=_eff_descs, prefixes=_eff_prefixes)

                        if not _is_generic(desc, _eff_descs, _eff_prefixes):
                            # Caso A: descripción específica reemplaza una genérica
                            # (TRF INM COE, OPERACION EN EFECTIVO → BANELCO Nro:, etc.)
                            # Regla: descripción específica + fecha más reciente.
                            _cand = conn.execute(
                                f"""SELECT id, fecha FROM movimientos_raw
                                   WHERE fuente = ? AND moneda = ?
                                     AND CAST(monto AS REAL) = CAST(? AS REAL)
                                     AND fecha BETWEEN ? AND ?
                                     AND {_gc}
                                   LIMIT 1""",
                                (fuente, moneda, monto, _d_from, _d_to, *_gp),
                            ).fetchone()
                            if _cand:
                                _best_fecha = max(fecha, _cand["fecha"])
                                conn.execute(
                                    "UPDATE movimientos_raw SET descripcion = ?, fecha = ? WHERE id = ?",
                                    (desc, _best_fecha, _cand["id"]),
                                )
                                existing = _cand

                            # Caso B: misma descripción específica, solo cambió la fecha
                            # (p.ej. DEBITO DEBIN Nro:XXXXX un día → mismo Nro al día siguiente).
                            if not _cand:
                                _cand = conn.execute(
                                    """SELECT id, fecha FROM movimientos_raw
                                       WHERE fuente = ? AND moneda = ?
                                         AND CAST(monto AS REAL) = CAST(? AS REAL)
                                         AND fecha BETWEEN ? AND ?
                                         AND descripcion = ?
                                       LIMIT 1""",
                                    (fuente, moneda, monto, _d_from, _d_to, desc),
                                ).fetchone()
                                if _cand and fecha > _cand["fecha"]:
                                    conn.execute(
                                        "UPDATE movimientos_raw SET fecha = ? WHERE id = ?",
                                        (fecha, _cand["id"]),
                                    )
                                if _cand:
                                    existing = _cand
                        else:
                            # Descripción genérica: skip si ya hay una específica.
                            # Si la fecha nueva es más reciente, actualizarla también.
                            _cand = conn.execute(
                                f"""SELECT id, fecha FROM movimientos_raw
                                   WHERE fuente = ? AND moneda = ?
                                     AND CAST(monto AS REAL) = CAST(? AS REAL)
                                     AND fecha BETWEEN ? AND ?
                                     AND {_ngc}
                                   LIMIT 1""",
                                (fuente, moneda, monto, _d_from, _d_to, *_ngp),
                            ).fetchone()
                            if _cand:
                                if fecha > _cand["fecha"]:
                                    conn.execute(
                                        "UPDATE movimientos_raw SET fecha = ? WHERE id = ?",
                                        (fecha, _cand["id"]),
                                    )
                                existing = _cand
                except Exception:
                    pass   # si falla el cálculo de fechas, dejar pasar (INSERT normal)

            # Guard final: si el ID encontrado ya fue usado como match en este
            # run, descartarlo — permite que N transacciones idénticas sin
            # timestamp (p.ej. 4 pagos iguales el mismo día) generen N filas
            # en vez de colapsar sobre el mismo registro.
            if existing and existing_check_name != "numero_operacion":
                try:
                    _chk_id = existing['id']
                except (KeyError, TypeError):
                    _chk_id = None
                if _chk_id is not None and _chk_id in _used_raw_ids:
                    existing = None
                    existing_check_name = None

            if existing:
                # Extraer el id de existing (puede ser Row o dict)
                try:
                    existing_id = existing['id'] if existing else None
                except (KeyError, TypeError):
                    existing_id = None
                # Backfill de titular: si el movimiento nuevo trae cardholder y el
                # registro existente no lo tenía, completarlo (y propagar el
                # usuario al gasto si todavía tiene el default de la fuente). Esto
                # permite que movimientos importados sin titular (ej. AMEX en
                # período abierto, antes de poder separarlos) se atribuyan al
                # detectarse el titular en una corrida posterior.
                new_ch = (raw.get("cardholder") or "").strip() if isinstance(raw, dict) else ""
                if new_ch and existing_id is not None:
                    try:
                        _backfill_cardholder(conn, existing_id, new_ch, fuente)
                    except Exception:
                        pass
                if existing_id is not None:
                    _used_raw_ids.add(existing_id)
                if _log_fn:
                    check_name = existing_check_name or "unknown"
                    _log_fn(
                        f"  [dedup-skip] {fecha} {moneda} {monto:>14} — {desc!r:.60} (existing_id={existing_id if existing_id is not None else '?'} via {check_name})"
                    )
                continue   # ya estaba — skipear

            cur = conn.execute(
                """INSERT INTO movimientos_raw
                   (fuente, tarjeta, fecha, fecha_proceso, descripcion, monto, moneda,
                    scraped_at, estado, raw_data)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'new', ?)""",
                (
                    fuente,
                    m.get("tarjeta"),
                    fecha,
                    m.get("fecha_proceso"),
                    desc,
                    monto,
                    moneda,
                    now,
                    json.dumps(raw) if raw else None,
                ),
            )
            _used_raw_ids.add(cur.lastrowid)
            inserted += 1
            if _log_fn:
                _log_fn(
                    f"  [dedup-insert] {fecha} {moneda} {monto:>14} — {desc!r:.60}"
                )
            if _out_inserted is not None:
                _out_inserted.append(m)
    return inserted


def list_movimientos_raw(
    estado: Optional[str] = None,
    fuente: Optional[str] = None,
    limit: int = 500,
) -> list[dict]:
    q = "SELECT * FROM movimientos_raw WHERE 1=1"
    params: list = []
    if estado:
        q += " AND estado=?"; params.append(estado)
    if fuente:
        # Expandir banco → fuentes (ej. "bbva" → ["bbva","bbva_cuenta","bbva_visa","bbva_mc"]).
        # Si `fuente` ya es una fuente específica, devuelve [fuente].
        fuentes = fuentes_for_banco(fuente)
        placeholders = ",".join("?" * len(fuentes))
        q += f" AND fuente IN ({placeholders})"
        params.extend(fuentes)
    q += f" ORDER BY scraped_at DESC, fecha DESC, id DESC LIMIT {int(limit)}"
    with _conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [dict(r) for r in rows]


def update_movimiento_raw(
    raw_id: int,
    estado: str,
    gasto_id: Optional[int] = None,
    confianza: Optional[float] = None,
) -> None:
    with _conn() as conn:
        conn.execute(
            "UPDATE movimientos_raw SET estado=?, gasto_id=?, confianza=? WHERE id=?",
            (estado, gasto_id, confianza, raw_id),
        )


def count_pendientes_por_fuente() -> dict[str, int]:
    """Cantidad de 'unmatched' por fuente (para badges en la UI)."""
    with _conn() as conn:
        rows = conn.execute(
            "SELECT fuente, COUNT(*) AS cnt FROM movimientos_raw "
            "WHERE estado='unmatched' GROUP BY fuente"
        ).fetchall()
    return {r["fuente"]: r["cnt"] for r in rows}


def get_movimiento_raw(raw_id: int) -> Optional[dict]:
    with _conn() as conn:
        row = conn.execute(
            "SELECT * FROM movimientos_raw WHERE id=?", (raw_id,)
        ).fetchone()
    return dict(row) if row else None


def auto_import_unmatched(fuente: str) -> int:
    """
    Importa a `gastos` todos los movimientos_raw de `fuente` con estado
    'unmatched'. Intenta categorizar automáticamente cada uno.
    Devuelve la cantidad importada.
    """
    rows = list_movimientos_raw(estado="unmatched", fuente=fuente)
    if not rows:
        return 0

    from db import _PDF_SCRAPER_FUENTES, find_pdf_gasto_for

    imported = 0
    for raw in rows:
        # Tarjetas con PDF: si el resumen ya cargó este consumo, no crear otro
        # gasto — el raw queda 'matched' con el gasto del PDF.
        if raw["fuente"] in _PDF_SCRAPER_FUENTES:
            with _conn() as conn:
                pdf = find_pdf_gasto_for(conn, raw["fuente"], raw["moneda"],
                                         raw["monto"], raw["fecha"], raw["descripcion"])
                if pdf:
                    conn.execute(
                        "UPDATE movimientos_raw SET estado='matched', gasto_id=? WHERE id=?",
                        (pdf["id"], raw["id"]),
                    )
                    logger.info("[auto-import] %s raw id=%d ya cubierto por PDF gasto id=%d — no se crea gasto",
                                raw["fuente"], raw["id"], pdf["id"])
                    continue
        # Usar solo categorización por reglas (sync). La función `categorize`
        # es async (llama a LLMs) y no se puede await desde un contexto sync.
        cat = None
        try:
            from categorizer import categorize_by_rules
            cat = categorize_by_rules(raw["descripcion"])
        except Exception:
            pass

        gasto_id = importar_a_gastos(raw["id"], categoria=cat, archivo_origen="scraper")
        if gasto_id:
            imported += 1

    if imported:
        try:   # extracciones nuevas → transferencia a efectivo (si está activado en Config)
            from db import aplicar_extracciones_auto
            aplicar_extracciones_auto()
        except Exception:
            pass
    return imported


def delete_movimiento_raw(raw_id: int) -> dict:
    """
    Borra un movimiento_raw desde la UI del scraper — HARD DELETE.

    Comportamiento uniforme para todos los scrapers:
      - La fila se elimina completamente de `movimientos_raw`.
      - Si tenía estado='imported' y un `gasto_id` vinculado, ese gasto
        también se borra de la tabla `gastos`.

    Trade-off conocido: como la fila desaparece de la DB, el dedup de
    `insert_movimientos_raw` no la encuentra en el próximo run del scraper,
    por lo que SÍ puede re-importarse mientras la transacción esté dentro
    del rango temporal configurado (`dias`).  Si el usuario quiere bloquear
    re-import definitivamente, las opciones son:
      - Reducir el `dias` configurado para que la transacción quede fuera
        del rango.
      - Usar una regla de categorización que filtre la descripción.

    Devuelve {'deleted_raw': bool, 'deleted_gasto': bool, 'gasto_id': int|None}.
    """
    with _conn() as conn:
        row = conn.execute(
            "SELECT fuente, estado, gasto_id FROM movimientos_raw WHERE id=?",
            (raw_id,),
        ).fetchone()
        if not row:
            return {"deleted_raw": False, "deleted_gasto": False, "gasto_id": None}

        gasto_id      = row["gasto_id"]
        deleted_gasto = False
        puntas        = set()
        if row["estado"] == "imported" and gasto_id:
            from db import _borrar_puntas_creadas_de
            puntas = _borrar_puntas_creadas_de(conn, "id = ?", (gasto_id,))
            conn.execute("DELETE FROM gastos WHERE id=?", (gasto_id,))
            deleted_gasto = True

        conn.execute("DELETE FROM movimientos_raw WHERE id=?", (raw_id,))
    if deleted_gasto:
        from db import recalc_cuenta_saldo
        for f in puntas | {row["fuente"]}:
            recalc_cuenta_saldo(f)
    return {"deleted_raw": True, "deleted_gasto": deleted_gasto, "gasto_id": gasto_id}


def append_resumen_credit_adjustments(
    records: list[dict],
    *,
    stmt_ars,
    stmt_usd,
    fuente: str,
    mes_resumen: Optional[str],
    fecha_venc,
    archivo_origen: str,
    usuario: Optional[str],
    tc_ars: Optional[float] = None,
) -> dict:
    """
    Inserta renglones sintéticos "Créditos del resumen" para que el NET por moneda
    de los gastos importados coincida con el SALDO ACTUAL / TOTAL A PAGAR del
    resumen (stmt_ars / stmt_usd).

    Por qué hace falta: el PDF lista "SU PAGO EN PESOS/DOLARES" (el pago del período
    anterior) como un renglón más, y el parser lo importa como egreso positivo. Si
    sumás todos los renglones obtenés consumos + pago, que NO es lo que debés. El
    SALDO ACTUAL del PDF sí es el monto real a pagar; este ajuste cierra la brecha
    con un crédito sintético, de modo que `net == stmt` en el widget de vencimientos.

    La base del delta replica exactamente la definición de net_ars/net_usd de
    `list_vencimientos` (db.py):
      · ARS: suma de montos ARS, excluyendo créditos RG 5617 (descripción con
             '5617' y monto < 0), que el widget descuenta aparte.
      · USD: suma de todos los montos USD (ambos signos).

    Solo se inserta para delta NEGATIVO (el resumen cobra MENOS que la suma de
    renglones → hay un crédito/sobrepago real sin renglón propio, típicamente el
    pago del período anterior). Un delta positivo = arrastre de saldo anterior que
    no se puede expresar como una transacción y no se agrega.

    Muta `records` in-place. Devuelve {'ars': delta_ars|None, 'usd': delta_usd|None}
    con los deltas efectivamente insertados (para logging).
    """
    adj_fecha = (mes_resumen + "-01") if mes_resumen else str(fecha_venc or "")
    result = {"ars": None, "usd": None}

    def _f(x) -> float:
        try:
            return float(x)
        except (TypeError, ValueError):
            return 0.0

    if stmt_ars is not None:
        net_ars = sum(
            _f(r.get("monto")) for r in records
            if r.get("moneda") == "ARS"
            and not ("5617" in (r.get("descripcion") or "") and _f(r.get("monto")) < 0)
        )
        delta = round(float(stmt_ars) - net_ars, 2)
        if delta < -0.5:
            records.append({
                "fecha":            adj_fecha,
                "descripcion":      "Créditos del resumen",
                "monto":            str(delta),   # negativo = ingreso (crédito/sobrepago)
                "moneda":           "ARS",
                "fuente":           fuente,
                "categoria":        "Créditos tarjeta",
                "categoria_fuente": "auto",
                "archivo_origen":   archivo_origen,
                "usuario":          usuario,
            })
            result["ars"] = delta

    if stmt_usd is not None:
        net_usd = sum(
            _f(r.get("monto")) for r in records if r.get("moneda") == "USD"
        )
        delta = round(float(stmt_usd) - net_usd, 2)
        if delta < -0.5:
            row = {
                "fecha":            adj_fecha,
                "descripcion":      "Créditos del resumen",
                "monto":            str(delta),
                "moneda":           "USD",
                "fuente":           fuente,
                "categoria":        "Créditos tarjeta",
                "categoria_fuente": "auto",
                "archivo_origen":   archivo_origen,
                "usuario":          usuario,
            }
            if tc_ars:
                row["tc_ars"] = tc_ars
            records.append(row)
            result["usd"] = delta

    if result["ars"] is not None or result["usd"] is not None:
        # Registrar la categoría sintética en la tabla managed para que aparezca
        # en la solapa Categorías.
        with _conn() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO categorias (nombre) VALUES ('Créditos tarjeta')"
            )

    return result


def consolidate_scraper_duplicates(fuente: str, pdf_records: list[dict]) -> int:
    """
    Concilia gastos del scraper contra los gastos recién insertados desde un PDF.

    El PDF (período cerrado) es la fuente autoritativa: para cada transacción del
    PDF se busca el gasto-scraper equivalente y se consolidan en uno solo.

    Matching: fuente + moneda + monto (±0.02) + fecha (±5 días). NO se exige
    similitud de descripción — el PDF suele traer una descripción genérica
    ("Transferencia inmediata") mientras el scraper trae la específica
    ("OPERACION EN EFECTIVO TARJE ... AV. CORDOBA"), y antes el gate de 60% de
    similitud rompía el match y dejaba ambos registros. La similitud se usa solo
    como desempate cuando hay varios candidatos del mismo monto en la ventana, y
    el número de cuota (N/M) como discriminador fuerte para tarjetas.

    Resultado de cada match:
      - Gana el gasto-PDF (queda como 'Conciliado').
      - Hereda del scraper según db.heredar_del_scraper (categoría, nombre
        editado, persona, vínculo de transferencia y partes).
      - Si la descripción del PDF es genérica y la del scraper es específica, se
        copia la específica al gasto-PDF (la mejor descripción gana).
      - Se borra el gasto-scraper y su movimiento_raw pasa a 'matched'.

    Matching uno-a-uno: cada gasto-PDF y cada gasto-scraper se usan a lo sumo una
    vez, para no colapsar N transacciones del mismo monto en una sola.

    Devuelve la cantidad de duplicados de scraper eliminados.
    """
    import difflib
    import re
    from datetime import datetime, timedelta

    from db import misma_cuota

    _CUOTA_RE = re.compile(r"\b(\d{1,2}/\d{1,3})\b")

    if not pdf_records:
        return 0

    _eff_descs, _eff_prefixes = _load_dedup_config()

    eliminated = 0
    used_pdf_ids:     set[int] = set()
    used_scraper_ids: set[int] = set()

    for rec in pdf_records:
        try:
            fecha_dt = datetime.fromisoformat(str(rec["fecha"]))
        except Exception:
            continue

        date_from = (fecha_dt - timedelta(days=5)).strftime("%Y-%m-%d")
        date_to   = (fecha_dt + timedelta(days=5)).strftime("%Y-%m-%d")
        monto     = float(rec["monto"])
        moneda    = rec.get("moneda", "ARS")
        desc_pdf  = str(rec.get("descripcion", "")).lower().strip()
        cuota_pdf = _CUOTA_RE.search(desc_pdf)

        with _conn() as conn:
            # Gasto-PDF: el más reciente que NO es del scraper, que matchee y no
            # haya sido usado ya por otra fila del PDF (one-to-one).
            pdf_rows = conn.execute(
                """SELECT id, categoria, categoria_fuente, descripcion FROM gastos
                   WHERE fuente=? AND moneda=?
                     AND ABS(CAST(monto AS REAL) - ?) < 0.02
                     AND fecha BETWEEN ? AND ?
                     AND (archivo_origen IS NULL OR archivo_origen != 'scraper')
                   ORDER BY id DESC""",
                (fuente, moneda, monto, date_from, date_to),
            ).fetchall()
            pdf_gasto = next((r for r in pdf_rows if r["id"] not in used_pdf_ids), None)
            if not pdf_gasto:
                continue
            pdf_gasto_id   = pdf_gasto["id"]
            pdf_desc_raw   = str(pdf_gasto["descripcion"] or "").strip()

            # Gastos con archivo_origen='scraper' que matcheen la misma transacción
            scraper_candidates = conn.execute(
                """SELECT g.id AS gasto_id, g.fecha, g.descripcion, g.categoria,
                          g.categoria_fuente, m.id AS raw_id
                   FROM gastos g
                   JOIN movimientos_raw m ON m.gasto_id = g.id
                   WHERE g.fuente=? AND g.moneda=?
                     AND ABS(CAST(g.monto AS REAL) - ?) < 0.02
                     AND g.fecha <= ?
                     AND g.archivo_origen = 'scraper'
                     AND m.estado = 'imported'
                     AND g.id != ?""",
                (fuente, moneda, monto, date_to, pdf_gasto_id),
            ).fetchall()
            scraper_candidates = [
                sc for sc in scraper_candidates
                if str(sc["fecha"])[:10] >= date_from
                or misma_cuota(sc["descripcion"], sc["fecha"], pdf_desc_raw, rec["fecha"])]

            # Elegir el mejor candidato: descartar cuota distinta y, entre los que
            # quedan, el de mayor similitud de descripción (desempate, no gate).
            best       = None
            best_ratio = -1.0
            for sc in scraper_candidates:
                if sc["gasto_id"] in used_scraper_ids:
                    continue
                desc_sc  = str(sc["descripcion"]).lower().strip()
                cuota_sc = _CUOTA_RE.search(desc_sc)
                # Tie-breaker: si ambos tienen N/M y son distintos → no es el mismo gasto
                if cuota_sc and cuota_pdf and cuota_sc.group(1) != cuota_pdf.group(1):
                    continue
                ratio = difflib.SequenceMatcher(None, desc_sc, desc_pdf).ratio()
                if ratio > best_ratio:
                    best, best_ratio = sc, ratio
            if best is None:
                continue

            sc = best
            used_pdf_ids.add(pdf_gasto_id)
            used_scraper_ids.add(sc["gasto_id"])

            # Categoría, nombre editado, persona, vínculo y partes: la misma regla
            # que la fusión de la solapa Duplicados.
            from db import heredar_del_scraper
            heredar_del_scraper(conn, sc["gasto_id"], pdf_gasto_id)

            # La mejor descripción gana: si la del PDF es genérica/temporal y la del
            # scraper es específica, se copia la del scraper al gasto-PDF.
            sc_desc_raw = str(sc["descripcion"] or "").strip()
            if (sc_desc_raw
                    and _is_generic(pdf_desc_raw, _eff_descs, _eff_prefixes)
                    and not _is_generic(sc_desc_raw, _eff_descs, _eff_prefixes)):
                conn.execute(
                    "UPDATE gastos SET descripcion=? WHERE id=?",
                    (sc_desc_raw, pdf_gasto_id),
                )
                logger.info(
                    "[consolidate] %s: descripción '%s' copiada del scraper al PDF gasto id=%d",
                    fuente, sc_desc_raw[:40], pdf_gasto_id,
                )

            # PDF gana: borrar gasto scraper, raw pasa a matched
            conn.execute("DELETE FROM gastos WHERE id=?", (sc["gasto_id"],))
            conn.execute(
                "UPDATE movimientos_raw SET estado='matched', gasto_id=? WHERE id=?",
                (pdf_gasto_id, sc["raw_id"]),
            )
            eliminated += 1
            logger.info(
                "[consolidate] %s: scraper gasto id=%d eliminado → raw id=%d matched con PDF gasto id=%d (ratio=%.2f)",
                fuente, sc["gasto_id"], sc["raw_id"], pdf_gasto_id, best_ratio,
            )

    return eliminated


def importar_a_gastos(
    raw_id: int,
    categoria: Optional[str] = None,
    archivo_origen: str = "scraper",
) -> Optional[int]:
    """
    Mueve un movimiento_raw (unmatched) a la tabla gastos.
    Devuelve el nuevo gasto_id, o None si el raw_id no existe / ya fue procesado.
    Pasar archivo_origen='manual' para que el gasto sea borrable desde la UI.
    """
    with _conn() as conn:
        raw = conn.execute(
            "SELECT * FROM movimientos_raw WHERE id=? AND estado='unmatched'",
            (raw_id,),
        ).fetchone()
        if not raw:
            return None

        # ── Resolución de usuario ──────────────────────────────────────────
        # Prioridad: 1) usuario explícito en raw_data → 2) mapeo titular de
        # tarjeta (raw_data.cardholder → persona) → 3) default por fuente.
        usuario = None
        rd: dict = {}
        if raw["raw_data"]:
            try:
                rd = json.loads(raw["raw_data"]) or {}
            except Exception:
                rd = {}

        # 1ra prioridad: usuario explícito que el scraper haya guardado.
        u = (rd.get("usuario") or "").strip()
        if u:
            usuario = u

        # Config de usuarios (compartida por las prioridades 2 y 3).
        ucfg: dict = {}
        if usuario is None:
            try:
                from user_config import read_user_config
                ucfg = read_user_config()
            except Exception:
                ucfg = {}

        # 2da prioridad: mapeo titular de tarjeta → persona (Config → Usuarios).
        # Permite que tarjetas con varios titulares (ej. AMEX adicionales)
        # asignen la persona correcta según el cardholder del movimiento.
        if usuario is None:
            ch = (rd.get("cardholder") or "").strip()
            if ch:
                mapped = (ucfg.get("cardholder_usuario", {}) or {}).get(ch)
                if mapped and str(mapped).strip():
                    usuario = str(mapped).strip()

        # 3ra prioridad: default de user_config.fuente_usuario[fuente]. Esto
        # garantiza que TODOS los gastos importados por un scraper tengan un
        # usuario asignado (no NULL).
        if usuario is None:
            usuario = (ucfg.get("fuente_usuario", {}) or {}).get(raw["fuente"]) or None

        cur = conn.execute(
            """INSERT INTO gastos
               (fecha, descripcion, monto, moneda, fuente,
                categoria, categoria_fuente, archivo_origen, usuario)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                raw["fecha"],
                raw["descripcion"],
                raw["monto"],
                raw["moneda"],
                raw["fuente"],
                categoria or None,
                "regla" if categoria else None,
                archivo_origen,
                usuario,
            ),
        )
        new_id = cur.lastrowid
        conn.execute(
            "UPDATE movimientos_raw SET estado='imported', gasto_id=? WHERE id=?",
            (new_id, raw_id),
        )
    return new_id


def list_cardholders() -> list[str]:
    """
    Titulares de tarjeta distintos (raw_data.cardholder) presentes en
    movimientos_raw, ordenados alfabéticamente. Sirve para poblar el mapeo
    cardholder → persona en la UI (Config → Usuarios) sin tipearlos a mano.
    """
    seen: set[str] = set()
    with _conn() as conn:
        rows = conn.execute(
            "SELECT raw_data FROM movimientos_raw "
            "WHERE raw_data LIKE '%cardholder%'"
        ).fetchall()
    for r in rows:
        try:
            ch = (json.loads(r["raw_data"] or "{}").get("cardholder") or "").strip()
        except Exception:
            ch = ""
        if ch:
            seen.add(ch)
    return sorted(seen)
