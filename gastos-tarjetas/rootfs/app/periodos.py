"""
Ciclo de cobro: cada período (YYYY-MM) empieza el día en que cobraste el sueldo
del mes anterior y termina el día antes del próximo cobro.

De dónde sale el inicio de cada período, en este orden:
  1. «a mano»: la fecha que puso el usuario en Config (tabla periodos_cobro,
     origen 'manual'). Siempre gana.
  2. «sueldo»: el primer cobro real (crédito en ARS en la categoría del sueldo o
     sus subcategorías, sin los menores al mínimo). Cada cobro se asigna al
     período cuya fecha de regla le queda más cerca: el del 18-dic abre enero
     (la regla de enero es ~30-dic), el del 2-dic (atrasado) abre diciembre.
     Si el sueldo llega partido, abre el período el primero.
  3. «regla»: el N-ésimo día hábil contando desde el fin del mes anterior
     (2 = anteúltimo), salteando sábados, domingos y feriados (ArgentinaDatos).

Historia: los inicios ya pasados se guardan en periodos_cobro y no se recalculan
(salvo que aparezca el cobro real o el usuario los cambie), así un feriado que
no se pudo bajar o un cambio de la regla no reescribe los meses viejos.
"""
import json
import logging
import threading
import time
import urllib.request
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone

logger = logging.getLogger(__name__)

# ── Feriados ─────────────────────────────────────────────────────────────────
_FER_URL = "https://api.argentinadatos.com/v1/feriados/{}"
_feriados: dict[int, frozenset] = {}     # año → fechas (bajado bien)
_fer_fallo: dict[int, float] = {}        # año → cuándo falló (reintenta a las 6 h)
_fer_lock = threading.Lock()


def feriados(anio: int, permitir_red: bool = True) -> frozenset | None:
    """Feriados nacionales del año, o None si todavía no se pudieron bajar."""
    if anio in _feriados:
        return _feriados[anio]
    if not permitir_red or time.time() - _fer_fallo.get(anio, 0) < 6 * 3600:
        return None
    with _fer_lock:
        if anio in _feriados:
            return _feriados[anio]
        try:
            req = urllib.request.Request(_FER_URL.format(anio), headers={"User-Agent": "SnapBudget"})
            with urllib.request.urlopen(req, timeout=4) as r:
                datos = json.loads(r.read().decode())
            fechas = frozenset(date.fromisoformat(d["fecha"][:10]) for d in datos if d.get("fecha"))
            _feriados[anio] = fechas
            return fechas
        except Exception as e:
            _fer_fallo[anio] = time.time()
            logger.warning(f"[periodos] no se pudieron bajar los feriados {anio}: {e}")
            return None


def precargar_feriados() -> None:
    """Baja (en otro thread) los feriados de este año y el que viene."""
    hoy = date.today()
    def _bajar():
        for a in (hoy.year - 1, hoy.year, hoy.year + 1):
            feriados(a)
    threading.Thread(target=_bajar, daemon=True, name="feriados").start()


# ── Regla ────────────────────────────────────────────────────────────────────
def _mes_sig(ym: str, n: int = 1) -> str:
    y, m = int(ym[:4]), int(ym[5:7]) + n
    while m > 12: y, m = y + 1, m - 12
    while m < 1: y, m = y - 1, m + 12
    return f"{y:04d}-{m:02d}"


def dia_habil_desde_fin(ym: str, n: int, permitir_red: bool = True) -> tuple[date, bool]:
    """N-ésimo día hábil del mes `ym` contando desde el último (1 = último).
    Devuelve (fecha, con_feriados): False si no hubo lista de feriados."""
    y, m = int(ym[:4]), int(ym[5:7])
    d = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    fer = feriados(y, permitir_red)
    k = 0
    while True:
        if d.weekday() < 5 and (fer is None or d not in fer):
            k += 1
            if k >= max(1, n):
                return d, fer is not None
        d -= timedelta(days=1)


# ── Cálculo ──────────────────────────────────────────────────────────────────
def calcular(n_habil: int, minimo: float, sueldos: list, guardados: dict,
             desde_ym: str, hasta_ym: str, hoy: date, permitir_red: bool = True) -> dict:
    """
    Inicio de cada período entre desde_ym y hasta_ym.

    sueldos: [(gasto_id, fecha 'YYYY-MM-DD', monto positivo)], cualquier orden.
    guardados: {período: {"inicio", "origen", "gasto_id"}} de la tabla.
    Devuelve {período: {"inicio": date, "origen", "gasto_id", "regla": date, "fijo": bool}}
    donde "fijo" = la regla se calculó sin feriados (no conviene guardarla).
    """
    labels = []
    ym = desde_ym
    while ym <= hasta_ym:
        labels.append(ym); ym = _mes_sig(ym)
    regla, con_fer = {}, {}
    for L in labels:
        regla[L], con_fer[L] = dia_habil_desde_fin(_mes_sig(L, -1), n_habil, permitir_red)

    # Cada cobro, al período cuya regla le queda más cerca.
    por_periodo: dict[str, list] = {}
    for gid, f, monto in sueldos:
        try:
            d = date.fromisoformat(str(f)[:10])
        except ValueError:
            continue
        L = min(labels, key=lambda x: abs((regla[x] - d).days)) if labels else None
        if L is None or abs((regla[L] - d).days) > 45:
            continue
        por_periodo.setdefault(L, []).append((d, gid, float(monto)))
    detectado = {}
    for L, cobros in por_periodo.items():
        # Mínimo: el de Config; sin mínimo, se ignoran los menores al 20 % del
        # mayor cobro del período (ajustes, reintegros sueltos).
        piso = minimo if minimo > 0 else 0.2 * max(c[2] for c in cobros)
        validos = sorted(c for c in cobros if c[2] >= piso)
        if validos:
            detectado[L] = validos[0]

    out = {}
    prev = None
    for L in labels:
        g = guardados.get(L)
        if g and g["origen"] == "manual":
            ini, origen, gid = g["inicio"], "manual", None
        elif L in detectado:
            ini, origen, gid = detectado[L][0], "sueldo", detectado[L][1]
        elif g and g["origen"] == "regla" and g["inicio"] <= hoy:
            ini, origen, gid = g["inicio"], "regla", None   # historia: no se recalcula
        else:
            ini, origen, gid = regla[L], "regla", None
        # Los inicios tienen que crecer; uno automático fuera de orden vuelve a la regla.
        if prev is not None and ini <= prev and origen != "manual":
            ini, origen, gid = max(regla[L], prev + timedelta(days=1)), "regla", None
        out[L] = {"inicio": ini, "origen": origen, "gasto_id": gid, "regla": regla[L],
                  "sin_feriados": not con_fer[L]}
        prev = ini
    return out


# ── Con la DB ────────────────────────────────────────────────────────────────
_cache: dict[str, tuple] = {}   # db path → (clave, ts, resultado)


def _cfg():
    from user_config import read_user_config
    cfg = read_user_config()
    activo = bool(cfg.get("periodo_activo", False))
    try:
        n = max(1, min(10, int(cfg.get("periodo_dia_habil", 2) or 2)))
    except Exception:
        n = 2
    cat = (cfg.get("periodo_sueldo_categoria") or "Sueldo").strip()
    try:
        minimo = max(0.0, float(cfg.get("periodo_sueldo_minimo") or 0))
    except Exception:
        minimo = 0.0
    return activo, n, cat, minimo


def periodos(forzar: bool = False) -> dict | None:
    """Inicios de los períodos (ver calcular), o None con el ciclo apagado.
    Cacheado por usuario; se revisa si cambió algo cada 2 s como mucho."""
    activo, n, cat, minimo = _cfg()
    if not activo:
        return None
    import db
    path = db.get_db_path()
    hoy = datetime.now(timezone(timedelta(hours=-3))).date()   # Argentina
    ent = _cache.get(path)
    if ent and not forzar and time.time() - ent[1] < 2 and ent[0][0] == (n, cat, minimo, hoy):
        return ent[2]
    children = db._get_categorias_children_map()
    cats = sorted({cat, *db._get_all_descendants(cat, children)})
    ph = ",".join("?" * len(cats))
    with db._conn() as conn:
        sueldos = [tuple(r) for r in conn.execute(
            f"SELECT id, substr(fecha,1,10), -CAST(monto AS REAL) FROM gastos "
            f"WHERE moneda='ARS' AND CAST(monto AS REAL) < 0 AND TRIM(categoria) IN ({ph}) "
            f"ORDER BY fecha, id", cats).fetchall()]
        guard_rows = conn.execute("SELECT mes, inicio, origen, gasto_id FROM periodos_cobro").fetchall()
        primera = conn.execute(
            "SELECT MIN(substr(fecha,1,10)) FROM gastos WHERE fecha IS NOT NULL AND fecha != ''").fetchone()[0]
    guardados = {r["mes"]: {"inicio": date.fromisoformat(r["inicio"]), "origen": r["origen"],
                            "gasto_id": r["gasto_id"]} for r in guard_rows}
    clave = ((n, cat, minimo, hoy), tuple(sueldos), tuple(sorted((k, str(v["inicio"]), v["origen"]) for k, v in guardados.items())), primera)
    if ent and not forzar and ent[0] == clave:
        _cache[path] = (clave, time.time(), ent[2])
        return ent[2]
    desde = (primera or hoy.isoformat())[:7]
    hasta = _mes_sig(hoy.strftime("%Y-%m"), 3)
    # Bajar feriados con una transacción abierta trabaría la DB: ahí se calcula
    # sin red (la regla sale sin feriados y no se guarda) y se reintenta después.
    red = not db.en_conexion()
    res = calcular(n, minimo, sueldos, guardados, desde, hasta, hoy, permitir_red=red)
    if red:
        _guardar_historia(res, guardados, hoy)
    _cache[path] = (clave, time.time(), res)
    return res


def _guardar_historia(res: dict, guardados: dict, hoy: date) -> None:
    """Guarda los inicios ya pasados que salieron del sueldo o de la regla."""
    import db
    filas = []
    for L, p in res.items():
        if p["origen"] == "manual" or p["inicio"] > hoy:
            continue
        if p["origen"] == "regla" and p["sin_feriados"]:
            continue
        g = guardados.get(L)
        if g and g["inicio"] == p["inicio"] and g["origen"] == p["origen"]:
            continue
        filas.append((L, p["inicio"].isoformat(), p["origen"], p["gasto_id"]))
    if not filas:
        return
    with db._conn() as conn:
        conn.executemany(
            "INSERT INTO periodos_cobro (mes, inicio, origen, gasto_id, actualizado) "
            "VALUES (?,?,?,?,datetime('now')) ON CONFLICT(mes) DO UPDATE SET "
            "inicio=excluded.inicio, origen=excluded.origen, gasto_id=excluded.gasto_id, "
            "actualizado=excluded.actualizado WHERE periodos_cobro.origen != 'manual'", filas)
        conn.commit()
    # El SELECT de la próxima vuelta ve las filas nuevas: forzar a recalcular la clave.
    _cache.pop(db.get_db_path(), None)


def poner_manual(mes: str, inicio: str | None) -> None:
    """Fija a mano el inicio de `mes` (None = volver a automático)."""
    import db
    with db._conn() as conn:
        if inicio:
            conn.execute(
                "INSERT INTO periodos_cobro (mes, inicio, origen, gasto_id, actualizado) "
                "VALUES (?,?,'manual',NULL,datetime('now')) ON CONFLICT(mes) DO UPDATE SET "
                "inicio=excluded.inicio, origen='manual', gasto_id=NULL, actualizado=excluded.actualizado",
                (mes, inicio))
        else:
            conn.execute("DELETE FROM periodos_cobro WHERE mes = ?", (mes,))
        conn.commit()
    _cache.pop(db.get_db_path(), None)


def _starts(res: dict) -> tuple[list, list]:
    labels = sorted(res)
    return [res[L]["inicio"].isoformat() for L in labels], labels


def mes_sql(col: str = "fecha") -> str | None:
    """CASE que mapea la fecha de `col` a su período, o None con el ciclo apagado."""
    res = periodos()
    if not res:
        return None
    inicios, labels = _starts(res)
    whens = " ".join(f"WHEN substr({col},1,10) >= '{i}' THEN '{L}'"
                     for i, L in reversed(list(zip(inicios, labels))))
    return f"CASE {whens} ELSE substr({col},1,7) END"


def periodo_de(fecha: str) -> str:
    res = periodos()
    if not res:
        return fecha[:7]
    inicios, labels = _starts(res)
    k = bisect_right(inicios, fecha[:10]) - 1
    return labels[k] if k >= 0 else fecha[:7]


def rango(L: str) -> tuple[date, date] | None:
    """(primer día, último día) del período L, o None si no está calculado."""
    res = periodos()
    if not res or L not in res:
        return None
    sig = _mes_sig(L)
    fin = res[sig]["inicio"] - timedelta(days=1) if sig in res else \
        dia_habil_desde_fin(L, _cfg()[1], permitir_red=False)[0] - timedelta(days=1)
    return res[L]["inicio"], fin
