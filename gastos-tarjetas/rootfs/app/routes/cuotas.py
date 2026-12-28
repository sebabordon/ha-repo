"""
Endpoint /api/cuotas — calcula cuotas pendientes a partir de los gastos.

Detecta tres formatos de cuotas en las descripciones:
  - AMEX explicit:  "DESCRIPCION CUOTA 01/06"  (agregado por el parser amex.py)
  - BBVA / Galicia: "DESCRIPCION 03/12"        (standalone fraction)

Para AMEX, el parser captura la línea de continuación "Cuota NN de NN" y la
normaliza a "CUOTA NN/NN" al final de la descripción.

Para cada compra agrupa por (desc_base, total_cuotas, fuente, moneda, usuario)
y toma el estado más reciente (cuota más alta vista), luego proyecta los
pagos restantes mes a mes.
"""
import re
from datetime import date
from typing import Optional

from fastapi import APIRouter, Query, Request

from auth import require_auth
from db import CUOTA_DESC_RE, list_gastos, list_pagos

router = APIRouter()

# Explicit marker added by parsers (AMEX / BBVA): "CUOTA 01/06"
_CUOTA_CAP = re.compile(r'\bCUOTA\s+(\d{1,3})/(\d{1,3})\b', re.IGNORECASE)
# Galicia-style standalone fraction: "03/12" (not preceded/followed by digit or "/")
_FRAC_CAP  = re.compile(r'(?<![/\d])(\d{1,2})/(\d{2,3})(?![/\d])')
# Date ranges like "04/26 - 03/27" that must NOT be misread as installments
_DATE_RANGE_RE = re.compile(r'\d{1,2}/\d{2,4}\s*[-–]\s*\d{1,2}/\d{2,4}')

# Strip version for normalising the base description
_FRAC_STRIP  = re.compile(r'\s*(?<![/\d])\d{1,2}/\d{2,3}(?![/\d])\s*')


def _parse_installment(desc: str):
    """Retorna (cuota_actual, total_cuotas) o None."""
    # Explicit CUOTA marker takes priority (AMEX / BBVA parser output)
    m = _CUOTA_CAP.search(desc)
    if m:
        cur, tot = int(m.group(1)), int(m.group(2))
        if tot >= 2:
            return cur, tot
    # Galicia/BBVA style: remove date ranges first, then search for standalone fractions.
    # Skip if tot >= 25: in a 2-digit suffix that number is almost certainly a year
    # (e.g. "PERSFLOW49010001 03/26" = billing month March 2026, not installment 3/26).
    # Real Argentine installment plans are 2–24 months; 25+ is not a standard plan.
    clean = _DATE_RANGE_RE.sub(' ', desc)
    m = _FRAC_CAP.search(clean)
    if m:
        cur, tot = int(m.group(1)), int(m.group(2))
        if 2 <= tot <= 24 and cur <= tot:
            return cur, tot
    return None


def _base_desc(desc: str) -> str:
    """Elimina el indicador de cuota para obtener la descripción base."""
    d = CUOTA_DESC_RE.sub(' ', desc)   # incluye el «DE <total>» del scraper de Amex
    d = _DATE_RANGE_RE.sub(' ', d)   # remove date ranges before stripping fractions
    d = _FRAC_STRIP.sub(' ', d)
    return ' '.join(d.split())


def _add_months(year: int, month: int, n: int) -> str:
    """Retorna YYYY-MM sumando n meses a (year, month)."""
    m0 = month - 1 + n  # 0-indexed
    return f"{year + m0 // 12}-{m0 % 12 + 1:02d}"


@router.get("/cuotas")
def get_cuotas(
    request: Request,
    fuente: Optional[str] = Query(None),
    usuario: Optional[str] = Query(None),
    moneda: Optional[str] = Query(None),
    excluir_especiales: bool = Query(False),
):
    require_auth(request)
    filtro_moneda = moneda

    all_gastos = list_gastos(
        fuente=fuente,
        usuario=usuario,
        moneda=moneda,
        excluir_especiales=excluir_especiales,
    )

    # Agrupar por (desc_base, total_cuotas, fuente, moneda, usuario).
    # Dentro de cada grupo conservar la fila con la cuota más alta vista
    # (o la más reciente en caso de empate).
    groups: dict = {}
    importes: dict = {}
    # Última cuota de cada grupo con fecha de resumen: (cuota, fecha).
    anclas: dict = {}
    for g in all_gastos:
        # Use user-edited description if set, falling back to the original
        desc = g.get('descripcion_editada') or g['descripcion']
        info = _parse_installment(desc)
        if not info:
            continue
        cur, tot = info
        base = _base_desc(desc)
        # Las cuotas de una compra valen lo mismo (salvo redondeo): otro importe es otra compra.
        clave = (base, tot, g['fuente'], g['moneda'], g.get('usuario') or '')
        monto = float(g['monto'])
        montos = importes.setdefault(clave, [])
        ref = next((m for m in montos if abs(monto - m) <= max(abs(m) * 0.02, 0.05)), None)
        if ref is None:
            montos.append(monto)
            ref = monto
        key = clave + (ref,)

        marca = CUOTA_DESC_RE.search(desc)
        if not (marca and marca.group(3)) and cur > anclas.get(key, (0, ''))[0]:
            anclas[key] = (cur, g['fecha'])

        prev = groups.get(key)
        if (prev is None
                or cur > prev['cuota_actual']
                or (cur == prev['cuota_actual'] and g['fecha'] > prev['fecha_base'])):
            groups[key] = {
                'descripcion':          base,
                'descripcion_original': g['descripcion'],
                'fuente':               g['fuente'],
                'moneda':               g['moneda'],
                'usuario':              g.get('usuario') or '',
                'categoria':            g.get('categoria') or '',
                'monto_cuota':          float(g['monto']),
                'cuota_actual':         cur,
                'total_cuotas':         tot,
                'fecha_base':           g['fecha'],  # YYYY-MM-DD
            }

    today_ym = f"{date.today().year}-{date.today().month:02d}"

    cuotas = []
    # por_mes: mes -> {mes, total_ars, total_usd, ars_por_fuente, usd_por_fuente}
    por_mes: dict = {}

    for key, inst in groups.items():
        remaining = inst['total_cuotas'] - inst['cuota_actual']
        if remaining <= 0:
            continue

        try:
            # Mes en que cae la cuota más alta vista: se cuenta desde la última
            # con fecha de resumen. Si solo hay filas fechadas en la compra
            # (scraper de Amex), la cuota N cae N-1 meses después.
            cuota_ancla, fecha_ancla = anclas.get(key, (1, inst['fecha_base']))
            bd = date.fromisoformat(fecha_ancla)
        except (ValueError, TypeError):
            continue

        mes_actual = _add_months(bd.year, bd.month, inst['cuota_actual'] - cuota_ancla)
        base_year, base_month = int(mes_actual[:4]), int(mes_actual[5:])

        proyeccion = []
        for i in range(1, remaining + 1):
            mes = _add_months(base_year, base_month, i)
            proyeccion.append({
                'mes':       mes,
                'cuota_num': inst['cuota_actual'] + i,
                'monto':     inst['monto_cuota'],
            })

            if mes < today_ym:
                continue   # mes ya pasado: no entra en el forecast ni en el total adeudado

            if mes not in por_mes:
                por_mes[mes] = {
                    'mes':           mes,
                    'total_ars':     0.0,
                    'total_usd':     0.0,
                    'ars_por_fuente': {},
                    'usd_por_fuente': {},
                }
            pm = por_mes[mes]
            f  = inst['fuente']
            amt = inst['monto_cuota']
            if inst['moneda'] == 'ARS':
                pm['total_ars'] += amt
                pm['ars_por_fuente'][f] = pm['ars_por_fuente'].get(f, 0.0) + amt
            else:
                pm['total_usd'] += amt
                pm['usd_por_fuente'][f] = pm['usd_por_fuente'].get(f, 0.0) + amt

        # Terminada: todas las cuotas restantes proyectadas caen en meses ya
        # pasados (la compra ya se terminó de pagar aunque el resumen siguiente
        # no se haya importado). La UI las oculta bajo un "+".
        terminada = proyeccion[-1]['mes'] < today_ym

        cuotas.append({
            **inst,
            'terminada':      terminada,
            'restantes':      remaining,
            'total_adeudado': remaining * inst['monto_cuota'],
            'proyeccion':     proyeccion,
        })

    cuotas.sort(key=lambda x: -x['total_adeudado'])

    # Agrego pagos manuales pendientes al desglose por mes.
    # Para pagos mensuales, expando todas las ocurrencias futuras hasta fecha_fin
    # (o hasta un horizonte de 24 meses si no hay fecha_fin).
    def _add_pago_mes(mes_key: str, amt: float, moneda: str) -> None:
        if mes_key not in por_mes:
            por_mes[mes_key] = {
                'mes': mes_key, 'total_ars': 0.0, 'total_usd': 0.0,
                'ars_por_fuente': {}, 'usd_por_fuente': {},
            }
        pm = por_mes[mes_key]
        if moneda == 'USD':
            pm['total_usd'] += amt
            pm['usd_por_fuente']['pagos_man'] = pm['usd_por_fuente'].get('pagos_man', 0.0) + amt
        else:
            pm['total_ars'] += amt
            pm['ars_por_fuente']['pagos_man'] = pm['ars_por_fuente'].get('pagos_man', 0.0) + amt

    horizon = _add_months(date.today().year, date.today().month, 24)

    # Los pagos manuales no tienen fuente ni persona: si el usuario filtra por
    # fuente o persona, no se suman al forecast (el total debe ser solo del filtro).
    pagos_incl = [] if (fuente or usuario) else list_pagos(estado='pendiente')
    # Una serie recurrente puede tener varias filas pendientes (la vencida sin pagar y
    # la del período siguiente, que se genera sola). Solo la ÚLTIMA se proyecta hacia
    # adelante; las anteriores cuentan solo en su propio mes. Si no, la serie se
    # sumaba dos veces desde el segundo período.
    _PASO = {'mensual': 1, 'bimestral': 2, 'trimestral': 3}
    ultima: dict = {}
    for pago in pagos_incl:
        if pago.get('recurrencia') in _PASO:
            k = (pago.get('descripcion'), pago.get('moneda') or 'ARS', pago.get('recurrencia'))
            ultima[k] = max(ultima.get(k, ''), str(pago.get('fecha_vencimiento') or '')[:10])
    for pago in pagos_incl:
        fv = pago.get('fecha_vencimiento') or ''
        if len(fv) < 7 or pago.get('monto') is None:
            continue
        amt    = float(pago['monto'] or 0)
        moneda = pago.get('moneda') or 'ARS'
        if filtro_moneda and moneda != filtro_moneda:
            continue
        informado = bool(pago.get('pagado_informado'))   # "pagado, a confirmar": la plata ya salió
        paso = _PASO.get(pago.get('recurrencia'))
        k = (pago.get('descripcion'), moneda, pago.get('recurrencia'))
        if paso and ultima.get(k) == fv[:10]:
            ff     = pago.get('fecha_fin') or ''
            end    = ff[:7] if (ff and len(ff) >= 7) else horizon
            end    = min(end, horizon)
            mes    = fv[:7]
            if informado:
                mes = _add_months(int(mes[:4]), int(mes[5:7]), paso)
            while mes <= end:
                _add_pago_mes(mes, amt, moneda)
                y, m0 = int(mes[:4]), int(mes[5:7])
                mes = _add_months(y, m0, paso)
        elif not informado:
            _add_pago_mes(fv[:7], amt, moneda)

    por_mes_list = sorted(por_mes.values(), key=lambda x: x['mes'])

    # Resúmenes
    proximo_mes_ars = proximo_mes_usd = 0.0
    total_adeudado_ars = total_adeudado_usd = 0.0
    _got_prox_ars = _got_prox_usd = False

    for pm in por_mes_list:
        total_adeudado_ars += pm['total_ars']
        total_adeudado_usd += pm['total_usd']
        if not _got_prox_ars and pm['mes'] >= today_ym and pm['total_ars'] > 0:
            proximo_mes_ars = pm['total_ars']
            _got_prox_ars = True
        if not _got_prox_usd and pm['mes'] >= today_ym and pm['total_usd'] > 0:
            proximo_mes_usd = pm['total_usd']
            _got_prox_usd = True

    return {
        'cuotas':             cuotas,
        'por_mes':            por_mes_list,
        'proximo_mes_ars':    proximo_mes_ars,
        'proximo_mes_usd':    proximo_mes_usd,
        'total_adeudado_ars': total_adeudado_ars,
        'total_adeudado_usd': total_adeudado_usd,
    }
