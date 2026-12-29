#!/usr/bin/env python3
"""Lleva el add-on calibre-web-nextgen a la versión upstream indicada.

Uso: bump_calibre_web_nextgen.py vX.Y.Z [--check]

Actualiza el tag de la imagen (Dockerfile), `version:` (config.yaml) y el
CHANGELOG. Imprime la versión nueva, o nada si no hay que actualizar.
Con --check no escribe nada.
"""
import pathlib
import re
import sys

ADDON = pathlib.Path("calibre-web-nextgen")
IMAGE = "ghcr.io/new-usemame/calibre-web-nextgen"


def parts(version):
    return tuple(int(n) for n in version.split("."))


def main():
    tag = sys.argv[1]
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        sys.exit(f"Tag inesperado: {tag!r}")
    latest = tag[1:]

    dockerfile = ADDON / "Dockerfile"
    text = dockerfile.read_text()
    pin = re.compile(rf"({re.escape(IMAGE)}:v)(\d+\.\d+\.\d+)")
    match = pin.search(text)
    if not match:
        sys.exit(f"No encontré el tag de {IMAGE} en {dockerfile}")
    current = match.group(2)
    if parts(latest) <= parts(current):
        return

    print(latest)
    if "--check" in sys.argv:
        return

    dockerfile.write_text(pin.sub(rf"\g<1>{latest}", text))

    config = ADDON / "config.yaml"
    new_config, count = re.subn(
        r'^version: ".*"$', f'version: "{latest}"', config.read_text(), flags=re.M
    )
    if count != 1:
        sys.exit(f"No encontré `version:` en {config}")
    config.write_text(new_config)

    changelog = ADDON / "CHANGELOG.md"
    title, _, rest = changelog.read_text().partition("\n\n")
    entry = (
        f"## {latest}\n"
        f"- Actualización automática de Calibre-Web-NextGen v{current} → v{latest}. "
        "Ver las [release notes](https://github.com/new-usemame/Calibre-Web-NextGen/releases) "
        "antes de aplicar el update."
    )
    changelog.write_text(f"{title}\n\n{entry}\n\n{rest}")


if __name__ == "__main__":
    main()
