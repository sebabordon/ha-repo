import time
from collections import defaultdict

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from auth import (
    create_user, verify_password, verify_admin, get_registration_enabled,
    ADMIN_EMAIL, issue_session_token, revoke_session_token,
)
from config import ALLOWED_DOMAIN
from sso_config import SSO_ENABLED, LOCAL_LOGIN_DISABLED
from pages import base_css_link, safe_prefix as _safe_prefix

_SSO_ERRORS = {
    "sso": "No se pudo completar el inicio de sesión con SSO.",
    "sso_domain": "Tu cuenta no está autorizada para esta app.",
}

# ── Rate limiting (in-memory, por IP real y por cuenta) ───────────────────────
_login_failures: dict[str, list[float]] = defaultdict(list)
_MAX_FAILURES  = 10   # por IP
_MAX_FAILURES_CUENTA = 15   # por email, venga de la IP que venga
_WINDOW_SECS   = 900  # 15 minutos


def _es_proxy_confiable(host: str) -> bool:
    """True si el peer TCP es una IP privada/loopback (el proxy de la LAN o HA)."""
    import ipaddress
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local


def _client_ip(request: Request) -> str:
    """IP usada como bucket del rate limiter.

    Por defecto, el peer TCP (no se puede falsificar). Pero detrás de un reverse
    proxy (Nginx Proxy Manager) el peer es SIEMPRE el proxy: todos compartirían
    bucket y diez fallos de cualquiera bloquearían el login de todos. Por eso,
    SOLO si el peer es una IP privada/loopback (un proxy nuestro, no un cliente
    que llegó directo al puerto) se usa la IP que ese proxy reporta:
    `X-Real-IP` (que el proxy pisa con la IP real) o, si no, la ÚLTIMA entrada de
    `X-Forwarded-For` (la que agregó el proxy; las anteriores las pone el cliente).
    Quien llega directo desde una IP pública no puede falsificarla.
    """
    peer = request.client.host if request.client else "unknown"
    if not _es_proxy_confiable(peer):
        return peer
    real = (request.headers.get("x-real-ip") or "").strip()
    if not real:
        xff = request.headers.get("x-forwarded-for") or ""
        real = xff.split(",")[-1].strip() if xff else ""
    return real or peer


def _is_rate_limited(key: str, limit: int = _MAX_FAILURES) -> bool:
    now = time.monotonic()
    _login_failures[key] = [t for t in _login_failures[key] if now - t < _WINDOW_SECS]
    if not _login_failures[key]:
        _login_failures.pop(key, None)
        return False
    return len(_login_failures[key]) >= limit


def _record_failure(key: str) -> None:
    _login_failures[key].append(time.monotonic())

router = APIRouter()

# Componentes propios de estas pantallas; reset, tokens y letra vienen de base.css.
_STYLE = """
<style>
  body{display:flex;justify-content:center;align-items:center;min-height:100vh}
  .card{background:var(--c-surface);padding:2rem;border-radius:var(--r-md);box-shadow:0 2px 12px rgba(0,0,0,.1);width:340px}
  h2{margin-bottom:1.5rem;text-align:center;font-size:var(--fs-lg);color:var(--color-accent)}
  .field{margin-bottom:1rem}
  input{width:100%;padding:.6rem .8rem;border:1px solid var(--c-border-strong);border-radius:var(--r-sm);font-size:var(--fs-md)}
  input:focus{outline:none;border-color:var(--color-accent)}
  .btn{width:100%;padding:.75rem;background:var(--color-accent);color:#fff;border:none;
       border-radius:var(--r-sm);font-size:var(--fs-md);cursor:pointer;margin-top:.25rem}
  .btn:hover{background:#0f3460}
  .btn-sso{display:block;text-align:center;text-decoration:none}
  .btn-sso-alt{background:var(--c-surface);color:var(--color-accent);border:1px solid var(--color-accent);margin-top:.5rem}
  .err{color:var(--c-danger-text);font-size:var(--fs-sm);margin-bottom:1rem;padding:.5rem;background:var(--c-danger-bg);border-radius:var(--r-sm)}
  .link{text-align:center;margin-top:1rem;font-size:var(--fs-sm);color:var(--text-muted)}
  .link a{color:var(--color-accent);text-decoration:none;font-weight:500}
</style>
"""


def _style(prefix: str) -> str:
    return base_css_link(prefix) + _STYLE

_LOGIN_HTML = """<!DOCTYPE html><html lang="es"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SnapBudget</title>{style}</head><body>
<div class="card">
  <h2>SnapBudget</h2>
  {error}
  <form method="post" action="{prefix}/auth/login">
    <div class="field"><input type="email" name="email" placeholder="Email (@{domain})" required autofocus></div>
    <div class="field"><input type="password" name="password" placeholder="Contraseña" required></div>
    <button class="btn" type="submit">Ingresar</button>
  </form>
  {sso_html}
  {register_link}
</div></body></html>"""

_SSO_ONLY_HTML = """<!DOCTYPE html><html lang="es"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SnapBudget</title>{style}</head><body>
<div class="card">
  <h2>SnapBudget</h2>
  {error}
  <a class="btn btn-sso"
     href="{prefix}/auth/sso/login">Iniciar sesión con SSO</a>
</div></body></html>"""

_REGISTER_HTML = """<!DOCTYPE html><html lang="es"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SnapBudget — Registro</title>{style}</head><body>
<div class="card">
  <h2>Crear cuenta</h2>
  {error}
  <form method="post" action="{prefix}/auth/register">
    <div class="field"><input type="email" name="email" placeholder="Email (@{domain})" required autofocus></div>
    <div class="field"><input type="password" name="password" placeholder="Contraseña" required minlength="8"></div>
    <div class="field"><input type="password" name="password2" placeholder="Repetir contraseña" required></div>
    <button class="btn" type="submit">Registrarme</button>
  </form>
  <div class="link"><a href="{prefix}/auth/login">Ya tengo cuenta</a></div>
</div></body></html>"""


def _render(template: str, error: str = "", ingress_prefix: str = "", **kwargs) -> HTMLResponse:
    err_html = f'<div class="err">{error}</div>' if error else ""
    register_link = (
        f'<div class="link"><a href="{ingress_prefix}/auth/register">Crear cuenta</a></div>'
        if get_registration_enabled() else ""
    )
    sso_html = (
        f'<a class="btn btn-sso btn-sso-alt" '
        f'href="{ingress_prefix}/auth/sso/login">Iniciar sesión con SSO</a>'
        if SSO_ENABLED else ""
    )
    return HTMLResponse(template.format(
        style=_style(ingress_prefix), error=err_html, domain=ALLOWED_DOMAIN,
        prefix=ingress_prefix, register_link=register_link, sso_html=sso_html, **kwargs
    ))


def _redirect(request: Request, path: str, status_code: int = 307) -> RedirectResponse:
    prefix = _safe_prefix(request)
    return RedirectResponse(f"{prefix}{path}", status_code=status_code)


@router.get("/login", response_class=HTMLResponse)
async def login_get(request: Request):
    if request.session.get("user"):
        return _redirect(request, "/")
    prefix = _safe_prefix(request)
    error = _SSO_ERRORS.get(request.query_params.get("error", ""), "")
    if LOCAL_LOGIN_DISABLED:
        err_html = f'<div class="err">{error}</div>' if error else ""
        return HTMLResponse(_SSO_ONLY_HTML.format(style=_style(prefix), error=err_html, prefix=prefix))
    return _render(_LOGIN_HTML, error, ingress_prefix=prefix)


@router.post("/login", response_class=HTMLResponse)
async def login_post(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
):
    prefix = _safe_prefix(request)
    if LOCAL_LOGIN_DISABLED:
        return _redirect(request, "/auth/login")
    ip = _client_ip(request)
    email = email.lower()
    k_ip, k_cta = f"ip:{ip}", f"cta:{email}"
    if _is_rate_limited(k_ip) or _is_rate_limited(k_cta, _MAX_FAILURES_CUENTA):
        return _render(_LOGIN_HTML, "Demasiados intentos fallidos. Intentá de nuevo en 15 minutos.",
                       ingress_prefix=prefix)
    is_admin = verify_admin(email, password)
    if is_admin or verify_password(email, password):
        request.session["user"] = {
            "email": email, "is_admin": is_admin,
            "stoken": issue_session_token(email),
        }
        _login_failures.pop(k_cta, None)
        return _redirect(request, "/", status_code=303)
    _record_failure(k_ip)
    _record_failure(k_cta)
    return _render(_LOGIN_HTML, "Email o contraseña incorrectos.", ingress_prefix=prefix)


@router.get("/register", response_class=HTMLResponse)
async def register_get(request: Request):
    prefix = _safe_prefix(request)
    if LOCAL_LOGIN_DISABLED:
        return _redirect(request, "/auth/login")
    if not get_registration_enabled():
        return _render(_LOGIN_HTML, "El registro de nuevos usuarios está deshabilitado.", ingress_prefix=prefix)
    return _render(_REGISTER_HTML, ingress_prefix=prefix)


@router.post("/register", response_class=HTMLResponse)
async def register_post(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    password2: str = Form(...),
):
    prefix = _safe_prefix(request)
    if LOCAL_LOGIN_DISABLED:
        return _redirect(request, "/auth/login")
    if not get_registration_enabled():
        return _render(_LOGIN_HTML, "El registro de nuevos usuarios está deshabilitado.", ingress_prefix=prefix)
    if password != password2:
        return _render(_REGISTER_HTML, "Las contraseñas no coinciden.", ingress_prefix=prefix)
    if len(password) < 8:
        return _render(_REGISTER_HTML, "La contraseña debe tener al menos 8 caracteres.", ingress_prefix=prefix)
    ok, err = create_user(email.lower(), password)
    if not ok:
        return _render(_REGISTER_HTML, err, ingress_prefix=prefix)
    request.session["user"] = {
        "email": email.lower(), "is_admin": False,
        "stoken": issue_session_token(email.lower()),
    }
    return _redirect(request, "/", status_code=303)


@router.get("/logout")
async def logout(request: Request):
    # Un sitio ajeno no puede cerrar la sesión con un <img src=".../logout">.
    if request.headers.get("sec-fetch-site") == "cross-site":
        return _redirect(request, "/")
    # Revocar el token de ESTA sesión server-side: aunque el navegador no borre
    # la cookie (iOS PWA standalone, cookie duplicada por path del proxy, etc.),
    # la cookie vieja deja de autenticar en el próximo request.
    user = request.session.get("user")
    if user and user.get("email"):
        revoke_session_token(user["email"], user.get("stoken", ""))
    request.session.clear()
    resp = _redirect(request, "/auth/login")
    # Borrado explícito además del que hace SessionMiddleware al ver la sesión
    # vacía — belt-and-suspenders con el mismo path con que se setea la cookie.
    resp.delete_cookie("session", path="/")
    return resp


@router.get("/me")
async def me(request: Request):
    user = request.session.get("user")
    if not user:
        return {}
    return {"email": user.get("email", ""), "is_admin": user.get("is_admin", False)}
