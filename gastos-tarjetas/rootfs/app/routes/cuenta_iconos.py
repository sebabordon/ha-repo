"""Ícono de cada cuenta: emoji, imagen subida o traída del sitio del banco.

La imagen se guarda en la carpeta de datos del usuario (`iconos/`), no en el
repositorio, y se sirve desde la propia app con sesión: funciona sin internet.
Solo PNG, JPG, WebP, GIF e ICO (nunca SVG: puede llevar scripts), hasta 500 KB.
"Traer del sitio" hace que el servidor descargue una URL, así que se acota: solo
https, nada que apunte a la red interna, pocos saltos, tope de tamaño y tiempo.
"""
import ipaddress
import os
import re
import socket
import time
from html.parser import HTMLParser
from typing import Optional
from urllib.parse import urljoin, urlparse

import httpx
from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from auth import require_auth
from db import _conn
from uploads import leer_subida
from userctx import get_data_dir

router = APIRouter()

TOPE_IMG = 500 * 1024
TOPE_HTML = 300 * 1024
_FUENTE_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
_HOST_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9\-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def _tipo_imagen(b: bytes) -> Optional[tuple[str, str]]:
    """(extensión, media type) según los primeros bytes; None si no es una imagen permitida."""
    if b[:8] == b"\x89PNG\r\n\x1a\n":                 return ("png", "image/png")
    if b[:3] == b"\xff\xd8\xff":                      return ("jpg", "image/jpeg")
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":       return ("webp", "image/webp")
    if b[:6] in (b"GIF87a", b"GIF89a"):               return ("gif", "image/gif")
    if b[:4] == b"\x00\x00\x01\x00":                  return ("ico", "image/x-icon")
    return None


def _dir_iconos() -> str:
    d = os.path.join(get_data_dir(), "iconos")
    os.makedirs(d, exist_ok=True)
    return d


def _fuente_ok(fuente: str) -> str:
    if not _FUENTE_RE.match(fuente):
        raise HTTPException(400, "Cuenta inválida.")
    with _conn() as conn:
        if not conn.execute("SELECT 1 FROM cuentas WHERE fuente = ?", (fuente,)).fetchone():
            raise HTTPException(404, "La cuenta no existe.")
    return fuente


def _borrar_archivo(fuente: str) -> None:
    with _conn() as conn:
        r = conn.execute("SELECT icono_img FROM cuentas WHERE fuente = ?", (fuente,)).fetchone()
    if r and r["icono_img"]:
        try:
            os.remove(os.path.join(_dir_iconos(), os.path.basename(r["icono_img"])))
        except OSError:
            pass


def _guardar_imagen(fuente: str, data: bytes) -> None:
    t = _tipo_imagen(data)
    if not t:
        raise HTTPException(400, "Tiene que ser una imagen PNG, JPG, WebP, GIF o ICO (no SVG).")
    if len(data) > TOPE_IMG:
        raise HTTPException(413, "La imagen supera los 500 KB.")
    _borrar_archivo(fuente)
    nombre = f"{fuente}.{t[0]}"
    with open(os.path.join(_dir_iconos(), nombre), "wb") as f:
        f.write(data)
    with _conn() as conn:
        conn.execute("UPDATE cuentas SET icono_img = ?, icono_v = ? WHERE fuente = ?",
                     (nombre, int(time.time()), fuente))


@router.get("/cuentas/{fuente}/icono")
def get_icono(fuente: str, request: Request):
    require_auth(request)
    _fuente_ok(fuente)
    with _conn() as conn:
        r = conn.execute("SELECT icono_img FROM cuentas WHERE fuente = ?", (fuente,)).fetchone()
    if not r or not r["icono_img"]:
        raise HTTPException(404, "Sin imagen.")
    ruta = os.path.join(_dir_iconos(), os.path.basename(r["icono_img"]))
    if not os.path.isfile(ruta):
        raise HTTPException(404, "Sin imagen.")
    with open(ruta, "rb") as f:
        t = _tipo_imagen(f.read(16))
    return FileResponse(ruta, media_type=t[1] if t else "application/octet-stream",
                        headers={"Cache-Control": "private, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"})


@router.put("/cuentas/{fuente}/icono")
def put_icono_emoji(fuente: str, body: dict, request: Request):
    """Emoji de la cuenta ('' = quitarlo)."""
    require_auth(request)
    _fuente_ok(fuente)
    emoji = str(body.get("emoji") or "").strip()
    if len(emoji) > 12:
        raise HTTPException(400, "Un solo emoji.")
    with _conn() as conn:
        conn.execute("UPDATE cuentas SET icono_emoji = ?, icono_v = ? WHERE fuente = ?",
                     (emoji or None, int(time.time()), fuente))
    return {"ok": True}


@router.delete("/cuentas/{fuente}/icono")
def delete_icono(fuente: str, request: Request):
    """Quita la imagen y el emoji."""
    require_auth(request)
    _fuente_ok(fuente)
    _borrar_archivo(fuente)
    with _conn() as conn:
        conn.execute("UPDATE cuentas SET icono_img = NULL, icono_emoji = NULL, icono_v = ? WHERE fuente = ?",
                     (int(time.time()), fuente))
    return {"ok": True}


@router.post("/cuentas/{fuente}/icono-imagen")
async def post_icono_imagen(fuente: str, request: Request, file: UploadFile = File(...)):
    require_auth(request)
    _fuente_ok(fuente)
    data = await leer_subida(file, TOPE_IMG)
    _guardar_imagen(fuente, data)
    return {"ok": True}


# ── Traer del sitio ──────────────────────────────────────────────────────────

def _publico(host: str) -> bool:
    """¿El host resuelve solo a direcciones públicas? (nada de localhost ni red interna)"""
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    if not infos:
        return False
    for i in infos:
        ip = ipaddress.ip_address(i[4][0])
        if not ip.is_global:
            return False
    return True


def _descargar(url: str, tope: int) -> tuple[bytes, str]:
    """GET acotado: https, host público en cada salto (máx. 3 redirecciones), tope de bytes."""
    for _ in range(4):
        u = urlparse(url)
        if u.scheme != "https" or not u.hostname or u.username or u.password or (u.port not in (None, 443)):
            raise HTTPException(400, "Solo se permiten direcciones https.")
        if not _HOST_RE.match(u.hostname.lower()) or not _publico(u.hostname):
            raise HTTPException(400, "Esa dirección no es un sitio público.")
        with httpx.stream("GET", url, timeout=6.0, follow_redirects=False,
                          headers={"User-Agent": "Mozilla/5.0 (compatible; SnapBudget)"}) as r:
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                url = urljoin(url, r.headers["location"])
                continue
            if r.status_code != 200:
                raise HTTPException(502, f"El sitio respondió {r.status_code}.")
            partes, total = [], 0
            for chunk in r.iter_bytes():
                total += len(chunk)
                if total > tope:
                    raise HTTPException(413, "El archivo del sitio es demasiado grande.")
                partes.append(chunk)
            return b"".join(partes), url
    raise HTTPException(502, "Demasiadas redirecciones.")


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items: list[tuple[int, str]] = []

    def handle_starttag(self, tag, attrs):
        if tag != "link":
            return
        a = {k.lower(): (v or "") for k, v in attrs}
        rel = a.get("rel", "").lower()
        href = a.get("href", "")
        if not href or "icon" not in rel or href.lower().split("?")[0].endswith(".svg"):
            return
        m = re.match(r"(\d+)x\d+", a.get("sizes", ""))
        peso = (1000 if "apple-touch" in rel else 0) + (int(m.group(1)) if m else 0)
        self.items.append((peso, href))


@router.post("/cuentas/{fuente}/icono-sitio")
def post_icono_sitio(fuente: str, body: dict, request: Request):
    """Busca el ícono en el sitio (apple-touch-icon, icon o favicon.ico) y lo guarda."""
    require_auth(request)
    _fuente_ok(fuente)
    dom = re.sub(r"^https?://", "", str(body.get("dominio") or "").strip().lower()).split("/")[0].split("?")[0]
    if not _HOST_RE.match(dom):
        raise HTTPException(400, "Escribí un dominio, por ejemplo galicia.com.ar.")
    base = f"https://{dom}/"
    candidatos: list[str] = []
    try:
        html, url_final = _descargar(base, TOPE_HTML)
        p = _Links()
        p.feed(html.decode("utf-8", "ignore"))
        candidatos = [urljoin(url_final, h) for _, h in sorted(p.items, key=lambda x: -x[0])]
    except HTTPException:
        pass
    candidatos.append(urljoin(base, "/favicon.ico"))
    for c in candidatos[:6]:
        try:
            data, _ = _descargar(c, TOPE_IMG)
        except (HTTPException, httpx.HTTPError):
            continue
        if _tipo_imagen(data):
            _guardar_imagen(fuente, data)
            return {"ok": True}
    raise HTTPException(404, "No encontré un ícono en ese sitio. Probá subir una imagen.")
