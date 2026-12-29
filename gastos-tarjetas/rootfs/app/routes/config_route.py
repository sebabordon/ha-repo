import re
import yaml
from fastapi import APIRouter, Body, Request, HTTPException, UploadFile, File
from fastapi.responses import Response
from auth import require_auth
from user_config import read_user_config, write_user_config

router = APIRouter()


@router.get("/config/usuarios")
def get_usuarios_config(request: Request):
    require_auth(request)
    return read_user_config()


@router.put("/config/usuarios")
def put_usuarios_config(body: dict, request: Request):
    require_auth(request)
    cfg = read_user_config()
    if "usuarios" in body:
        usuarios = [str(u).strip() for u in body["usuarios"] if str(u).strip()]
        if usuarios:
            cfg["usuarios"] = usuarios
    if "fuente_usuario" in body:
        cfg["fuente_usuario"] = {str(k): str(v) for k, v in body["fuente_usuario"].items()}
    if "reglas_usuario" in body:
        reglas = []
        for r in body["reglas_usuario"]:
            palabras = [str(p).strip() for p in r.get("palabras", []) if str(p).strip()]
            usuario  = str(r.get("usuario", "")).strip()
            fuentes  = [str(f).strip() for f in r.get("fuentes", []) if str(f).strip()]
            if palabras and usuario:
                reglas.append({"palabras": palabras, "usuario": usuario, "fuentes": fuentes})
        cfg["reglas_usuario"] = reglas
    if "cardholder_usuario" in body:
        cfg["cardholder_usuario"] = {
            str(k): str(v).strip()
            for k, v in (body["cardholder_usuario"] or {}).items()
            if str(k).strip() and str(v).strip()
        }
    write_user_config(cfg)
    return {"ok": True}


@router.get("/config/cardholders")
def list_cardholders(request: Request):
    """
    Titulares de tarjeta distintos vistos en movimientos_raw (raw_data.cardholder),
    para poblar el mapeo cardholder → persona en la UI sin tipearlos a mano.
    """
    require_auth(request)
    from scrapers_db import list_cardholders as _list_cardholders
    return {"cardholders": _list_cardholders()}


@router.post("/config/usuarios/apply")
def apply_user_rules_endpoint(request: Request):
    require_auth(request)
    cfg     = read_user_config()
    reglas  = cfg.get("reglas_usuario", [])
    from db import apply_user_rules
    count = apply_user_rules(reglas)
    return {"asignados": count}


@router.post("/config/usuarios/preview")
def preview_user_rule(body: dict, request: Request):
    """Dry-run: return gastos that would match a single user-assignment rule."""
    require_auth(request)
    from db import preview_user_rule_matches
    gastos = preview_user_rule_matches(
        regla=body.get("regla", {}),
        fecha_desde=body.get("fecha_desde", ""),
        fecha_hasta=body.get("fecha_hasta", ""),
    )
    return {"gastos": gastos}


@router.post("/config/usuarios/apply-selected")
def apply_usuario_selected(body: dict, request: Request):
    """Assign a person to a list of explicitly selected gasto IDs."""
    require_auth(request)
    from db import apply_usuario_to_ids
    ids     = [int(i) for i in body.get("ids", []) if str(i).isdigit()]
    usuario = str(body.get("usuario", "")).strip()
    if not ids or not usuario:
        return {"aplicados": 0}
    count = apply_usuario_to_ids(ids, usuario)
    return {"aplicados": count}


@router.get("/config/usuarios/rules/export")
def export_user_rules(request: Request):
    require_auth(request)
    cfg    = read_user_config()
    reglas = cfg.get("reglas_usuario", [])
    content = yaml.dump({"reglas": reglas}, allow_unicode=True, default_flow_style=False)
    return Response(
        content,
        media_type="text/yaml",
        headers={"Content-Disposition": "attachment; filename=user_rules.yaml"},
    )


@router.post("/config/usuarios/rules/import")
async def import_user_rules(request: Request, file: UploadFile = File(...)):
    require_auth(request)
    from uploads import leer_subida, TOPE_REGLAS
    raw = await leer_subida(file, TOPE_REGLAS)
    try:
        data = yaml.safe_load(raw)
        if not isinstance(data, dict) or "reglas" not in data:
            raise HTTPException(400, "El archivo no tiene el formato esperado (falta la clave 'reglas')")
        reglas = []
        for r in data["reglas"]:
            palabras = [str(p).strip() for p in r.get("palabras", []) if str(p).strip()]
            usuario  = str(r.get("usuario", "")).strip()
            fuentes  = [str(f).strip() for f in r.get("fuentes", []) if str(f).strip()]
            if palabras and usuario:
                reglas.append({"palabras": palabras, "usuario": usuario, "fuentes": fuentes})
    except yaml.YAMLError as e:
        raise HTTPException(400, f"Error de sintaxis YAML: {e}")
    cfg = read_user_config()
    cfg["reglas_usuario"] = reglas
    write_user_config(cfg)
    return {"ok": True, "reglas": len(reglas)}


@router.get("/config/dedup")
def get_dedup_config(request: Request):
    require_auth(request)
    from user_config import config_default
    from scrapers_db import _GENERIC_DESCS, _GENERIC_PREFIXES
    cfg = read_user_config()
    _pago_def = ["PAGO", "ACREDITAC", "AJUSTE", "PERCEPCION", "RG 5617"]
    return {
        "dedup_prefijos": list(cfg.get("dedup_prefijos", list(_GENERIC_PREFIXES))),
        "dedup_exactos":  list(cfg.get("dedup_exactos",  sorted(_GENERIC_DESCS))),
        "dedup_numero_dias": cfg.get("dedup_numero_dias", config_default("dedup_numero_dias")),
        "tarjeta_consumo_pago_patrones": list(cfg.get("tarjeta_consumo_pago_patrones", _pago_def)),
        **{k: (cfg.get(k) if cfg.get(k) is not None else config_default(k))
           for k in ("dedup_pdf_scraper_auto", "dedup_pdf_scraper_dias", "dedup_pdf_scraper_tol")},
        "dedup_pdf_scraper_excluir": list(cfg.get("dedup_pdf_scraper_excluir") or []),
    }


@router.put("/config/dedup")
def put_dedup_config(body: dict, request: Request):
    require_auth(request)
    cfg = read_user_config()
    if "dedup_prefijos" in body:
        cfg["dedup_prefijos"] = [s.strip() for s in body["dedup_prefijos"] if str(s).strip()]
    if "dedup_exactos" in body:
        cfg["dedup_exactos"]  = [s.strip() for s in body["dedup_exactos"]  if str(s).strip()]
    if "tarjeta_consumo_pago_patrones" in body:
        cfg["tarjeta_consumo_pago_patrones"] = [
            s.strip() for s in body["tarjeta_consumo_pago_patrones"] if str(s).strip()
        ]
    if "dedup_numero_dias" in body:
        try:
            cfg["dedup_numero_dias"] = max(0, min(31, int(body["dedup_numero_dias"])))
        except (TypeError, ValueError):
            pass
    if "dedup_pdf_scraper_auto" in body:
        cfg["dedup_pdf_scraper_auto"] = bool(body["dedup_pdf_scraper_auto"])
    if "dedup_pdf_scraper_excluir" in body:
        cfg["dedup_pdf_scraper_excluir"] = [str(s) for s in body["dedup_pdf_scraper_excluir"] if str(s).strip()]
    try:
        if "dedup_pdf_scraper_dias" in body:
            cfg["dedup_pdf_scraper_dias"] = max(0, min(31, int(body["dedup_pdf_scraper_dias"])))
        if "dedup_pdf_scraper_tol" in body:
            cfg["dedup_pdf_scraper_tol"] = max(0.0, float(body["dedup_pdf_scraper_tol"]))
    except (TypeError, ValueError):
        raise HTTPException(400, "Ventana (días) y tolerancia deben ser números.")
    write_user_config(cfg)
    return {"ok": True}


@router.get("/config/resumenes")
def get_resumenes_config(request: Request):
    require_auth(request)
    from user_config import config_default
    cfg = read_user_config()
    return {k: (cfg.get(k) if cfg.get(k) is not None else config_default(k))
            for k in ("guardar_resumenes", "resumenes_conservar_meses")}


@router.put("/config/resumenes")
def put_resumenes_config(body: dict, request: Request):
    require_auth(request)
    cfg = read_user_config()
    if "guardar_resumenes" in body:
        cfg["guardar_resumenes"] = bool(body["guardar_resumenes"])
    if "resumenes_conservar_meses" in body:
        try:
            cfg["resumenes_conservar_meses"] = max(0, min(600, int(body["resumenes_conservar_meses"])))
        except (TypeError, ValueError):
            raise HTTPException(400, "El plazo debe ser un número de meses.")
        cfg.pop("resumenes_ultima_purga", None)   # el plazo nuevo se aplica en la próxima revisión
    write_user_config(cfg)
    return {"ok": True}


@router.get("/config/periodo")
def get_periodo_config(request: Request):
    require_auth(request)
    from db import periodo_actual
    from periodos import periodos, _cfg
    activo, n, cat, minimo = _cfg()
    lista = []
    res = periodos() if activo else None
    if res:
        from datetime import timedelta
        labels = sorted(res)
        for i, L in enumerate(labels):
            p = res[L]
            fin = res[labels[i + 1]]["inicio"] - timedelta(days=1) if i + 1 < len(labels) else None
            lista.append({"mes": L, "inicio": p["inicio"].isoformat(), "origen": p["origen"],
                          "regla": p["regla"].isoformat(), "fin": fin.isoformat() if fin else None})
    return {
        "periodo_activo":           activo,
        "periodo_dia_habil":        n,
        "periodo_sueldo_categoria": cat,
        "periodo_sueldo_minimo":    minimo,
        "periodo_actual":           periodo_actual(),
        "periodos":                 lista,
    }


@router.put("/config/periodo")
def put_periodo_config(body: dict, request: Request):
    require_auth(request)
    cfg = read_user_config()
    if "periodo_activo" in body:
        cfg["periodo_activo"] = bool(body["periodo_activo"])
    if "periodo_dia_habil" in body:
        try:
            cfg["periodo_dia_habil"] = max(1, min(10, int(body["periodo_dia_habil"])))
        except (TypeError, ValueError):
            raise HTTPException(400, "periodo_dia_habil inválido (1..10)")
    if "periodo_sueldo_categoria" in body:
        cfg["periodo_sueldo_categoria"] = str(body["periodo_sueldo_categoria"] or "").strip() or "Sueldo"
    if "periodo_sueldo_minimo" in body:
        try:
            cfg["periodo_sueldo_minimo"] = max(0.0, float(body["periodo_sueldo_minimo"] or 0))
        except (TypeError, ValueError):
            raise HTTPException(400, "periodo_sueldo_minimo inválido")
    write_user_config(cfg)
    return {"ok": True}


@router.put("/config/periodo/{mes}")
def put_periodo_inicio(mes: str, body: dict, request: Request):
    """Fija a mano el día en que empieza el período `mes` (inicio: YYYY-MM-DD),
    o lo vuelve a automático (inicio vacío)."""
    require_auth(request)
    from datetime import date
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", mes):
        raise HTTPException(400, "Período inválido")
    inicio = (body.get("inicio") or "").strip() or None
    if inicio:
        try:
            d = date.fromisoformat(inicio)
        except ValueError:
            raise HTTPException(400, "Fecha inválida")
        # Tiene que caer cerca del período: entre el mes anterior y el propio.
        y, m = int(mes[:4]), int(mes[5:])
        desde = date(y - (m == 1), (m - 2) % 12 + 1, 1)
        hasta = date(y + (m == 12), m % 12 + 1, 1)
        if not (desde <= d < hasta):
            raise HTTPException(400, "La fecha tiene que caer en el mes del período o en el anterior")
    from periodos import poner_manual
    poner_manual(mes, inicio)
    return {"ok": True}


@router.get("/config/ingresos")
def get_ingresos_config(request: Request):
    require_auth(request)
    from user_config import config_default
    cfg = read_user_config()
    return {"hoy_ingresos_categorias": list(cfg.get("hoy_ingresos_categorias")
                                            or config_default("hoy_ingresos_categorias"))}


@router.put("/config/ingresos")
def put_ingresos_config(body: dict, request: Request):
    require_auth(request)
    from user_config import config_default
    cfg = read_user_config()
    cats = [str(c).strip() for c in (body.get("hoy_ingresos_categorias") or []) if str(c).strip()]
    cfg["hoy_ingresos_categorias"] = cats or list(config_default("hoy_ingresos_categorias"))
    write_user_config(cfg)
    return {"ok": True}


@router.get("/config/presupuesto-anual")
def get_presupuesto_anual(request: Request):
    require_auth(request)
    return {"presup_anual_activo": bool(read_user_config().get("presup_anual_activo", False))}


@router.put("/config/presupuesto-anual")
def put_presupuesto_anual(body: dict, request: Request):
    require_auth(request)
    cfg = read_user_config()
    cfg["presup_anual_activo"] = bool(body.get("presup_anual_activo"))
    write_user_config(cfg)
    return {"ok": True}


@router.get("/config/sugerencia-excluir")
def get_sugerencia_excluir(request: Request):
    require_auth(request)
    return {"sugerencia_excluir": list(read_user_config().get("sugerencia_excluir") or [])}


@router.put("/config/sugerencia-excluir")
def put_sugerencia_excluir(body: dict, request: Request):
    require_auth(request)
    cfg = read_user_config()
    vistos, lista = set(), []
    for x in (body.get("sugerencia_excluir") or []):
        s = " ".join(str(x).split())
        if s and s.casefold() not in vistos:
            vistos.add(s.casefold()); lista.append(s)
    cfg["sugerencia_excluir"] = lista[:200]
    write_user_config(cfg)
    return {"ok": True}


@router.get("/config/venc-match")
def get_venc_match_config(request: Request):
    require_auth(request)
    cfg = read_user_config()
    return {
        "venc_pago_match_activo":  bool(cfg.get("venc_pago_match_activo", True)),
        "venc_pago_match_dias":    int(cfg.get("venc_pago_match_dias", 8) or 8),
        "venc_pago_match_tol_ars": float(cfg.get("venc_pago_match_tol_ars", 5000.0) or 5000.0),
        "venc_pago_match_tol_usd": float(cfg.get("venc_pago_match_tol_usd", 1.0) or 1.0),
        "pago_auto_monto_pct": float(cfg.get("pago_auto_monto_pct", 30.0) or 30.0),
        "venc_pago_match_categorias": list(cfg.get("venc_pago_match_categorias", ["Pago de Tarjeta"])),
    }


@router.put("/config/venc-match")
def put_venc_match_config(body: dict, request: Request):
    require_auth(request)
    cfg = read_user_config()
    if "venc_pago_match_activo" in body:
        cfg["venc_pago_match_activo"] = bool(body["venc_pago_match_activo"])
    if "venc_pago_match_dias" in body:
        try:
            cfg["venc_pago_match_dias"] = max(0, min(60, int(body["venc_pago_match_dias"])))
        except (TypeError, ValueError):
            raise HTTPException(400, "venc_pago_match_dias inválido (0..60)")
    if "venc_pago_match_tol_ars" in body:
        try:
            cfg["venc_pago_match_tol_ars"] = max(0.0, float(body["venc_pago_match_tol_ars"]))
        except (TypeError, ValueError):
            raise HTTPException(400, "venc_pago_match_tol_ars inválido")
    if "venc_pago_match_tol_usd" in body:
        try:
            cfg["venc_pago_match_tol_usd"] = max(0.0, float(body["venc_pago_match_tol_usd"]))
        except (TypeError, ValueError):
            raise HTTPException(400, "venc_pago_match_tol_usd inválido")
    if "pago_auto_monto_pct" in body:
        try:
            cfg["pago_auto_monto_pct"] = max(0.0, min(500.0, float(body["pago_auto_monto_pct"])))
        except (TypeError, ValueError):
            raise HTTPException(400, "pago_auto_monto_pct inválido")
    if "venc_pago_match_categorias" in body:
        cats = [str(c).strip() for c in (body["venc_pago_match_categorias"] or []) if str(c).strip()]
        cfg["venc_pago_match_categorias"] = cats or ["Pago de Tarjeta"]
    write_user_config(cfg)
    return {"ok": True}


@router.get("/config/scraper-horario")
def get_scraper_horario(request: Request):
    require_auth(request)
    cfg = read_user_config()
    return {"scraper_jitter_min": int(cfg.get("scraper_jitter_min", 15) or 0)}


@router.put("/config/scraper-horario")
async def put_scraper_horario(body: dict, request: Request):
    require_auth(request)
    from scraper_scheduler import MAX_JITTER_MIN, reload_scheduler
    cfg = read_user_config()
    try:
        cfg["scraper_jitter_min"] = max(0, min(MAX_JITTER_MIN, int(body.get("scraper_jitter_min", 15))))
    except (TypeError, ValueError):
        raise HTTPException(400, f"scraper_jitter_min inválido (0..{MAX_JITTER_MIN})")
    write_user_config(cfg)
    reload_scheduler()   # async: hay event loop, re-programa con la nueva variación
    return {"ok": True}


@router.get("/config/venc-notif")
def get_venc_notif_config(request: Request):
    require_auth(request)
    cfg = read_user_config()
    return {
        "venc_notif_activo":     bool(cfg.get("venc_notif_activo", False)),
        "venc_notif_dias_antes": list(cfg.get("venc_notif_dias_antes", [3, 1])),
        "venc_notif_hora":       int(cfg.get("venc_notif_hora", 9) or 9),
        "badge_dias":            int(cfg.get("badge_dias", 30)),
    }


@router.put("/config/venc-notif")
def put_venc_notif_config(body: dict, request: Request):
    require_auth(request)
    cfg = read_user_config()
    if "venc_notif_activo" in body:
        cfg["venc_notif_activo"] = bool(body["venc_notif_activo"])
    if "venc_notif_dias_antes" in body:
        dias = []
        for x in (body["venc_notif_dias_antes"] or []):
            try:
                n = int(x)
            except (TypeError, ValueError):
                continue
            if 0 <= n <= 60:
                dias.append(n)
        cfg["venc_notif_dias_antes"] = sorted(set(dias), reverse=True) or [3, 1]
    if "venc_notif_hora" in body:
        try:
            cfg["venc_notif_hora"] = max(0, min(23, int(body["venc_notif_hora"])))
        except (TypeError, ValueError):
            raise HTTPException(400, "venc_notif_hora inválido (0..23)")
    if "badge_dias" in body:
        try:
            cfg["badge_dias"] = max(0, min(120, int(body["badge_dias"])))
        except (TypeError, ValueError):
            raise HTTPException(400, "badge_dias inválido (0..120)")
    write_user_config(cfg)
    return {"ok": True}


@router.post("/config/venc-notif/test")
def test_venc_notif(request: Request):
    """Dispara el notifier de vencimientos AHORA (ignora hora/opt-in/dedup)."""
    require_auth(request)
    from vencimiento_notifier import notify_current_user
    sent = notify_current_user(force=True)
    return {"sent": sent}


# ── Categorización por IA (prompt + catálogo de categorías) ──────────────────

_IA_KEYS = ("ia_auto", "ia_gemini_modelo", "ia_lote", "ia_ejemplos",
            "ia_usar_historial", "ia_historial_mayoria", "ia_aprender_reglas")


@router.get("/config/categorizacion")
def get_categorizacion_config(request: Request):
    require_auth(request)
    from user_config import config_default
    cfg = read_user_config()
    return {
        **{k: (cfg.get(k) if cfg.get(k) is not None else config_default(k))
           for k in _IA_KEYS},
    }


@router.put("/config/categorizacion")
def put_categorizacion_config(body: dict, request: Request):
    require_auth(request)
    from user_config import config_default
    cfg = read_user_config()
    # El prompt y las "categorías sugeridas" ya no se editan (1.2.164): el respaldo
    # Groq/Gemini/Claude usa tus categorías reales y el prompt de fábrica.
    cfg.pop("categorizer_categorias", None)
    cfg.pop("categorizer_prompt", None)
    for k in ("ia_auto", "ia_usar_historial", "ia_aprender_reglas"):
        if k in body:
            cfg[k] = bool(body[k])
    if "ia_gemini_modelo" in body:
        cfg["ia_gemini_modelo"] = str(body["ia_gemini_modelo"] or "").strip() \
            or config_default("ia_gemini_modelo")
    for k, lo, hi in (("ia_lote", 1, 100), ("ia_ejemplos", 0, 200), ("ia_historial_mayoria", 50, 100)):
        if k in body:
            try:
                cfg[k] = max(lo, min(hi, int(body[k])))
            except (TypeError, ValueError):
                raise HTTPException(400, f"{k} debe ser un número entre {lo} y {hi}.")
    write_user_config(cfg)
    return {"ok": True}


# ── Efectivo y extracciones ──────────────────────────────────────────────────

@router.get("/config/efectivo")
def get_efectivo_config(request: Request):
    require_auth(request)
    from user_config import config_default
    from db import get_cuentas, efectivo_default
    cfg = read_user_config()
    return {
        "efectivo_default_ars": cfg.get("efectivo_default_ars") or "",
        "efectivo_default_usd": cfg.get("efectivo_default_usd") or "",
        "efectivo_efectivo_ars": efectivo_default("ARS") or "",   # la que se usa de verdad
        "efectivo_efectivo_usd": efectivo_default("USD") or "",
        "extraccion_palabras": list(cfg.get("extraccion_palabras") or config_default("extraccion_palabras")),
        "extraccion_auto": bool(cfg.get("extraccion_auto")),
        "extraccion_auto_desde": cfg.get("extraccion_auto_desde") or "",
        "cuentas": [{"fuente": c["fuente"], "nombre": c.get("nombre") or c["fuente"],
                     "moneda": c.get("moneda") or "ARS", "tipo": c.get("tipo") or "auto"}
                    for c in get_cuentas()],
    }


@router.put("/config/efectivo")
def put_efectivo_config(body: dict, request: Request):
    require_auth(request)
    from datetime import date
    from user_config import config_default
    cfg = read_user_config()
    for k in ("efectivo_default_ars", "efectivo_default_usd"):
        if k in body:
            cfg[k] = str(body[k] or "").strip()
    if "extraccion_palabras" in body:
        pal = [str(p).strip() for p in (body["extraccion_palabras"] or []) if str(p).strip()]
        cfg["extraccion_palabras"] = pal or config_default("extraccion_palabras")
    if "extraccion_auto" in body:
        nuevo = bool(body["extraccion_auto"])
        if nuevo and not cfg.get("extraccion_auto"):
            cfg["extraccion_auto_desde"] = date.today().isoformat()   # nunca retroactivo
        cfg["extraccion_auto"] = nuevo
    write_user_config(cfg)
    return {"ok": True}



# ── Export / backup / restore de los datos ───────────────────────────────────

# Archivos de config (fuera de la DB) que entran en el backup completo. Es una
# whitelist explícita: en el restore solo se extraen estos nombres (sin paths),
# evitando zip-slip.
_BACKUP_FILES = ("rules.yaml", "match_rules.yaml", "user_config.json")


def _snapshot_db_no_creds(src_db: str) -> str:
    """
    Devuelve la ruta a un snapshot temporal consistente de *src_db*.

    Usa `VACUUM INTO` (no copia el archivo crudo) para obtener una copia íntegra
    aunque la DB esté en modo WAL con escrituras en curso. Las credenciales
    cifradas de scrapers se vacían del snapshot. El llamador debe borrar el temp.
    """
    import os
    import sqlite3
    import tempfile

    # VACUUM INTO requiere que el destino NO exista todavía.
    fd, tmp = tempfile.mkstemp(prefix="gastos_snap_", suffix=".db")
    os.close(fd)
    os.unlink(tmp)

    src_conn = sqlite3.connect(src_db, timeout=10.0)
    try:
        src_conn.execute("PRAGMA busy_timeout=5000")
        src_conn.execute("VACUUM INTO ?", (tmp,))
    finally:
        src_conn.close()

    exp = sqlite3.connect(tmp)
    try:
        exp.execute("UPDATE scraper_instances SET config='{}', config_encrypted=0")
        exp.commit()
    except sqlite3.OperationalError:
        pass  # tabla inexistente en bases viejas — nada que limpiar
    finally:
        exp.close()
    return tmp


@router.get("/config/export-db")
def export_db(request: Request):
    """Descarga solo la base de datos (snapshot consistente, sin credenciales)."""
    require_auth(request)
    import os
    from datetime import datetime
    from fastapi.responses import FileResponse
    from starlette.background import BackgroundTask
    from userctx import get_db_path

    src = get_db_path()
    if not os.path.exists(src):
        raise HTTPException(404, "No hay base de datos para exportar todavía.")

    tmp = _snapshot_db_no_creds(src)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return FileResponse(
        tmp,
        media_type="application/octet-stream",
        filename=f"gastos_backup_{stamp}.db",
        background=BackgroundTask(lambda: os.path.exists(tmp) and os.unlink(tmp)),
    )


@router.get("/config/export-backup")
def export_backup(request: Request):
    """
    Descarga un backup completo (.zip): la base de datos (snapshot consistente,
    sin credenciales) más los archivos de config/reglas que viven fuera de la DB
    (rules.yaml, match_rules.yaml, user_config.json) y un manifest informativo.
    """
    require_auth(request)
    import os
    import json
    import tempfile
    import zipfile
    from datetime import datetime
    from fastapi.responses import FileResponse
    from starlette.background import BackgroundTask
    from userctx import get_data_dir, get_db_path
    from config import APP_VERSION

    data_dir = get_data_dir()
    src_db   = get_db_path()

    tmp_db = _snapshot_db_no_creds(src_db) if os.path.exists(src_db) else None

    fd, tmp_zip = tempfile.mkstemp(prefix="gastos_backup_", suffix=".zip")
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:
            if tmp_db:
                z.write(tmp_db, "gastos.db")
            for fname in _BACKUP_FILES:
                p = os.path.join(data_dir, fname)
                if os.path.exists(p):
                    z.write(p, fname)
            # Archivos de los resúmenes: ya vienen comprimidos, se copian tal cual.
            # z.write los lee de a pedazos desde disco.
            for root, _dirs, files in os.walk(os.path.join(data_dir, "resumenes")):
                for fn in files:
                    if fn.endswith(".tmp"):
                        continue
                    full = os.path.join(root, fn)
                    try:
                        z.write(full, os.path.relpath(full, data_dir), compress_type=zipfile.ZIP_STORED)
                    except FileNotFoundError:
                        pass  # purgado o borrado mientras se armaba el zip
            manifest = {
                "incluye_resumenes": True,
                "app_version": APP_VERSION,
                "created_at":  datetime.now().isoformat(timespec="seconds"),
                "contents":    "gastos.db (sin credenciales de scrapers) + "
                               + ", ".join(_BACKUP_FILES) + ", resumenes/",
            }
            z.writestr("backup_manifest.json",
                       json.dumps(manifest, ensure_ascii=False, indent=2))
    finally:
        if tmp_db and os.path.exists(tmp_db):
            os.unlink(tmp_db)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return FileResponse(
        tmp_zip,
        media_type="application/zip",
        filename=f"gastos_backup_{stamp}.zip",
        # Un zip no se vuelve a comprimir: conserva el Content-Length (barra de avance).
        headers={"Content-Encoding": "identity"},
        background=BackgroundTask(lambda: os.path.exists(tmp_zip) and os.unlink(tmp_zip)),
    )


@router.post("/config/import-backup")
def import_backup(request: Request, file: UploadFile = File(...)):
    """
    Restaura un backup completo (.zip) generado por /config/export-backup.

    REEMPLAZA la base de datos, los archivos de config y los resúmenes del usuario
    actual. Valida que el .zip traiga un gastos.db SQLite íntegro antes de pisar nada.
    Todo se copia de disco a disco: el tamaño del backup no pasa por la memoria.
    """
    require_auth(request)
    import os
    import shutil
    import sqlite3
    from userctx import get_data_dir, get_db_path
    from uploads import abrir_zip_subido, extraer_del_zip, leer_del_zip, TOPE_BACKUP, TOPE_REGLAS, TOPE_RESUMEN

    zf = abrir_zip_subido(file, TOPE_BACKUP)
    names = set(zf.namelist())
    if "gastos.db" not in names:
        raise HTTPException(400, "El backup no contiene gastos.db — ¿es un backup de Gastos?")

    data_dir = get_data_dir()
    os.makedirs(data_dir, exist_ok=True)
    db_path = get_db_path()

    # 1. Escribir la DB a un temp en el mismo dir y validarla antes de reemplazar.
    tmp = db_path + ".restore_tmp"
    extraer_del_zip(zf, "gastos.db", tmp, TOPE_BACKUP)
    with open(tmp, "rb") as f:
        es_sqlite = f.read(16) == b"SQLite format 3\x00"
    if not es_sqlite:
        os.unlink(tmp)
        raise HTTPException(400, "El gastos.db del backup no es una base SQLite válida.")
    try:
        chk = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
        try:
            row = chk.execute("PRAGMA integrity_check").fetchone()
        finally:
            chk.close()
        if not row or row[0] != "ok":
            raise HTTPException(400, "El gastos.db del backup falló el integrity_check.")
    except HTTPException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    except sqlite3.DatabaseError:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise HTTPException(400, "El gastos.db del backup no se pudo abrir.")

    # Los resúmenes se extraen a una carpeta aparte ANTES de reemplazar nada: si el
    # disco se llena, los datos actuales quedan intactos. Solo nombres planos
    # resumenes/<cuenta>/<archivo> (sin zip-slip).
    patron = re.compile(r"^resumenes/[A-Za-z0-9_-][A-Za-z0-9._-]*/[A-Za-z0-9_-][A-Za-z0-9._-]*$")
    archivos = [n for n in names if patron.match(n)]
    destino = os.path.join(data_dir, "resumenes")
    staging = destino + ".restore_tmp"
    shutil.rmtree(staging, ignore_errors=True)
    try:
        for n in archivos:
            full = os.path.join(staging, *n.split("/")[1:])
            os.makedirs(os.path.dirname(full), exist_ok=True)
            extraer_del_zip(zf, n, full, TOPE_RESUMEN)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        os.unlink(tmp)
        raise

    # Borrar WAL/SHM viejos para que SQLite no los aplique sobre la DB nueva.
    for ext in ("-wal", "-shm"):
        p = db_path + ext
        if os.path.exists(p):
            try:
                os.unlink(p)
            except OSError:
                pass
    os.replace(tmp, db_path)
    restored = ["gastos.db"]
    # Un backup anterior a los resúmenes no trae ninguno: los actuales se conservan.
    if archivos:
        shutil.rmtree(destino, ignore_errors=True)
        os.replace(staging, destino)
        restored.append(f"{len(archivos)} resúmenes")

    # 2. Archivos de config (whitelist por basename, sin paths → sin zip-slip).
    for fname in _BACKUP_FILES:
        if fname in names:
            with open(os.path.join(data_dir, fname), "wb") as f:
                f.write(leer_del_zip(zf, fname, TOPE_REGLAS))
            restored.append(fname)

    # 3. Re-migrar por si el backup viene de un esquema más viejo.
    from db import init_db
    init_db()

    return {"ok": True, "restaurados": restored}


@router.post("/config/usuarios/rename-db")
def rename_usuario_in_db(body: dict, request: Request):
    """Rename a persona in all existing gastos rows (called after UI rename)."""
    require_auth(request)
    old_name = str(body.get("old", "")).strip()
    new_name = str(body.get("new", "")).strip()
    if not old_name or not new_name or old_name == new_name:
        return {"actualizados": 0}
    from db import rename_usuario_in_gastos
    count = rename_usuario_in_gastos(old_name, new_name)
    return {"actualizados": count}


# ── Tipo de cambio USD para presupuesto ──────────────────────────────────────

_TC_TIPOS_VALIDOS = {"tarjeta", "oficial", "blue"}


@router.get("/config/tc-dolar")
def get_tc_dolar_config(request: Request):
    require_auth(request)
    from user_config import config_default
    from tc import fetch_tc_dolar
    cfg  = read_user_config()
    tipo = cfg.get("tc_dolar_tipo") or config_default("tc_dolar_tipo") or "tarjeta"
    tc   = fetch_tc_dolar(tipo)
    return {"tipo": tipo, "tc": tc}


@router.put("/config/tc-dolar")
def put_tc_dolar_config(body: dict, request: Request):
    require_auth(request)
    tipo = str(body.get("tipo") or "tarjeta").strip().lower()
    if tipo not in _TC_TIPOS_VALIDOS:
        raise HTTPException(400, f"tipo inválido: {tipo}. Válidos: {sorted(_TC_TIPOS_VALIDOS)}")
    cfg = read_user_config()
    cfg["tc_dolar_tipo"] = tipo
    write_user_config(cfg)
    return {"ok": True, "tipo": tipo}
