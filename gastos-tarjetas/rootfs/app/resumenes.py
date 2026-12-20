"""
Archivos de los resúmenes importados (PDF/XLSX/CSV), por usuario y cuenta.

Viven en <datos del usuario>/resumenes/<fuente>/ y se referencian desde
`importaciones.archivo_path` (ruta relativa a `resumenes/`). Todas las funciones
usan el usuario del contexto actual (userctx).
"""
import logging
import os
import re
from datetime import date

from db import _conn
from user_config import read_user_config, write_user_config, config_default
from userctx import get_db_path

logger = logging.getLogger(__name__)

PURGA_CADA_DIAS = 15


def _base() -> str:
    return os.path.join(os.path.dirname(get_db_path()), "resumenes")


def _cfg(clave: str):
    valor = read_user_config().get(clave)
    return config_default(clave) if valor is None else valor


def ruta(relativa: str) -> str | None:
    """Ruta absoluta de un archivo guardado, o None si no existe o sale de `resumenes/`
    (el valor viene de la DB, que puede haberse restaurado desde un backup ajeno)."""
    if not relativa:
        return None
    base = os.path.realpath(_base())
    full = os.path.realpath(os.path.join(base, relativa))
    if os.path.commonpath([base, full]) != base or not os.path.isfile(full):
        return None
    return full


def _ultima(conn, fuente: str, archivo: str):
    return conn.execute(
        "SELECT id, archivo_path, archivo_purgado FROM importaciones "
        "WHERE fuente=? AND archivo=? ORDER BY id DESC LIMIT 1",
        (fuente, archivo),
    ).fetchone()


def falta(fuente: str, archivo: str) -> bool:
    """True si el resumen ya está importado pero todavía no se guardó su archivo.
    Los purgados no cuentan: no se vuelven a bajar."""
    if not _cfg("guardar_resumenes"):
        return False
    with _conn() as conn:
        row = _ultima(conn, fuente, archivo)
    return bool(row) and not row["archivo_purgado"] and not ruta(row["archivo_path"])


def guardar(fuente: str, archivo: str, contenido: bytes, log_fn=None) -> None:
    """Guarda el archivo de una importación ya registrada. Nunca hace fallar al que llama."""
    try:
        if not contenido or not falta(fuente, archivo):
            return
        with _conn() as conn:
            row = _ultima(conn, fuente, archivo)
        limpio = lambda s: re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("._") or "archivo"
        relativa = os.path.join(limpio(fuente), f"{row['id']}_{limpio(archivo)[-120:]}")
        destino = os.path.join(_base(), relativa)
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(destino + ".tmp", "wb") as f:
            f.write(contenido)
        os.replace(destino + ".tmp", destino)
        with _conn() as conn:
            conn.execute("UPDATE importaciones SET archivo_path=? WHERE id=?", (relativa, row["id"]))
        if log_fn:
            log_fn(f"  [resumen] archivo guardado: {archivo}")
    except Exception as exc:
        logger.warning("[resumenes] no pude guardar %s: %s", archivo, exc)
        if log_fn:
            log_fn(f"  [resumen] no pude guardar {archivo}: {exc}")


def borrar_huerfanos() -> int:
    """Borra los archivos que ya no referencia ninguna importación."""
    base = _base()
    if not os.path.isdir(base):
        return 0
    with _conn() as conn:
        usados = {r[0] for r in conn.execute(
            "SELECT archivo_path FROM importaciones WHERE archivo_path IS NOT NULL")}
    borrados = 0
    for root, _dirs, files in os.walk(base):
        for fn in files:
            full = os.path.join(root, fn)
            if os.path.relpath(full, base) not in usados:
                os.unlink(full)
                borrados += 1
    return borrados


def purgar(meses: int, hoy: date | None = None) -> int:
    """Borra los archivos de resúmenes de hace más de `meses` meses (0 = nunca).
    La importación y sus movimientos quedan."""
    if meses <= 0:
        return 0
    hoy = hoy or date.today()
    total = hoy.year * 12 + hoy.month - 1 - meses
    limite = f"{total // 12:04d}-{total % 12 + 1:02d}"
    with _conn() as conn:
        viejos = conn.execute(
            "SELECT id, archivo_path FROM importaciones WHERE archivo_path IS NOT NULL "
            "AND COALESCE(mes_resumen, substr(fecha_import, 1, 7)) < ?",
            (limite,),
        ).fetchall()
        for r in viejos:
            full = ruta(r["archivo_path"])
            if full:
                os.unlink(full)
            conn.execute(
                "UPDATE importaciones SET archivo_path=NULL, archivo_purgado=1 WHERE id=?", (r["id"],))
    return len(viejos)


def purgar_si_toca() -> None:
    """Purga como mucho una vez cada PURGA_CADA_DIAS (sobrevive a los reinicios)."""
    cfg = read_user_config()
    hoy = date.today()
    try:
        if (hoy - date.fromisoformat(cfg.get("resumenes_ultima_purga", ""))).days < PURGA_CADA_DIAS:
            return
    except ValueError:
        pass
    n = purgar(int(_cfg("resumenes_conservar_meses")), hoy)
    cfg = read_user_config()
    cfg["resumenes_ultima_purga"] = hoy.isoformat()
    write_user_config(cfg)
    if n:
        logger.info("[resumenes] purgados %d archivos viejos", n)


def purgar_todos_los_usuarios() -> None:
    from userctx import _user_data_dir
    from db import init_db
    root = os.environ.get("DATA_DIR", "/data")
    dirs = [os.path.join(root, d) for d in (os.listdir(root) if os.path.isdir(root) else [])]
    dirs = [d for d in dirs if os.path.exists(os.path.join(d, "gastos.db"))] or [root]
    for data_dir in dirs:
        if not os.path.exists(os.path.join(data_dir, "gastos.db")):
            continue
        token = _user_data_dir.set(data_dir)
        try:
            init_db()
            purgar_si_toca()
        except Exception as exc:
            logger.warning("[resumenes] purga falló en %s: %s", data_dir, exc)
        finally:
            _user_data_dir.reset(token)
