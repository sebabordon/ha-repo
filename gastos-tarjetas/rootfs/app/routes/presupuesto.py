import math
import re
import functools
import logging
import time
from typing import Optional
from fastapi import APIRouter, Request, Query, HTTPException
from auth import require_auth
from db import (
    get_presupuestos, save_presupuestos, stats_presupuesto_vs_actual, presup_anual_activo,
    get_presupuestos_usuario, save_presupuestos_usuario, stats_presupuesto_usuario_vs_actual,
    stats_presupuesto_anual, guardar_presupuesto_celda, ingresos_periodo,
    stats_presupuesto_usuario_anual,
    conexion_compartida, indexar_gastos_por_periodo,
)
from user_config import read_user_config, config_default

router = APIRouter()


def _get_tc_actual() -> Optional[float]:
    """Fetch current USD TC using the configured tipo. Never raises."""
    try:
        from user_config import read_user_config, config_default
        from tc import fetch_tc_dolar
        cfg  = read_user_config()
        tipo = cfg.get("tc_dolar_tipo") or config_default("tc_dolar_tipo") or "tarjeta"
        return fetch_tc_dolar(tipo)
    except Exception:
        return None


def _completar_tc_usd() -> None:
    """Los gastos en dólares sin dólar guardado toman el de su fecha. Nunca lanza."""
    try:
        from db import completar_tc_usd
        completar_tc_usd()
    except Exception as exc:
        import logging
        logging.getLogger(__name__).warning("[tc] completar_tc_usd: %s", exc)


def _una_conexion(f):
    """La ruta entera con una sola conexión; si tarda más de 1 s, queda en el log."""
    @functools.wraps(f)
    def envuelta(*a, **k):
        t = time.perf_counter()
        try:
            with conexion_compartida():
                return f(*a, **k)
        finally:
            s = time.perf_counter() - t
            if s > 1:
                logging.getLogger(__name__).info("[lento] %s: %.1f s", f.__name__, s)
    return envuelta


@router.get("/presupuesto")
@_una_conexion
def get_presupuesto(
    request: Request,
    mes: Optional[str] = Query(None),
):
    require_auth(request)
    _completar_tc_usd()
    items     = get_presupuestos(mes)
    tc_actual = _get_tc_actual()
    if mes:
        vs_actual = stats_presupuesto_vs_actual(mes, tc_actual=tc_actual)
        return {"items": items, "vs_actual": vs_actual, "tc_actual": tc_actual,
                "anual_activo": presup_anual_activo()}
    return {"items": items, "vs_actual": [], "tc_actual": tc_actual,
            "anual_activo": presup_anual_activo()}


@router.put("/presupuesto")
def put_presupuesto(body: dict, request: Request):
    require_auth(request)
    items = body.get("items", [])
    save_presupuestos(items, body.get("mes") or None)
    return {"ok": True, "guardados": len(items)}


@router.get("/presupuesto/anual")
@_una_conexion
def get_presupuesto_anual(
    request: Request,
    anio: int = Query(..., ge=2000, le=2100),
):
    require_auth(request)
    _completar_tc_usd()
    tc_actual = _get_tc_actual()
    indexar_gastos_por_periodo()
    data = stats_presupuesto_anual(anio, tc_actual)
    # Los mismos ingresos que usa Hoy: las categorías elegidas en Config.
    cats = (read_user_config().get("hoy_ingresos_categorias")
            or config_default("hoy_ingresos_categorias"))
    data["ingresos"] = [ingresos_periodo(m, list(cats), tc_actual=tc_actual) for m in data["meses"]]
    data["personas"] = stats_presupuesto_usuario_anual(anio, tc_actual)
    return {**data, "tc_actual": tc_actual}


@router.put("/presupuesto/celda")
def put_presupuesto_celda(body: dict, request: Request):
    require_auth(request)
    categoria = str(body.get("categoria") or "").strip()
    mes = str(body.get("mes") or "")
    moneda = body.get("moneda") or "ARS"
    alcance = body.get("alcance")
    persona = bool(body.get("persona"))   # `categoria` trae el nombre de la persona
    try:
        monto = float(body.get("monto"))
    except (TypeError, ValueError):
        monto = -1.0
    if (not categoria or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", mes)
            or moneda not in (("ARS",) if persona else ("ARS", "USD")) or alcance not in ("mes", "desde")
            or not math.isfinite(monto) or monto < 0):
        raise HTTPException(422, "Datos de presupuesto inválidos")
    try:
        guardar_presupuesto_celda(categoria, mes, monto, moneda, alcance == "mes", persona)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True}


@router.get("/presupuesto/usuario")
@_una_conexion
def get_presupuesto_usuario(
    request: Request,
    mes: Optional[str] = Query(None),
):
    require_auth(request)
    _completar_tc_usd()
    items = get_presupuestos_usuario(mes)
    if mes:
        vs_actual = stats_presupuesto_usuario_vs_actual(mes, tc_actual=_get_tc_actual())
        return {"items": items, "vs_actual": vs_actual}
    return {"items": items, "vs_actual": []}


@router.put("/presupuesto/usuario")
def put_presupuesto_usuario(body: dict, request: Request):
    require_auth(request)
    items = body.get("items", [])
    save_presupuestos_usuario(items, body.get("mes") or None)
    return {"ok": True, "guardados": len(items)}
