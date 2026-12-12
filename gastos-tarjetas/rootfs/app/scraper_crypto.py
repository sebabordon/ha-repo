"""
Encryption helpers para credenciales de scrapers.

Diseño:
  - Siempre se cifra con Fernet (AES-128-CBC + HMAC-SHA256). La clave es
    SCRAPER_ENCRYPTION_KEY si está seteada; si no, una clave aleatoria que se
    autogenera en /data/scraper_key (0600). Se descifra con ambas.
  - Si `cryptography` NO está instalada → loguea error y guarda plaintext.
  - El backup completo del admin NO incluye scraper_key: un backup robado
    no trae las credenciales descifrables.

El flag `is_encrypted` se persiste en la DB junto con el ciphertext para que
cada fila se pueda descifrar independientemente del estado actual del env var.

Habilitar encryption en el add-on:
  1. `pip install cryptography` (o agregarlo a requirements.txt + rebuild)
  2. Setear `SCRAPER_ENCRYPTION_KEY=<string-cualquiera-largo-y-secreto>` en
     la config del add-on de HA (variables de entorno).
  3. Reiniciar el add-on. Las próximas escrituras quedan encriptadas; las
     viejas se siguen leyendo en plaintext hasta que se reescriban.

Rotación de key: requiere descifrar con la key vieja + re-escribir con la nueva.
No implementado todavía — el primer flujo es "set once".
"""

import logging
import os

logger = logging.getLogger(__name__)

_KEY_ENV = "SCRAPER_ENCRYPTION_KEY"
KEY_FILENAME = "scraper_key"


def _env_key() -> str:
    return (os.environ.get(_KEY_ENV) or "").strip()


def _key_file() -> str:
    return os.path.join(os.environ.get("DATA_DIR", "/data"), KEY_FILENAME)


def _file_key() -> str:
    """Clave autogenerada en /data/scraper_key (0600). Se crea en el primer uso,
    así las credenciales de scrapers quedan SIEMPRE cifradas aunque el usuario
    no haya configurado scraper_encryption_key. Creación atómica (O_EXCL): si
    dos procesos compiten, ambos terminan leyendo la misma clave."""
    path = _key_file()
    try:
        with open(path) as f:
            k = f.read().strip()
        if k:
            return k
    except FileNotFoundError:
        pass
    except OSError as exc:
        logger.error("No se pudo leer %s: %s", path, exc)
        return ""
    import secrets
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(48))
        logger.info("scraper_key generada en %s", path)
    except FileExistsError:
        pass
    except OSError as exc:
        logger.error("No se pudo crear %s: %s — credenciales sin cifrar", path, exc)
        return ""
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def _fernet_de(raw: str):
    import base64
    import hashlib
    from cryptography.fernet import Fernet
    # Derivar una key Fernet (32 bytes b64-encoded) desde la entropía dada.
    digest = hashlib.sha256(raw.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _get_fernet():
    """
    Devuelve un cifrador listo para usar, o None si no se puede cifrar.
    Cifra con la clave del add-on (scraper_encryption_key) si está; si no, con la
    autogenerada. Descifra con ambas: si el usuario configura la clave después,
    lo cifrado antes con la autogenerada se sigue leyendo (y se re-cifra al
    reescribirse).
    """
    try:
        from cryptography.fernet import MultiFernet
    except ImportError:
        if not _logged_missing_dep[0]:
            logger.error(
                "El paquete `cryptography` no está instalado. Las credenciales "
                "se guardarán en PLAINTEXT. Instalalo (requirements.txt)."
            )
            _logged_missing_dep[0] = True
        return None
    raws = []
    env = _env_key()
    if env:
        raws.append(env)
    fk = _file_key()
    if fk and fk not in raws:
        raws.append(fk)
    if not raws:
        return None
    ferns = [_fernet_de(r) for r in raws]
    return ferns[0] if len(ferns) == 1 else MultiFernet(ferns)


# flag mutable de módulo (lista para que sea referenciable en _get_fernet)
_logged_missing_dep = [False]


def is_encryption_available() -> bool:
    """True si hay alguna clave y el dep cryptography es importable."""
    return _get_fernet() is not None


def encrypt_str(plaintext: str) -> tuple[str, bool]:
    """
    Encripta `plaintext` si la encryption está disponible.
    Devuelve (data, is_encrypted_flag).
    Si no hay encryption disponible: (plaintext, False).
    """
    if plaintext is None:
        return ("", False)
    f = _get_fernet()
    if f is None:
        return (plaintext, False)
    try:
        token = f.encrypt(plaintext.encode("utf-8")).decode("ascii")
        return (token, True)
    except Exception as exc:
        logger.warning("encrypt_str falló (%s) — guardando plaintext", exc)
        return (plaintext, False)


def decrypt_str(data: str, is_encrypted: bool) -> str:
    """
    Descifra `data` si is_encrypted=True. Devuelve plaintext.
    Si is_encrypted=False, devuelve `data` tal cual.
    Si is_encrypted=True pero la key no está disponible, raise RuntimeError
    (mejor fallar fuerte que devolver basura ilegible).
    """
    if data is None or data == "":
        return ""
    if not is_encrypted:
        return data
    f = _get_fernet()
    if f is None:
        raise RuntimeError(
            "Datos encriptados encontrados pero SCRAPER_ENCRYPTION_KEY no "
            "está disponible (o cryptography no está instalado). Configurá "
            "la env var con la misma key usada al encriptar."
        )
    return f.decrypt(data.encode("ascii")).decode("utf-8")
