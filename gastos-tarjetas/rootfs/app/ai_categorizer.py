"""
Categorización por IA (Gemini) con contexto del propio usuario.

A diferencia del prompt de una línea de `categorizer.py`, acá Gemini recibe:
  - las categorías REALES del usuario (tabla categorias + las usadas en gastos),
    así que no inventa nombres nuevos que fragmentan los gráficos;
  - ejemplos (descripción → categoría) tomados de lo que el usuario categorizó
    a mano, para imitar su criterio;
  - el signo/monto/fuente del movimiento;
  - un lote de movimientos por request (1 llamada para N gastos).

Orden de resolución para cada descripción pendiente:
  1. historial: la misma descripción ya categorizada a mano → se reutiliza (sin IA);
  2. Gemini en lote.

Los gastos quedan con categoria_fuente='ia' (o 'historial'); `apply_rules_to_all`
no los borra si ninguna regla matchea, y una categoría manual siempre gana.

Toda la config (activar, modelo, tamaño de lote, aprender reglas) vive en la UI:
Config → Procesamiento → Categorización.
"""
import json
import logging
import os
import re
from typing import Optional

import httpx

from config import GEMINI_API_KEY

logger = logging.getLogger(__name__)

# Descripciones que Gemini no supo categorizar en esta corrida del proceso:
# evita reintentar en cada import lo que ya devolvió null.
_unresolved: set = set()


def _cfg() -> dict:
    from user_config import read_user_config, config_default
    try:
        cfg = read_user_config()
    except Exception:
        cfg = {}

    def g(k):
        v = cfg.get(k)
        return config_default(k) if v is None else v

    return {
        "auto":      bool(g("ia_auto")),
        "modelo":    str(g("ia_gemini_modelo") or "gemini-2.5-flash").strip(),
        "lote":      max(1, min(100, int(g("ia_lote") or 30))),
        "ejemplos":  max(0, min(200, int(g("ia_ejemplos") or 40))),
        "aprender":  bool(g("ia_aprender_reglas")),
        "historial": bool(g("ia_usar_historial")),
        "mayoria":   max(50, min(100, int(g("ia_historial_mayoria") or 80))),
    }


def _categorias_disponibles() -> list[str]:
    from db import list_categorias
    from user_config import config_default
    # Sin categorías propias todavía: una lista base de fábrica.
    return list(list_categorias()) or list(config_default("categorizer_categorias"))


def _ejemplos(n: int) -> list[tuple[str, str]]:
    """Pares (descripcion, categoria) recientes categorizados a mano."""
    if n <= 0:
        return []
    from db import _conn
    with _conn() as conn:
        rows = conn.execute(
            """SELECT descripcion, categoria, MAX(id) AS mx FROM gastos
               WHERE categoria_fuente='manual' AND categoria IS NOT NULL AND categoria!=''
                 AND descripcion IS NOT NULL AND descripcion!=''
               GROUP BY UPPER(descripcion), categoria
               ORDER BY mx DESC LIMIT ?""", (n,)).fetchall()
    return [(r["descripcion"], r["categoria"]) for r in rows]


def _prompt_lote(items: list[dict], cats: list[str], ejemplos: list[tuple[str, str]]) -> str:
    ej = "\n".join(f"- {d!r} → {c}" for d, c in ejemplos) or "(sin ejemplos todavía)"
    lines = "\n".join(
        f'{it["i"]}. {it["desc"]!r} | {"egreso" if it["monto"] > 0 else "ingreso/crédito"} '
        f'{abs(it["monto"]):.0f} | {it["fuente"] or "?"}'
        for it in items
    )
    return (
        "Sos un clasificador de gastos personales de un usuario argentino "
        "(tarjetas de crédito, Mercado Pago, cuentas bancarias).\n"
        "Asigná a cada movimiento UNA categoría de esta lista cerrada:\n"
        + ", ".join(cats) + "\n\n"
        "Reglas:\n"
        "- Usá exactamente el nombre de la lista; no inventes categorías.\n"
        "- Si ninguna encaja con razonable certeza, devolvé null (no adivines).\n"
        "- 'Transferencia' / 'Pago de Tarjeta' solo si es claramente eso.\n"
        "- Las descripciones suelen ser nombres de comercio truncados o con "
        "códigos de sucursal; interpretá el comercio real.\n\n"
        "Ejemplos de cómo categoriza este usuario:\n" + ej + "\n\n"
        "Movimientos (índice. descripción | tipo monto | fuente):\n" + lines + "\n\n"
        'Respondé SOLO un JSON: [{"i": <índice>, "categoria": "<nombre o null>"}, ...] '
        "con un objeto por movimiento."
    )


_modelo_descubierto: Optional[str] = None   # modelo de reemplazo que SÍ respondió
_candidatos: Optional[list] = None          # flash estables, del más nuevo al más viejo


def _listar_candidatos() -> list:
    """ListModels con la misma key: gemini-*-flash estables (sin lite/preview/exp)
    con generateContent, ordenados de la versión más nueva a la más vieja."""
    global _candidatos
    if _candidatos is not None:
        return _candidatos
    try:
        with httpx.Client(timeout=20.0) as client:
            r = client.get("https://generativelanguage.googleapis.com/v1beta/models",
                           headers={"x-goog-api-key": GEMINI_API_KEY},
                           params={"pageSize": 1000})
            r.raise_for_status()
            models = r.json().get("models", [])
    except Exception as exc:
        logger.warning("[ia-cat] no pude listar modelos de Gemini: %s", exc)
        return []
    found = []
    for m in models:
        name = str(m.get("name", "")).removeprefix("models/")
        if "generateContent" not in (m.get("supportedGenerationMethods") or []):
            continue
        mt = re.fullmatch(r"gemini-(\d+(?:\.\d+)?)-flash", name)
        if mt:
            found.append((float(mt.group(1)), name))
    _candidatos = [n for _, n in sorted(found, reverse=True)]
    if not _candidatos:
        logger.warning("[ia-cat] ListModels no devolvió ningún gemini-*-flash utilizable (%d modelos).",
                       len(models))
    return _candidatos


def _llamar_gemini(client, modelo: str, prompt: str):
    return client.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent",
        headers={"x-goog-api-key": GEMINI_API_KEY},
        json={"contents": [{"parts": [{"text": prompt}]}],
              "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}},
    )


def _gemini_json(prompt: str, modelo: str) -> Optional[list]:
    """Prueba el modelo configurado (o el último que funcionó); si da 404/429/5xx
    recorre los candidatos de ListModels hasta que uno responda y lo cachea."""
    global _modelo_descubierto
    if not GEMINI_API_KEY:
        return None
    primero = _modelo_descubierto or modelo
    probar = [primero]
    resp = None
    usado = primero
    try:
        with httpx.Client(timeout=45.0) as client:
            resp = _llamar_gemini(client, primero, prompt)
            if resp.status_code in (404, 429) or resp.status_code >= 500:
                for alt in _listar_candidatos():
                    if alt in probar:
                        continue
                    probar.append(alt)
                    r2 = _llamar_gemini(client, alt, prompt)
                    if r2.status_code < 400:
                        resp, usado = r2, alt
                        if alt != _modelo_descubierto:
                            _modelo_descubierto = alt
                            logger.warning("[ia-cat] '%s' no disponible; usando '%s'. "
                                           "Fijalo en Config → Categorización → Modelo.", primero, alt)
                        break
                    resp = r2
                    logger.info("[ia-cat] modelo %s respondió %s", alt, r2.status_code)
            resp.raise_for_status()
            text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
        data = json.loads(text)
        return data if isinstance(data, list) else None
    except Exception as exc:
        body = ""
        resp_ = getattr(exc, "response", None)
        if resp_ is not None:
            body = " | " + (resp_.text or "")[:200].replace("\n", " ")
        logger.warning("[ia-cat] Gemini (%s) falló: %s%s", ",".join(probar), exc, body)
        return None


def _categorize_batch(items: list[dict]) -> tuple[dict[int, str], set[int]]:
    """Devuelve ({i: categoria}, {i que Gemini SÍ respondió}). Si la llamada falla,
    esos i no figuran en el segundo conjunto (no se consideran 'sin resolver')."""
    if not items or not GEMINI_API_KEY:
        return {}, set()
    c = _cfg()
    cats = _categorias_disponibles()
    canon = {x.casefold(): x for x in cats}
    ejemplos = _ejemplos(c["ejemplos"])
    out: dict[int, str] = {}
    answered: set[int] = set()
    for k in range(0, len(items), c["lote"]):
        chunk = items[k:k + c["lote"]]
        data = _gemini_json(_prompt_lote(chunk, cats, ejemplos), c["modelo"])
        if not data:
            continue
        answered.update(it["i"] for it in chunk)
        for row in data:
            try:
                i = int(row.get("i"))
                cat = row.get("categoria")
            except (AttributeError, TypeError, ValueError):
                continue
            if isinstance(cat, str) and cat.strip().casefold() in canon:
                out[i] = canon[cat.strip().casefold()]
    return out, answered


def categorize_batch(items: list[dict]) -> dict[int, str]:
    """items: [{"i", "desc", "monto", "fuente"}] → {i: categoria} (solo válidas)."""
    return _categorize_batch(items)[0]


def _historial(descs: list[str], mayoria: int = 80) -> tuple[dict[str, str], set[str]]:
    """
    Para cada descripción exacta (sin distinguir mayúsculas) con historial manual:
    si la categoría más usada llega a `mayoria` % de las veces, se reutiliza.
    Si no (p. ej. «Transferencia: Varios», que se usa para cosas muy distintas),
    la descripción es ambigua: se devuelve aparte para dejarla a mano.
    """
    from db import _conn
    res: dict[str, str] = {}
    ambiguas: set[str] = set()
    if not descs:
        return res, ambiguas
    with _conn() as conn:
        for d in descs:
            rows = conn.execute(
                """SELECT categoria, COUNT(*) n FROM gastos
                   WHERE UPPER(descripcion)=UPPER(?) AND categoria_fuente='manual'
                     AND categoria IS NOT NULL AND categoria!=''
                   GROUP BY categoria ORDER BY n DESC""", (d,)).fetchall()
            if not rows:
                continue
            total = sum(r["n"] for r in rows)
            if rows[0]["n"] * 100 >= mayoria * total:
                res[d] = rows[0]["categoria"]
            else:
                ambiguas.add(d)
    return res, ambiguas


def categorize_pending(limit: int = 300, force: bool = False) -> dict:
    """
    Categoriza los gastos sin categoría del usuario actual (userctx).
    force=True ignora el flag `ia_auto` (botón manual) y la caché de no-resueltos.
    """
    from db import _conn
    c = _cfg()
    if not force and not c["auto"]:
        return {"ok": True, "skipped": "ia_auto desactivado", "categorizados": 0}
    if force:
        _unresolved.clear()

    with _conn() as conn:
        rows = conn.execute(
            """SELECT id, descripcion, monto, fuente FROM gastos
               WHERE (categoria IS NULL OR categoria='')
                 AND (categoria_fuente IS NULL OR categoria_fuente!='manual')
                 AND descripcion IS NOT NULL AND descripcion!=''
               ORDER BY fecha DESC, id DESC LIMIT ?""", (limit,)).fetchall()
    if not rows:
        return {"ok": True, "categorizados": 0, "pendientes": 0}

    by_desc: dict[str, list] = {}
    for r in rows:
        by_desc.setdefault(r["descripcion"], []).append(r)

    resolved: dict[str, tuple[str, str]] = {}   # desc → (categoria, fuente)

    # 1) historial manual (solo con mayoría clara; las ambiguas quedan para elegir a mano)
    ambiguas: set[str] = set()
    if c["historial"]:
        hist, ambiguas = _historial(list(by_desc), c["mayoria"])
        for d, cat in hist.items():
            resolved[d] = (cat, "historial")

    # 2) Gemini en lote, una consulta por descripción distinta. Las ambiguas no van:
    #    si vos mismo la categorizás de formas distintas, la IA tampoco puede saber.
    pend = [d for d in by_desc if d not in resolved and d not in ambiguas and d not in _unresolved]
    idx = {i: d for i, d in enumerate(pend)}
    items = []
    for i, d in idx.items():
        r0 = by_desc[d][0]
        items.append({"i": i, "desc": d, "monto": float(r0["monto"] or 0),
                      "fuente": r0["fuente"] or ""})
    ia, answered = _categorize_batch(items)
    for i, d in idx.items():
        if i in ia:
            resolved[d] = (ia[i], "ia")
        elif i in answered:
            _unresolved.add(d)   # Gemini respondió null: no reintentar; un fallo de red sí se reintenta

    updates = [(cat, src, r["id"])
               for d, (cat, src) in resolved.items() for r in by_desc[d]]
    if updates:
        with _conn() as conn:
            conn.executemany(
                "UPDATE gastos SET categoria=?, categoria_fuente=? WHERE id=? "
                "AND (categoria IS NULL OR categoria='')", updates)

    aprendidas = 0
    if c["aprender"]:
        from categorizer import auto_add_keyword_to_rule
        for d, (cat, src) in resolved.items():
            if src == "ia" and auto_add_keyword_to_rule(d, cat):
                aprendidas += 1

    logger.info("[ia-cat] %d gastos categorizados (%d por historial, %d por IA), "
                "%d sin resolver, %d reglas nuevas.",
                len(updates), sum(1 for v in resolved.values() if v[1] == "historial"),
                sum(1 for v in resolved.values() if v[1] == "ia"),
                len(pend) - sum(1 for d in pend if d in resolved), aprendidas)
    return {"ok": True, "categorizados": len(updates),
            "sin_resolver": len([d for d in by_desc if d not in resolved]),
            "reglas_aprendidas": aprendidas}


def categorize_pending_all_users() -> None:
    """Job horario del scheduler: corre `categorize_pending` por cada usuario."""
    from userctx import _user_data_dir
    root = os.environ.get("DATA_DIR", "/data")
    try:
        dirs = [os.path.join(root, e) for e in os.listdir(root)
                if os.path.exists(os.path.join(root, e, "gastos.db"))]
    except FileNotFoundError:
        return
    for d in dirs:
        token = _user_data_dir.set(d)
        try:
            categorize_pending()
        except Exception as exc:
            logger.warning("[ia-cat] error en %s: %s", d, exc)
        finally:
            _user_data_dir.reset(token)
