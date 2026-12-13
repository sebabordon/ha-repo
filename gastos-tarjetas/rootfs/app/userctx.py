"""
Per-user data directory context.

Each authenticated user gets their own data directory:
    /data/{sanitized_email}/

containing:  gastos.db  |  rules.yaml  |  match_rules.yaml

A ContextVar holds the active directory for the current request so that all
DB / file operations automatically use the right user's data without any
changes to their call signatures.

Usuarios nuevos:  arrancan con una DB limpia que siembra init_db() (schema +
cuentas default + categorías) y un rules.yaml copiado de los DEFAULTS bundleados
(default_rules.yaml).  NO se copia data legacy de /data/gastos.db ni de ningún
otro usuario: hacerlo (como hacía la migración vieja "el primero que loguea se
queda con todo") entregaba la data de un usuario a otro.  Para asignar data
legacy a un usuario puntual, copiala manualmente a su dir antes de su 1er login:
    cp /data/gastos.db /data/{sanitized_email}/gastos.db
"""

import hashlib
import json
import os
import re
import shutil
import threading
from contextvars import ContextVar

# ── Base paths (fall back to env vars, mirroring config.py) ──────────────────
_DATA_DIR = os.environ.get("DATA_DIR", "/data")

# rules.yaml default bundleado (junto al código), para sembrar usuarios nuevos.
_BUNDLED_DEFAULT_RULES = os.path.join(os.path.dirname(__file__), "default_rules.yaml")

# ── Context variable ──────────────────────────────────────────────────────────
_user_data_dir: ContextVar[str | None] = ContextVar("user_data_dir", default=None)


def _sanitize(email: str) -> str:
    """Convert an e-mail address to a safe directory name."""
    return re.sub(r"[^a-zA-Z0-9._-]", "_", email.lower())


# ── Carpeta por usuario sin colisiones ────────────────────────────────────────
# _sanitize no es inyectiva ("a+b@x" y "a_b@x" dan lo mismo): sin más, dos
# emails distintos compartirían carpeta y base de datos. /data/userdirs.json
# registra qué email es dueño de cada carpeta; el primero que la usa se la
# queda (así las carpetas de hoy no cambian) y cualquier otro email que dé el
# mismo nombre recibe una carpeta con un sufijo del hash de su email.
_MAP_FILE = os.path.join(_DATA_DIR, "userdirs.json")
_map_lock = threading.Lock()
_dir_cache: dict[str, str] = {}


def _dir_name_for(email: str) -> str:
    email = email.lower()
    hit = _dir_cache.get(email)
    if hit:
        return hit
    base = _sanitize(email)
    with _map_lock:
        try:
            with open(_MAP_FILE) as f:
                owners = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            owners = {}
        owner = owners.get(base)
        if owner is None:
            owners[base] = email
            _guardar_mapa(owners)
            name = base
        elif owner == email:
            name = base
        else:
            name = f"{base}-{hashlib.sha256(email.encode()).hexdigest()[:10]}"
        _dir_cache[email] = name
    return name


def _guardar_mapa(owners: dict) -> None:
    try:
        os.makedirs(_DATA_DIR, exist_ok=True)
        tmp = _MAP_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(owners, f, indent=2)
        os.replace(tmp, _MAP_FILE)
    except OSError:
        pass


# ── Public getters ────────────────────────────────────────────────────────────

def get_data_dir() -> str:
    """Return the active user data directory, or the global default."""
    d = _user_data_dir.get()
    return d if d is not None else _DATA_DIR


def get_db_path() -> str:
    return os.path.join(get_data_dir(), "gastos.db")


def get_rules_file() -> str:
    return os.path.join(get_data_dir(), "rules.yaml")


def get_match_rules_file() -> str:
    return os.path.join(get_data_dir(), "match_rules.yaml")


# ── Context management ────────────────────────────────────────────────────────

def set_user_context(email: str):
    """
    Point the context at *email*'s data directory, creating it if needed.

    Para un usuario nuevo siembra su rules.yaml desde los defaults bundleados
    (para que tenga las categorías por defecto).  NUNCA copia data de otro
    usuario ni de /data/gastos.db raíz — la DB la crea limpia init_db().

    Returns a ContextVar token — call reset_user_context(token) when done.
    """
    user_dir = os.path.join(_DATA_DIR, _dir_name_for(email))
    os.makedirs(user_dir, exist_ok=True)

    # Set context BEFORE init_db() (que lo llama el middleware después) vea el path.
    token = _user_data_dir.set(user_dir)

    # Seed rules.yaml default para usuarios nuevos (no-op si ya existe).
    dest_rules = os.path.join(user_dir, "rules.yaml")
    if not os.path.exists(dest_rules) and os.path.exists(_BUNDLED_DEFAULT_RULES):
        try:
            shutil.copy2(_BUNDLED_DEFAULT_RULES, dest_rules)
        except OSError:
            pass  # no-fatal — categorizer trata rules.yaml ausente como vacío

    return token


def apartar_datos_usuario(email: str) -> str | None:
    """
    Al eliminar un usuario, aparta su carpeta de datos a /data/_eliminados/<carpeta>-<fecha>
    (se mueve, no se borra: es recuperable a mano). Sin esto el mismo email, al volver a
    registrarse, heredaba todos los datos del anterior, y el scheduler seguía corriendo
    los scrapers de una cuenta ya eliminada. Devuelve la nueva ruta, o None si no había carpeta.
    """
    import time
    email = email.lower()
    nombre = _dir_name_for(email)
    origen = os.path.join(_DATA_DIR, nombre)
    destino = None
    if os.path.isdir(origen):
        papelera = os.path.join(_DATA_DIR, "_eliminados")
        os.makedirs(papelera, exist_ok=True)
        destino = os.path.join(papelera, f"{nombre}-{time.strftime('%Y%m%d_%H%M%S')}")
        shutil.move(origen, destino)
    # Libera el nombre de carpeta para quien se registre después con ese email.
    with _map_lock:
        _dir_cache.pop(email, None)
        try:
            with open(_MAP_FILE) as f:
                owners = json.load(f)
            if owners.get(nombre) == email:
                del owners[nombre]
                _guardar_mapa(owners)
        except (FileNotFoundError, json.JSONDecodeError):
            pass
    return destino


def reset_user_context(token) -> None:
    """Restore the previous context (call in a finally block)."""
    _user_data_dir.reset(token)
