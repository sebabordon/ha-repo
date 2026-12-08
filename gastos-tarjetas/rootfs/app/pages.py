"""
Piezas comunes de las páginas HTML que arma el servidor (app, carga rápida,
ingreso y administración).
"""
import re

from fastapi import Request

from config import APP_VERSION

# Prefijo de ingress de Home Assistant: solo se acepta una ruta simple, para que
# un encabezado manipulado no pueda inyectar HTML ni redirigir a otro sitio.
_SAFE_PREFIX_RE = re.compile(r'^(/[a-zA-Z0-9_/-]*)?$')


def safe_prefix(request: Request) -> str:
    prefix = request.headers.get("X-Ingress-Path", "")
    return prefix if _SAFE_PREFIX_RE.match(prefix) else ""


def base_css_link(prefix: str) -> str:
    """<link> a base.css (tokens, letra y tema compartidos), con versión para el caché."""
    return f'<link rel="stylesheet" href="{prefix}/static/base.css?v={APP_VERSION}">'
