"""
Pagos / vencimientos manuales (feature b2).

CRUD de pagos que no se scrapean (servicios, alquiler, expensas...). Entran al
mismo notifier de antelación que los vencimientos de tarjeta (ver
vencimiento_notifier.py). Todo per-usuario vía el contexto del request.
"""
from datetime import date

from fastapi import APIRouter, Request, HTTPException

from auth import require_auth

router = APIRouter()

_RECURRENCIAS = ("unico", "mensual", "bimestral", "trimestral")


def _valid_fecha(s: str) -> str:
    try:
        return date.fromisoformat(str(s)[:10]).isoformat()
    except (TypeError, ValueError):
        raise HTTPException(400, "fecha_vencimiento inválida (usá YYYY-MM-DD)")


@router.get("/vencimientos-proximos")
def get_vencimientos_proximos(request: Request, dias: int = 30):
    """Pendientes (tarjetas + pagos manuales) a vencer en los próximos N días,
    más los ya vencidos sin pagar. Alimenta la lista de la home."""
    require_auth(request)
    from db import list_vencimientos_proximos, contar_pagos_pendientes
    return {"items": list_vencimientos_proximos(max(0, min(int(dias), 120))),
            "pendientes": contar_pagos_pendientes()}   # número del ícono de la app


@router.get("/pagos")
def get_pagos(request: Request, estado: str = ""):
    require_auth(request)
    from db import list_pagos, find_pago_gasto_matches, sync_auto_montos
    pagos = list_pagos(estado or None)
    from db import _conn
    for p in pagos:
        p["matches"] = find_pago_gasto_matches(p) if p.get("estado") == "pendiente" else []
        # Pagado solo (match exacto): con qué movimiento, para mostrarlo.
        if p.get("estado") == "pagado" and p.get("gasto_id"):
            with _conn() as conn:
                g = conn.execute("SELECT fecha, descripcion, fuente FROM gastos WHERE id = ?",
                                 (p["gasto_id"],)).fetchone()
            p["pagado_con"] = dict(g) if g else None
    sync_auto_montos(pagos)
    return {"pagos": pagos}


@router.post("/pagos")
def post_pago(body: dict, request: Request):
    require_auth(request)
    from db import add_pago
    desc = str(body.get("descripcion", "")).strip()
    if not desc:
        raise HTTPException(400, "Falta la descripción.")
    fecha = _valid_fecha(body.get("fecha_vencimiento", ""))
    try:
        monto = float(body["monto"]) if body.get("monto") not in (None, "") else None
    except (TypeError, ValueError):
        raise HTTPException(400, "monto inválido")
    moneda = "USD" if str(body.get("moneda", "ARS")).upper() == "USD" else "ARS"
    recur  = body.get("recurrencia") if body.get("recurrencia") in _RECURRENCIAS else "unico"
    fin    = _valid_fecha(body["fecha_fin"]) if body.get("fecha_fin") else ""
    pid = add_pago(desc, monto, moneda, fecha, recur,
                   str(body.get("categoria", "")).strip(), fin,
                   bool(body.get("auto_monto")))
    return {"id": pid}


@router.put("/pagos/{pago_id}")
def put_pago(pago_id: int, body: dict, request: Request):
    require_auth(request)
    from db import update_pago
    fields: dict = {}
    if "descripcion" in body:
        d = str(body["descripcion"]).strip()
        if not d:
            raise HTTPException(400, "La descripción no puede quedar vacía.")
        fields["descripcion"] = d
    if "monto" in body:
        try:
            fields["monto"] = float(body["monto"]) if body["monto"] not in (None, "") else None
        except (TypeError, ValueError):
            raise HTTPException(400, "monto inválido")
    if "moneda" in body:
        fields["moneda"] = "USD" if str(body["moneda"]).upper() == "USD" else "ARS"
    if "fecha_vencimiento" in body:
        fields["fecha_vencimiento"] = _valid_fecha(body["fecha_vencimiento"])
    if "recurrencia" in body:
        fields["recurrencia"] = body["recurrencia"] if body["recurrencia"] in _RECURRENCIAS else "unico"
    if "categoria" in body:
        fields["categoria"] = str(body["categoria"]).strip()
    if "fecha_fin" in body:
        fields["fecha_fin"] = _valid_fecha(body["fecha_fin"]) if body["fecha_fin"] else None
    if "auto_monto" in body:
        fields["auto_monto"] = 1 if body["auto_monto"] else 0
    if "estado" in body and body["estado"] in ("pendiente", "pagado"):
        fields["estado"] = body["estado"]
    if "pagado_informado" in body:
        # "Pagado, a confirmar": la fecha en que el usuario lo dio por pagado (o null)
        fields["pagado_informado"] = _valid_fecha(body["pagado_informado"]) if body["pagado_informado"] else None
    update_pago(pago_id, fields)
    return {"ok": True}


@router.post("/pagos/{pago_id}/pagar")
def pagar_pago(pago_id: int, request: Request):
    require_auth(request)
    from db import mark_pago_pagado
    nuevo = mark_pago_pagado(pago_id, regenerate=True)
    return {"ok": True, "siguiente": nuevo}


@router.post("/pagos/{pago_id}/finalizar")
def finalizar_pago(pago_id: int, request: Request):
    """Cierra la serie (marca pagado sin regenerar el mes siguiente)."""
    require_auth(request)
    from db import mark_pago_pagado
    mark_pago_pagado(pago_id, regenerate=False)
    return {"ok": True}


@router.delete("/pagos/{pago_id}")
def del_pago(pago_id: int, request: Request):
    require_auth(request)
    from db import delete_pago
    delete_pago(pago_id)
    return {"ok": True}
