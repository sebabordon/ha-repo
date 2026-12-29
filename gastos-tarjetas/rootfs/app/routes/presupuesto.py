from typing import Optional
from fastapi import APIRouter, Request, Query
from auth import require_auth
from db import (
    get_presupuestos, save_presupuestos, stats_presupuesto_vs_actual, presup_anual_activo,
    get_presupuestos_usuario, save_presupuestos_usuario, stats_presupuesto_usuario_vs_actual,
)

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


@router.get("/presupuesto")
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


@router.get("/presupuesto/usuario")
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
