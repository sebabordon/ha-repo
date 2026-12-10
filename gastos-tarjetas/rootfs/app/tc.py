"""
Tipo de cambio dólar — fetch desde dolarapi.com, caché diario.

Sync (httpx.Client) para uso dentro de scrapers (thread pool).
"""
import logging
from datetime import date
from typing import Optional

logger = logging.getLogger(__name__)

_CACHE: dict = {}   # (tipo, date) → float

_TIPO_ALIAS = {
    "tarjeta": "tarjeta",
    "oficial": "oficial",
    "blue":    "blue",
}

_BASE_URL = "https://dolarapi.com/v1/dolares"


def fetch_tc_dolar(tipo: str = "tarjeta") -> Optional[float]:
    """
    Retorna el TC venta del dólar para el tipo dado (tarjeta/oficial/blue).
    Cachea el valor por tipo+día para no llamar la API en cada transacción.
    Devuelve None si la API no responde (nunca lanza excepción).
    """
    tipo = _TIPO_ALIAS.get(tipo, "tarjeta")
    key  = (tipo, date.today())
    if key in _CACHE:
        return _CACHE[key]
    try:
        import httpx
        with httpx.Client(timeout=8) as client:
            r = client.get(f"{_BASE_URL}/{tipo}")
            r.raise_for_status()
            data = r.json()
            tc = float(data.get("venta") or data.get("compra") or 0) or None
            if tc:
                _CACHE[key] = tc
            return tc
    except Exception as exc:
        logger.warning("[tc] fetch_tc_dolar(%s) failed: %s", tipo, exc)
        return None


# ── Histórico: el dólar de cada fecha ─────────────────────────────────────────
# argentinadatos.com publica la serie diaria (compra/venta) de cada tipo. Se baja
# una vez por día y tipo; los días sin cotización (fines de semana, feriados)
# toman la del último día hábil anterior.

_HIST_URL = "https://api.argentinadatos.com/v1/cotizaciones/dolares"
_HIST: dict = {}   # (tipo, date) → (fechas ordenadas, {fecha: venta})


def tipo_configurado() -> str:
    """El tipo de dólar elegido en Config (tarjeta/oficial/blue)."""
    try:
        from user_config import read_user_config, config_default
        t = read_user_config().get("tc_dolar_tipo") or config_default("tc_dolar_tipo") or "tarjeta"
    except Exception:
        t = "tarjeta"
    return _TIPO_ALIAS.get(t, "tarjeta")


def _historico(tipo: str):
    tipo = _TIPO_ALIAS.get(tipo, "tarjeta")
    key = (tipo, date.today())
    if key in _HIST:
        return _HIST[key]
    try:
        import httpx
        with httpx.Client(timeout=15) as client:
            r = client.get(f"{_HIST_URL}/{tipo}")
            r.raise_for_status()
            serie = {}
            for d in r.json():
                f = str(d.get("fecha") or "")[:10]
                v = d.get("venta") or d.get("compra")
                if f and v:
                    serie[f] = float(v)
    except Exception as exc:
        logger.warning("[tc] histórico %s no disponible: %s", tipo, exc)
        return None
    if not serie:
        return None
    _HIST[key] = (sorted(serie), serie)
    return _HIST[key]


def tc_de_fecha(fecha: str, tipo: Optional[str] = None) -> Optional[float]:
    """
    Dólar `tipo` (venta) del día `fecha` (YYYY-MM-DD...). Sin cotización ese día,
    la del último día anterior que la tenga; posterior a la serie, la de hoy.
    None si no hay datos (nunca lanza).
    """
    import bisect
    tipo = _TIPO_ALIAS.get(tipo or tipo_configurado(), "tarjeta")
    f = str(fecha or "")[:10]
    h = _historico(tipo)
    if h and f:
        fechas, serie = h
        if f in serie:
            return serie[f]
        if f <= fechas[-1]:
            i = bisect.bisect_right(fechas, f) - 1
            return serie[fechas[i]] if i >= 0 else None
    return fetch_tc_dolar(tipo)
