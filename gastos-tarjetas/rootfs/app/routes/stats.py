from typing import Optional
from fastapi import APIRouter, Request, Query
from auth import require_auth
from db import (
    stats_by_category, stats_by_fuente, stats_by_usuario,
    stats_top_descriptions, stats_monthly_by_category, stats_forecast,
    stats_forecast_v2, list_vencimientos, stats_dia,
)

router = APIRouter()


@router.get("/stats")
def get_stats(
    request: Request,
    fuente:              Optional[str] = Query(None),
    usuario:             Optional[str] = Query(None),
    mes:                 Optional[str] = Query(None),
    meses:               int  = Query(6),
    moneda:              str  = Query('ARS'),
    excluir_especiales:  bool = Query(True),
    categoria:           Optional[str] = Query(None),
):
    require_auth(request)
    if moneda not in ('ARS', 'USD'):
        moneda = 'ARS'
    kw = dict(fuente=fuente, usuario=usuario, mes=mes, meses=meses, moneda=moneda,
              excluir_especiales=excluir_especiales, categoria=categoria)
    return {
        "by_category":         stats_by_category(**kw),
        "by_fuente":           stats_by_fuente(usuario=usuario, mes=mes, meses=meses, moneda=moneda, excluir_especiales=excluir_especiales, categoria=categoria),
        "by_usuario":          stats_by_usuario(fuente=fuente, mes=mes, meses=meses, moneda=moneda, excluir_especiales=excluir_especiales, categoria=categoria),
        "top_descriptions":    stats_top_descriptions(**kw),
        "monthly_by_category": stats_monthly_by_category(fuente=fuente, usuario=usuario, meses=meses, moneda=moneda, excluir_especiales=excluir_especiales, categoria=categoria),
    }


@router.get("/stats/ids")
def get_stats_ids(
    request: Request,
    fuente:              Optional[str] = Query(None),
    usuario:             Optional[str] = Query(None),
    mes:                 Optional[str] = Query(None),
    meses:               int  = Query(6),
    moneda:              str  = Query('ARS'),
    excluir_especiales:  bool = Query(True),
    categoria:           Optional[str] = Query(None),
    p_cat:               Optional[str] = Query(None),
    p_sub:               bool = Query(False),
    p_mes:               Optional[str] = Query(None),
    p_fuente:            Optional[str] = Query(None),
    p_usuario:           Optional[str] = Query(None),
    p_desc:              Optional[str] = Query(None),
    tipo:                str  = Query("egreso"),
):
    """Movimientos detrás de un punto de un gráfico (ver db.ids_de_grafico).
    p_sub=true suma las subcategorías de p_cat (porción de un padre)."""
    require_auth(request)
    from db import ids_de_grafico, _get_categorias_children_map, _get_all_descendants
    if moneda not in ('ARS', 'USD', ''):
        moneda = 'ARS'
    cats = None
    if p_cat:
        cats = [p_cat]
        if p_sub:
            cats += list(_get_all_descendants(p_cat, _get_categorias_children_map()))
    return {"ids": ids_de_grafico(fuente=fuente, usuario=usuario, mes=mes, meses=meses, moneda=moneda,
                                  excluir_especiales=excluir_especiales, categoria=categoria,
                                  p_cats=cats, p_mes=p_mes, p_fuente=p_fuente, p_usuario=p_usuario,
                                  p_desc=p_desc, tipo=tipo if tipo in ("ingreso", "todos") else "egreso")}


@router.get("/stats/vencimientos")
def get_vencimientos(request: Request):
    """Return the most-recent statement per fuente that has a fecha_venc."""
    require_auth(request)
    return {"vencimientos": list_vencimientos()}



@router.get("/stats/forecast")
def get_forecast(
    request: Request,
    meses:        int = Query(6),
    historico:    int = Query(6),
    exclude_cats: Optional[str] = Query(None),
    modo:         str = Query("regresion"),
):
    require_auth(request)
    excl = [c.strip() for c in exclude_cats.split(",") if c.strip()] if exclude_cats else None
    if modo == "presupuesto":
        from routes.presupuesto import _get_tc_actual
        return stats_forecast_v2(meses_futuro=meses, meses_historico=historico,
                                 exclude_income_cats=excl, tc_actual=_get_tc_actual())
    return stats_forecast(meses_futuro=meses, meses_historico=historico, exclude_income_cats=excl)


@router.get("/hoy/sin-categoria")
def get_hoy_sin_categoria(request: Request):
    """Tarjeta "Para categorizar" de Hoy: cuántos movimientos no tienen
    categoría (mismo criterio que el filtro "Sin categoría" de Movimientos) y
    los 5 más recientes, con los campos que usa el panel de edición."""
    require_auth(request)
    from db import list_gastos
    todos = list_gastos(sin_categoria=True)
    return {"total": len(todos), "items": todos[:5]}


@router.get("/hoy")
def get_hoy(request: Request, periodo: Optional[str] = Query(None)):
    """Datos de la solapa Hoy: el período en curso (con el ciclo de cobro, si
    está activo), cuántos días van y los totales del presupuesto del período,
    sumados igual que la tabla de Presupuesto (solo categorías de primer nivel).
    Con `periodo` (YYYY-MM, anterior al actual) da los de ese período, cerrado."""
    require_auth(request)
    from datetime import datetime, timedelta, timezone, date
    import re
    from db import _periodo_de_fecha, stats_presupuesto_vs_actual, _conn
    from routes.presupuesto import _get_tc_actual, _completar_tc_usd
    hoy = datetime.now(timezone(timedelta(hours=-3))).date()
    actual = _periodo_de_fecha(hoy.isoformat())
    if not periodo or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", periodo) or periodo >= actual:
        periodo = actual
    from periodos import rango
    r = rango(periodo)
    if r:
        desde, hasta = r
    elif periodo == actual:
        # Ciclo apagado: el mes calendario.
        desde = hoy.replace(day=1)
        hasta = (desde + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    else:
        y, m = int(periodo[:4]), int(periodo[5:])
        desde = date(y, m, 1)
        hasta = (desde + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    with _conn() as conn:
        row = conn.execute("SELECT MIN(substr(fecha,1,10)) AS f FROM gastos WHERE fecha IS NOT NULL AND fecha != ''").fetchone()
    primera = row["f"] if row and row["f"] else None
    hay_anterior = bool(primera) and _periodo_de_fecha(primera) < periodo
    _completar_tc_usd()
    tc = _get_tc_actual()
    filas = stats_presupuesto_vs_actual(periodo, tc_actual=tc)
    # Las de presupuesto anual no cuentan contra el presupuesto del mes, pero su
    # gasto del período sí contra los ingresos.
    top = [f for f in filas if not f.get("parent") and not f.get("anual")]
    anuales = [f for f in filas if f.get("anual")]
    from db import ingresos_periodo, gastado_usd_periodo
    usd, usd_ars = gastado_usd_periodo(periodo, tc_actual=tc,
                                       excluir={f["categoria"] for f in anuales})
    usd_total, usd_total_ars = gastado_usd_periodo(periodo, tc_actual=tc)
    from user_config import read_user_config, config_default
    cats_ing = read_user_config().get("hoy_ingresos_categorias") or config_default("hoy_ingresos_categorias")
    return {
        "hoy": hoy.isoformat(),
        "periodo": periodo,
        "desde": desde.isoformat(),
        "hasta": hasta.isoformat(),
        "dias_total": (hasta - desde).days + 1,
        "dias_transcurridos": (hoy - desde).days + 1 if periodo == actual else (hasta - desde).days + 1,
        "cerrado": periodo != actual,
        "periodo_actual": actual,
        "hay_anterior": hay_anterior,
        "presupuesto": round(sum(float(f.get("presupuesto") or 0) for f in top), 2),
        "gastado": round(sum(float(f.get("gastado") or 0) for f in top), 2),
        "gastado_total": round(sum(float(f.get("gastado") or 0) for f in top)
                               + sum(float(f.get("gastado_mes") or 0) for f in anuales), 2),
        "gastado_total_usd": usd_total,
        "gastado_total_usd_ars": usd_total_ars,
        "ingresos": ingresos_periodo(periodo, list(cats_ing), tc_actual=tc),
        "gastado_usd": usd,
        "gastado_usd_ars": usd_ars,
        "ingresos_categorias": list(cats_ing),
    }


@router.get("/stats/dia")
def get_stats_dia(request: Request, fecha: Optional[str] = Query(None)):
    """Resumen de un día. Sin fecha: hoy (hora Argentina); si hoy todavía no hay
    gastos, ayer."""
    require_auth(request)
    from datetime import datetime, timedelta, timezone
    import re
    art = timezone(timedelta(hours=-3))
    hoy = datetime.now(art).strftime("%Y-%m-%d")
    if not fecha or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fecha):
        out = stats_dia(hoy)
        if not out["count"]:
            out = stats_dia((datetime.now(art) - timedelta(days=1)).strftime("%Y-%m-%d"))
    else:
        out = stats_dia(fecha)
    out["hoy"] = hoy
    return out
