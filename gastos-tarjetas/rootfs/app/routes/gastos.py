import io
import re
from datetime import date
from typing import Optional

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from fastapi import APIRouter, HTTPException, Request, Query
from fastapi.responses import StreamingResponse, FileResponse

from auth import require_auth
from categorizer import renombrar_categoria_en_config
from db import (list_gastos, set_no_cuenta, buscar_extracciones, convertir_extracciones, buscar_puntas, convertir_puntas, listar_puntas_creadas, deshacer_punta, ignorar_extracciones,
                set_destino_transferencia, list_categorias, monthly_summary, periodo_actual,
                detect_transfers, detect_card_payments, mark_transfers,
                get_transfer_candidates, get_existing_transfer_pairs, unmark_transfers,
                ignore_transfer_pair, unignore_transfer_pair, get_ignored_transfer_pairs,
                update_categoria, update_usuario, update_gasto_fecha, update_monto_manual,
                update_descripcion_editada,
                delete_all_gastos, get_gasto, delete_gasto_manual,
                delete_gasto_any,
                delete_scraper_gastos_batch,
                find_duplicate_gastos, ignore_duplicate_group,
                unignore_duplicate_group, get_ignored_duplicate_groups,
                list_importaciones, rename_categoria_in_gastos,
                find_pdf_scraper_pairs, merge_pdf_scraper_pair,
                find_provisional_pairs, merge_provisional_pair)

router = APIRouter()

# Tope de seguridad de filas para GET /gastos. No es config de comportamiento
# (el uso normal va acotado por mes); solo evita traer toda la historia a memoria
# en el caso "ver todo". Generoso para no truncar datasets personales reales.
_GASTOS_SAFETY_CAP = 20000


def _parse_categorias(categorias: Optional[str]) -> Optional[list]:
    if not categorias:
        return None
    parts = [c.strip() for c in categorias.split(",") if c.strip()]
    return parts or None


@router.get("/gastos/monthly")
def get_monthly(request: Request):
    require_auth(request)
    # `meses`: serie mensual (etiquetas de período si el ciclo de cobro está activo).
    # `actual`: período que contiene hoy, para que el front elija el mes por defecto.
    return {"meses": monthly_summary(), "actual": periodo_actual()}


@router.get("/importaciones")
def get_importaciones(request: Request):
    require_auth(request)
    import os
    import resumenes
    filas = list_importaciones()
    for f in filas:
        full = resumenes.ruta(f.pop("archivo_path", None))
        f["archivo_bytes"] = os.path.getsize(full) if full else None
    return filas


@router.get("/importaciones/{import_id}/archivo")
def get_importacion_archivo(import_id: int, request: Request, descargar: bool = Query(False)):
    require_auth(request)
    import resumenes
    imp = next((i for i in list_importaciones() if i["id"] == import_id), None)
    full = resumenes.ruta(imp["archivo_path"]) if imp else None
    if not full:
        raise HTTPException(404, "No hay archivo guardado para este resumen.")
    nombre = re.sub(r"[^A-Za-z0-9._-]+", "_", imp["archivo"] or "resumen")
    es_pdf = nombre.lower().endswith(".pdf")
    return FileResponse(
        full,
        media_type="application/pdf" if es_pdf else "application/octet-stream",
        filename=nombre,
        content_disposition_type="inline" if es_pdf and not descargar else "attachment",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )


@router.delete("/importaciones/{import_id}")
def delete_importacion(import_id: int, request: Request):
    require_auth(request)
    import resumenes
    if not any(i["id"] == import_id for i in list_importaciones()):
        raise HTTPException(404, "Importación no encontrada.")
    deleted = delete_all_gastos(import_id=import_id)
    resumenes.borrar_huerfanos()
    return {"eliminados": deleted}


@router.get("/categorias")
def get_categorias(request: Request):
    require_auth(request)
    return list_categorias()


@router.post("/categorias/rename")
def post_rename_categoria(body: dict, request: Request):
    """Rename or clear a category across all gastos.
    {old: "OldName", new: "NewName"} — pass new="" to clear."""
    require_auth(request)
    old = str(body.get("old", "")).strip()
    new = str(body.get("new", "")).strip()
    if not old:
        return {"actualizados": 0}
    count = rename_categoria_in_gastos(old, new or None)
    if new and new != old:
        renombrar_categoria_en_config(old, new)
    return {"actualizados": count}


@router.get("/gastos/export")
def export_gastos(
    request: Request,
    fuente: Optional[str] = Query(None),
    categorias: Optional[str] = Query(None),
    usuario: Optional[str] = Query(None),
    mes: Optional[str] = Query(None),
    moneda: Optional[str] = Query(None),
):
    require_auth(request)
    gastos = list_gastos(fuente=fuente, categorias=_parse_categorias(categorias), usuario=usuario, mes=mes, moneda=moneda)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Gastos"

    headers = ["Fecha", "Descripción", "Monto", "Moneda", "Fuente", "Categoría", "Usuario"]
    header_fill = PatternFill("solid", fgColor="16213E")
    header_font = Font(color="FFFFFF", bold=True)
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    lineas = []
    for g in gastos:
        if not g.get("partes"):
            lineas.append(g)
            continue
        signo = -1 if float(g["monto"]) < 0 else 1
        inicio = len(lineas)
        for p in g["partes"]:
            nota = f" ({p['nota']})" if p.get("nota") else ""
            lineas.append({**g, "monto": signo * p["monto"], "categoria": p["categoria"],
                           "descripcion": f"{g['descripcion']} — parte{nota}"})
        if g["resto"] > 0.005:
            lineas.append({**g, "monto": signo * g["resto"], "descripcion": f"{g['descripcion']} — resto"})
        if categorias:   # exportando filtrado: solo las partes de esas categorías
            pedidas = set(_parse_categorias(categorias) or [])
            lineas[inicio:] = [l for l in lineas[inicio:] if l.get("categoria") in pedidas]

    for row_i, g in enumerate(lineas, 2):
        ws.cell(row=row_i, column=1, value=g["fecha"])
        ws.cell(row=row_i, column=2, value=g["descripcion"])
        monto_cell = ws.cell(row=row_i, column=3, value=float(g["monto"]))
        monto_cell.number_format = '#,##0.00'
        ws.cell(row=row_i, column=4, value=g["moneda"])
        ws.cell(row=row_i, column=5, value=g["fuente"])
        ws.cell(row=row_i, column=6, value=g.get("categoria") or "")
        ws.cell(row=row_i, column=7, value=g.get("usuario") or "")

    col_widths = [12, 45, 14, 8, 14, 18, 10]
    for col, w in enumerate(col_widths, 1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(col)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    filename = f"gastos_{date.today()}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/gastos")
def get_gastos(
    request: Request,
    fuente: Optional[str] = Query(None),
    categorias: Optional[str] = Query(None),
    usuario: Optional[str] = Query(None),
    mes: Optional[str] = Query(None),
    sin_categoria: bool = Query(False),
    moneda: Optional[str] = Query(None),
    import_id: Optional[int] = Query(None),
    excluir_especiales: bool = Query(False),
    limit: int = Query(_GASTOS_SAFETY_CAP, le=_GASTOS_SAFETY_CAP),
    offset: int = Query(0, ge=0),
):
    require_auth(request)
    # `limit` es un tope de seguridad para que el caso "ver todo" (sin filtro de
    # mes) no traiga toda la historia a memoria. El front no lo manda; por
    # defecto trae los más recientes hasta el cap. Acotado a [_GASTOS_SAFETY_CAP].
    return list_gastos(
        fuente=fuente,
        categorias=_parse_categorias(categorias),
        usuario=usuario,
        mes=mes,
        sin_categoria=sin_categoria,
        moneda=moneda,
        import_id=import_id,
        excluir_especiales=excluir_especiales,
        limit=limit,
        offset=offset,
    )


@router.get("/gastos/transfer-workspace")
def get_transfer_workspace(request: Request, days: int = Query(3)):
    require_auth(request)
    candidates   = get_transfer_candidates()
    suggestions  = detect_transfers(days_window=days)
    card_sugs    = detect_card_payments()
    existing     = get_existing_transfer_pairs()
    return {
        "egresos":              candidates["egresos"],
        "ingresos":             candidates["ingresos"],
        "cc_ingresos":          candidates["cc_ingresos"],
        "suggestions":          [[s["id_out"], s["id_in"]] for s in suggestions],
        "card_suggestions":     [[s["id_out"], s["id_in"]] for s in card_sugs],
        "existing":             existing,
        "ignored":              get_ignored_transfer_pairs(),
    }


@router.get("/gastos/duplicates")
def get_duplicates(request: Request):
    require_auth(request)
    return {
        "groups":  find_duplicate_gastos(),
        "ignored": get_ignored_duplicate_groups(),
    }


@router.get("/gastos/duplicates/pdf-scraper")
def get_pdf_scraper_pairs(request: Request, dias: int = Query(5), tol: float = Query(0.0)):
    require_auth(request)
    return {"pairs": find_pdf_scraper_pairs(dias=dias, tol=tol)}


@router.post("/gastos/duplicates/pdf-scraper/merge")
def post_merge_pdf_scraper(body: dict, request: Request):
    require_auth(request)
    merged = 0
    for pr in body.get("pairs", []):
        try:
            if merge_pdf_scraper_pair(int(pr["scraper_id"]), int(pr["pdf_id"])):
                merged += 1
        except (KeyError, TypeError, ValueError):
            continue
    return {"ok": True, "fusionados": merged}


@router.get("/gastos/duplicates/provisional")
def get_provisional_pairs(request: Request):
    require_auth(request)
    return {"pairs": find_provisional_pairs()}


@router.post("/gastos/duplicates/provisional/merge")
def post_merge_provisional(body: dict, request: Request):
    require_auth(request)
    merged = 0
    for pr in body.get("pairs", []):
        try:
            if merge_provisional_pair(int(pr["provisorio_id"]), int(pr["liquidado_id"])):
                merged += 1
        except (KeyError, TypeError, ValueError):
            continue
    return {"ok": True, "fusionados": merged}


@router.post("/gastos/duplicates/ignore")
def post_ignore_duplicate(body: dict, request: Request):
    require_auth(request)
    fuente      = body.get("fuente")
    fecha       = body.get("fecha")
    monto       = body.get("monto")
    moneda      = body.get("moneda")
    descripcion = body.get("descripcion")
    if not all([fuente, fecha, monto, moneda]) or descripcion is None:
        return {"ok": False}
    ignore_duplicate_group(fuente, fecha, str(monto), moneda, descripcion)
    return {"ok": True}


@router.delete("/gastos/duplicates/ignore")
def delete_ignore_duplicate(body: dict, request: Request):
    require_auth(request)
    fuente      = body.get("fuente")
    fecha       = body.get("fecha")
    monto       = body.get("monto")
    moneda      = body.get("moneda")
    descripcion = body.get("descripcion")
    if not all([fuente, fecha, monto, moneda]) or descripcion is None:
        return {"ok": False}
    unignore_duplicate_group(fuente, fecha, str(monto), moneda, descripcion)
    return {"ok": True}


@router.get("/gastos/detect-transfers")
def get_detect_transfers(request: Request, days: int = Query(3)):
    require_auth(request)
    return detect_transfers(days_window=days)


@router.post("/gastos/mark-transfers")
def post_mark_transfers(body: dict, request: Request):
    require_auth(request)
    pairs = body.get("pairs", [])
    id_pairs = [(p[0], p[1]) for p in pairs if len(p) == 2]
    mark_transfers(id_pairs)
    return {"ok": True, "marcados": len(id_pairs) * 2}


@router.post("/gastos/mark-card-payments")
def post_mark_card_payments(body: dict, request: Request):
    require_auth(request)
    pairs = body.get("pairs", [])
    id_pairs = [(p[0], p[1]) for p in pairs if len(p) == 2]
    mark_transfers(id_pairs, categoria="Pago de Tarjeta")
    return {"ok": True, "marcados": len(id_pairs) * 2}


@router.post("/gastos/no-cuenta")
def post_no_cuenta(body: dict, request: Request):
    """Marca/desmarca «No cuenta en mi flujo»: el movimiento no suma ni resta en totales."""
    require_auth(request)
    ids = [int(i) for i in body.get("ids", []) if str(i).lstrip("-").isdigit()]
    n = set_no_cuenta(ids, bool(body.get("valor", True)))
    return {"ok": True, "actualizados": n}


@router.get("/gastos/extracciones")
def get_extracciones(request: Request):
    """Salidas de banco que parecen extracciones de efectivo y no tienen la otra punta."""
    require_auth(request)
    return buscar_extracciones()


@router.post("/gastos/extracciones/convertir")
def post_convertir_extracciones(body: dict, request: Request):
    require_auth(request)
    ids = [int(i) for i in body.get("ids", []) if str(i).lstrip("-").isdigit()]
    return {"ok": True, "convertidas": convertir_extracciones(ids)}


@router.post("/gastos/{gasto_id}/destino")
def post_destino_transferencia(gasto_id: int, body: dict, request: Request):
    """Cambia la cuenta de destino de una transferencia ('' = quitarla)."""
    require_auth(request)
    try:
        set_destino_transferencia(gasto_id, str(body.get("destino") or "").strip())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/gastos/unmark-transfers")
def post_unmark_transfers(body: dict, request: Request):
    require_auth(request)
    ids = [int(i) for i in body.get("ids", []) if str(i).lstrip("-").isdigit()]
    count = unmark_transfers(ids)
    return {"ok": True, "desmarcados": count}


@router.post("/gastos/ignore-transfer")
def post_ignore_transfer(body: dict, request: Request):
    require_auth(request)
    id_out = body.get("id_out")
    id_in  = body.get("id_in")
    if not id_out or not id_in:
        return {"ok": False}
    ignore_transfer_pair(int(id_out), int(id_in))
    return {"ok": True}


@router.delete("/gastos/ignore-transfer")
def delete_ignore_transfer(body: dict, request: Request):
    require_auth(request)
    id_out = body.get("id_out")
    id_in  = body.get("id_in")
    if not id_out or not id_in:
        return {"ok": False}
    unignore_transfer_pair(int(id_out), int(id_in))
    return {"ok": True}


@router.delete("/gastos")
def delete_all(
    request: Request,
    fuente:    Optional[str] = Query(None),
    import_id: Optional[int] = Query(None),
):
    require_auth(request)
    deleted = delete_all_gastos(fuente=fuente, import_id=import_id)
    import resumenes
    resumenes.borrar_huerfanos()
    return {"ok": True, "eliminados": deleted, "fuente": fuente, "import_id": import_id}


@router.delete("/gastos/scraper-orphans")
def delete_orphans(body: dict, request: Request):
    """Delete scraper-auto-imported gastos selected during upload reconciliation."""
    require_auth(request)
    ids = [int(i) for i in (body.get("ids") or []) if str(i).isdigit()]
    deleted = delete_scraper_gastos_batch(ids)
    return {"ok": True, "eliminados": deleted}


@router.delete("/gastos/{gasto_id}")
def delete_gasto(gasto_id: int, request: Request):
    require_auth(request)
    from fastapi import HTTPException
    if not delete_gasto_any(gasto_id):
        raise HTTPException(404, "Gasto no encontrado")
    return {"ok": True}


_KW_CUOTA_RE = re.compile(
    r"\b(?:cuota|cta|c)\.?\s*\d{1,3}\s*(?:/|de)\s*\d{1,3}\b|\b\d{1,3}/\d{1,3}\b",
    re.IGNORECASE,
)
_KW_NUM_TOKEN_RE = re.compile(r"^(?:n[°º.]?|nro\.?)?[\d.,/-]+$", re.IGNORECASE)


def _keyword_suggestion(desc: str) -> str | None:
    """
    Keyword sugerido para una regla de categoría a partir de la descripción del
    gasto: sin "CUOTA xx/yy" ni los códigos numéricos que AMEX/MP agregan al
    final (ej. "MERPAGO*PARKING 123456789" → "MERPAGO*PARKING").
    """
    txt = _KW_CUOTA_RE.sub(" ", desc or "")
    tokens = [t for t in txt.split() if not _KW_NUM_TOKEN_RE.match(t)
              and t.lower() not in ("n°", "nº", "nro", "nro.", "cuota")]
    return " ".join(tokens) or None


@router.put("/gastos/{gasto_id}/partes")
def put_partes(gasto_id: int, body: dict, request: Request):
    """Divide un movimiento: {partes: [{monto, categoria, nota}], resto_categoria}.
    `partes` vacío lo deja sin dividir. El remanente no se envía: se calcula."""
    require_auth(request)
    from fastapi import HTTPException
    from db import set_gasto_partes
    try:
        set_gasto_partes(gasto_id, list(body.get("partes") or []))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if "resto_categoria" in body:
        nueva = str(body.get("resto_categoria") or "").strip()
        actual = (get_gasto(gasto_id) or {}).get("categoria") or ""
        if nueva != actual:
            update_categoria(gasto_id, nueva)
    return {"ok": True}


@router.patch("/gastos/{gasto_id}/categoria")
def patch_categoria(gasto_id: int, body: dict, request: Request):
    require_auth(request)
    categoria = body.get("categoria", "")
    gasto = get_gasto(gasto_id)
    punta_borrada = update_categoria(gasto_id, categoria)
    # Return suggestion so the frontend can prompt the user before adding to rules
    sugerencia = _keyword_suggestion(gasto["descripcion"]) if (categoria and gasto) else None
    if sugerencia:
        import unicodedata
        from user_config import read_user_config
        _n = lambda t: "".join(c for c in unicodedata.normalize("NFD", " ".join(str(t).split()).casefold())
                               if unicodedata.category(c) != "Mn")
        if _n(gasto["descripcion"]) in {_n(x) for x in (read_user_config().get("sugerencia_excluir") or [])}:
            sugerencia = None
    return {"ok": True, "sugerencia_keyword": sugerencia, "categoria": categoria,
            "punta_borrada": punta_borrada}


@router.patch("/gastos/{gasto_id}/monto")
def patch_monto(gasto_id: int, body: dict, request: Request):
    require_auth(request)
    from fastapi import HTTPException
    try:
        monto = abs(float(body.get("monto")))
    except (TypeError, ValueError):
        raise HTTPException(400, "monto inválido")
    if not 0 < monto < float("inf"):
        raise HTTPException(400, "monto inválido")
    # positivo = egreso, negativo = ingreso
    error = update_monto_manual(gasto_id, -monto if body.get("tipo") == "ingreso" else monto)
    if error:
        raise HTTPException(409, error)
    return {"ok": True}


@router.patch("/gastos/{gasto_id}/fecha")
def patch_fecha(gasto_id: int, body: dict, request: Request):
    require_auth(request)
    from fastapi import HTTPException
    fecha = (body.get("fecha") or "").strip()
    if not fecha:
        raise HTTPException(400, "fecha requerida")
    update_gasto_fecha(gasto_id, fecha)
    return {"ok": True}


@router.patch("/gastos/{gasto_id}/usuario")
def patch_usuario(gasto_id: int, body: dict, request: Request):
    require_auth(request)
    update_usuario(gasto_id, body.get("usuario", ""))
    return {"ok": True}


@router.patch("/gastos/{gasto_id}/descripcion")
def patch_descripcion(gasto_id: int, body: dict, request: Request):
    require_auth(request)
    update_descripcion_editada(gasto_id, body.get("descripcion_editada", "") or None)
    return {"ok": True}


@router.get("/gastos/puntas")
def get_puntas(request: Request):
    """Transferencias del banco hacia/desde cuentas sin depósitos propios (IOL) sin la otra punta."""
    require_auth(request)
    return buscar_puntas()


@router.post("/gastos/puntas/convertir")
def post_convertir_puntas(body: dict, request: Request):
    require_auth(request)
    ids = [int(i) for i in (body.get("ids") or [])]
    return {"ok": True, "creadas": convertir_puntas(ids)}


@router.post("/gastos/extracciones/ignorar")
def post_ignorar_extracciones(body: dict, request: Request):
    require_auth(request)
    return {"ok": True, "ignoradas": ignorar_extracciones([int(i) for i in (body.get("ids") or [])])}


@router.get("/gastos/puntas-creadas")
def get_puntas_creadas(request: Request):
    """Transferencias cuya otra punta se creó a mano (para revisarlas o deshacerlas)."""
    require_auth(request)
    return listar_puntas_creadas()


@router.post("/gastos/puntas-creadas/deshacer")
def post_deshacer_punta(body: dict, request: Request):
    require_auth(request)
    if not deshacer_punta(int(body.get("id") or 0)):
        raise HTTPException(404, "Esa punta no existe o no se creó a mano.")
    return {"ok": True}
