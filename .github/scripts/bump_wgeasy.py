#!/usr/bin/env python3
"""Lleva el add-on wgeasy15plus a la versión upstream indicada.

Uso: bump_wgeasy.py v15.5.0

Solo toca la versión: el Dockerfile propio (fix de nftables para HAOS 18+)
se conserva. Si no hay nada que actualizar, no modifica nada. Un cambio de
major se rechaza: el add-on es "15+" y hay que revisarlo a mano.
"""
import datetime
import pathlib
import re
import sys

ADDON = pathlib.Path(__file__).resolve().parents[2] / "wgeasy15plus"


def parse(v):
    return tuple(int(x) for x in v.split("."))


def sub(path, pattern, repl):
    text, n = re.subn(pattern, repl, path.read_text(), count=1, flags=re.M)
    if n != 1:
        sys.exit(f"{path.name}: no encontré {pattern!r}")
    path.write_text(text)


def main():
    new = sys.argv[1].removeprefix("v")
    if not re.fullmatch(r"\d+\.\d+\.\d+", new):
        sys.exit(f"Versión inesperada: {sys.argv[1]!r}")

    dockerfile = ADDON / "Dockerfile"
    current = re.search(r"^FROM ghcr\.io/wg-easy/wg-easy:([\d.]+)$",
                        dockerfile.read_text(), re.M).group(1)
    if parse(new) <= parse(current):
        return
    if parse(new)[0] != parse(current)[0]:
        sys.exit(f"Cambio de major ({current} -> {new}): actualizar a mano.")

    sub(dockerfile, r"(wg-easy/wg-easy:)[\d.]+", rf"\g<1>{new}")
    sub(ADDON / "config.yaml", r'^version: "[^"]*"', f'version: "{new}"')
    sub(ADDON / "config.yaml", r"^upstream: .*$", f"upstream: {new}")
    sub(ADDON / "updater.json", r'("upstream_version": ")[^"]*', rf"\g<1>{new}")
    sub(ADDON / "updater.json", r'("last_update": ")[^"]*',
        rf"\g<1>{datetime.date.today().isoformat()}")

    changelog = ADDON / "CHANGELOG.md"
    changelog.write_text(
        f"## {new}\n\n- wg-easy {current} → {new}. Ver "
        f"[release notes](https://github.com/wg-easy/wg-easy/releases/tag/v{new}).\n\n"
        + changelog.read_text())
    print(new)


if __name__ == "__main__":
    main()
