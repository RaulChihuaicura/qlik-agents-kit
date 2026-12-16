"""Instala el hook pre-commit que corre el escaner de credenciales sobre lo staged.

Uso, desde la raiz del repo git de la carpeta de trabajo:
    & "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.instalar_hooks

El hook usa el Python que corrio este instalador.
"""

import argparse
import subprocess
import sys
from pathlib import Path

from herramientas.consola import preparar_salida


def _raiz_repo() -> Path:
    salida = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return Path(salida)


def main(argv: list[str] | None = None, raiz: Path | None = None) -> int:
    preparar_salida()
    if argv is None and raiz is not None:
        argv = []
    argparse.ArgumentParser(
        prog="instalar_hooks",
        description="Instala el hook pre-commit que escanea credenciales en lo staged.",
    ).parse_args(argv)
    try:
        raiz = Path(raiz) if raiz is not None else _raiz_repo()
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("No se pudo ubicar la raiz del repositorio git.", file=sys.stderr)
        return 1

    try:
        ruta = subprocess.run(
            ["git", "rev-parse", "--git-path", "hooks"],
            cwd=raiz, capture_output=True, text=True, check=True,
        ).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        print(f"No se pudo ubicar la carpeta de hooks de {raiz}.", file=sys.stderr)
        return 1
    carpeta = Path(ruta)
    if not carpeta.is_absolute():
        carpeta = raiz / carpeta
    carpeta.mkdir(parents=True, exist_ok=True)

    # El pre-commit corre con el mismo Python que corrio el instalador: con la forma unica
    # es el del entorno del plugin, que trae el paquete herramientas en su ruta.
    python = f'"{Path(sys.executable).as_posix()}"'

    guion = (
        "#!/bin/sh\n"
        "# Escanea credenciales en lo staged antes de cada commit.\n"
        f"{python} -m herramientas.escanear_credenciales --staged\n"
        "exit $?\n"
    )
    destino = carpeta / "pre-commit"
    with open(destino, "w", encoding="utf-8", newline="\n") as f:
        f.write(guion)
    try:
        destino.chmod(0o755)
    except OSError:
        pass
    print(f"Hook instalado: {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
