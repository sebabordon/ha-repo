"""
Lectura acotada de archivos subidos y de miembros de un .zip.

El contenedor es COMPARTIDO entre usuarios: una subida enorme o un zip-bomb
(un .zip chico que descomprime a GB) puede dejar sin memoria al add-on para
todos. Por eso nunca se usa `await file.read()` ni `zf.read()` sin tope.
"""
from fastapi import HTTPException

MB = 1024 * 1024

# Topes por tipo de subida (generosos: un resumen PDF pesa < 5 MB, un backup
# per-usuario típico < 50 MB).
TOPE_RESUMEN  = 50 * MB     # PDF / XLSX / CSV de un banco
TOPE_REGLAS   = 5 * MB      # rules.yaml
TOPE_BACKUP   = 1024 * MB   # backup .zip de un usuario, con sus resúmenes (se procesa en disco)
TOPE_BACKUP_TODO = 4096 * MB  # backup completo del admin (todos los usuarios)

_CHUNK = MB


def _demasiado_grande(limite: int) -> HTTPException:
    return HTTPException(413, f"El archivo supera el máximo permitido ({limite // MB} MB).")


async def leer_subida(file, limite: int) -> bytes:
    """Lee un UploadFile de a pedazos; corta con 413 apenas pasa `limite`."""
    partes, total = [], 0
    while True:
        chunk = await file.read(_CHUNK)
        if not chunk:
            break
        total += len(chunk)
        if total > limite:
            raise _demasiado_grande(limite)
        partes.append(chunk)
    return b"".join(partes)


def leer_del_zip(zf, nombre: str, limite: int) -> bytes:
    """Lee un miembro del zip sin descomprimir más de `limite` bytes.

    No alcanza con mirar `file_size` del encabezado (se puede falsear): se lee
    con tope real y se rechaza si sobra un byte.
    """
    if zf.getinfo(nombre).file_size > limite:
        raise _demasiado_grande(limite)
    with zf.open(nombre) as f:
        data = f.read(limite + 1)
    if len(data) > limite:
        raise _demasiado_grande(limite)
    return data


def abrir_zip_subido(file, limite: int):
    """ZipFile sobre una subida SIN cargarla en memoria (Starlette ya la dejó en un
    temporal en disco). Corta si pesa más de `limite`, comprimida o descomprimida."""
    import zipfile
    f = file.file
    f.seek(0, 2)
    if f.tell() > limite:
        raise _demasiado_grande(limite)
    f.seek(0)
    try:
        zf = zipfile.ZipFile(f)
    except zipfile.BadZipFile:
        raise HTTPException(400, "El archivo no es un .zip válido.")
    if sum(i.file_size for i in zf.infolist()) > limite:
        raise _demasiado_grande(limite)
    return zf


def extraer_del_zip(zf, nombre: str, destino: str, limite: int) -> None:
    """Copia un miembro del zip a `destino` de a pedazos, con tope real."""
    total = 0
    with zf.open(nombre) as origen, open(destino, "wb") as salida:
        while True:
            chunk = origen.read(_CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > limite:
                raise _demasiado_grande(limite)
            salida.write(chunk)
