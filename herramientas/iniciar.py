"""Crea la carpeta de trabajo del kit: marcador, `modelos/`, `cambios/` y `.gitignore`.

Nunca pisa nada que la persona ya tenga y nunca toca un `CLAUDE.md`. No supone git.
Salida: una línea por cosa, `creado: <ruta>`, `ya existía: <ruta>` o `aviso: <texto>`.
"""
import argparse
import json
import sys
from pathlib import Path

from herramientas.config_kit import LIDER, MARCADOR, MODOS, RAIZ_PLUGIN, buscar_raiz, leer_config
from herramientas.consola import preparar_salida


def _rel(raiz: Path, ruta: Path) -> str:
    return ruta.relative_to(raiz).as_posix()


def _escribir(raiz: Path, ruta: Path, texto: str, lineas: list[str]) -> None:
    """Escribe `texto` en `ruta` solo si no existe y registra el resultado."""
    if ruta.exists():
        lineas.append(f"ya existía: {_rel(raiz, ruta)}")
        return
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(texto, encoding="utf-8", newline="\n")
    lineas.append(f"creado: {_rel(raiz, ruta)}")


def _lf(texto: str) -> str:
    return texto.replace(chr(13) + chr(10), chr(10))


def _json(datos) -> str:
    return json.dumps(datos, ensure_ascii=False, indent=2) + "\n"


def _validar_lugar(raiz: Path) -> None:
    """Se niega a iniciar en la carpeta del usuario, en la raíz de una unidad o dentro de
    otra carpeta de trabajo: el marcador marcaría todo lo que cuelga de ahí."""
    resuelta = raiz.resolve()
    pedido = "crea una carpeta para el kit y corre iniciar dentro de ella."
    if resuelta == Path.home().resolve():
        raise ValueError(f"{resuelta} es tu carpeta de usuario: {pedido}")
    if resuelta.parent == resuelta:
        raise ValueError(f"{resuelta} es la raíz de una unidad: {pedido}")
    externa = buscar_raiz(resuelta.parent)
    if externa is not None:
        raise ValueError(f"{resuelta} está dentro de la carpeta de trabajo {externa}: "
                         "trabaja en esa o inicia una carpeta fuera de ella.")


def iniciar(raiz: Path, modo: str = "local", servidor: str | None = None,
            aprobadores: list[str] | None = None, lider: str = "siempre") -> list[str]:
    raiz = Path(raiz)
    if modo not in MODOS:
        raise ValueError(f"Modo desconocido: {modo!r}. Usa uno de {MODOS}.")
    if lider not in LIDER:
        raise ValueError(f"Lider desconocido: {lider!r}. Usa uno de {LIDER}.")
    aprobadores = [a.strip() for a in (aprobadores or []) if a and a.strip()]
    if modo == "pr" and not aprobadores:
        raise ValueError("El modo pr necesita al menos un aprobador (--aprobador LOGIN).")
    _validar_lugar(raiz)
    lineas: list[str] = []
    aviso_existente = "ya existía y no se cambió; edítalo a mano si hace falta"

    marcador = raiz / MARCADOR
    coincide = True  # False si la carpeta ya está marcada con otro modo o con un marcador roto
    if marcador.exists():
        lineas.append(f"ya existía: {_rel(raiz, marcador)}")
        if servidor:
            lineas.append(f"aviso: {_rel(raiz, marcador)} {aviso_existente}")
        try:
            config = leer_config(raiz)
        except ValueError as e:
            coincide = False
            lineas.append(f"aviso: el marcador no es válido y no se modificó, corrígelo a mano ({e})")
        else:
            actual = config["modo_aprobacion"]
            if actual != modo:
                coincide = False
                lineas.append(f"aviso: la carpeta sigue en modo {actual} y no se creó nada del modo {modo}; "
                              f"para cambiar de modo hay que editar el marcador a mano")
            lider_actual = config.get("lider", "siempre")
            if lider_actual != lider:
                lineas.append(f"aviso: la carpeta sigue con el lider {lider_actual} y no se cambió a {lider}; "
                              f"para cambiarlo hay que editar el marcador a mano")
    else:
        datos = {"version": 1, "modo_aprobacion": modo}
        if servidor:
            datos["servidor_sense"] = servidor
        if lider == "a_pedido":
            datos["lider"] = lider
        _escribir(raiz, marcador, _json(datos), lineas)

    for carpeta in ("modelos", "cambios"):
        destino = raiz / carpeta
        if destino.is_dir():
            lineas.append(f"ya existía: {carpeta}")
        else:
            destino.mkdir(parents=True, exist_ok=True)
            lineas.append(f"creado: {carpeta}")

    plantillas = RAIZ_PLUGIN / "plantillas"
    _escribir(raiz, raiz / ".gitignore", _lf((plantillas / "gitignore").read_text(encoding="utf-8")), lineas)

    if modo == "pr" and coincide:
        settings = raiz / ".claude" / "settings.json"
        existia = settings.exists()
        _escribir(raiz, settings, _lf((plantillas / "settings-modo-pr.json").read_text(encoding="utf-8")), lineas)
        if existia:
            lineas.append("aviso: .claude/settings.json ya existía y no se tocó; revisa que tenga los "
                          "permisos de plantillas/settings-modo-pr.json del kit")
        ruta_aprobadores = raiz / "config" / "aprobadores.json"
        existia = ruta_aprobadores.exists()
        _escribir(raiz, ruta_aprobadores, _json({"aprobadores": aprobadores}), lineas)
        if existia:
            lineas.append(f"aviso: {_rel(raiz, ruta_aprobadores)} {aviso_existente}")

    if (raiz / ".git").exists():
        lineas.append("aviso: hay un repositorio git; el pre-commit del escáner de credenciales se "
                      f'instala con `& "{Path(sys.executable).as_posix()}" -m herramientas.instalar_hooks`')
    if (raiz / "herramientas").exists():
        lineas.append("aviso: la carpeta herramientas/ de esta carpeta tapa al paquete del plugin; "
                      "hay que quitarla o moverla")
    return lineas


def main(argv: list[str] | None = None) -> int:
    preparar_salida()
    p = argparse.ArgumentParser(prog="python -m herramientas.iniciar", description=__doc__)
    p.add_argument("--modo", choices=MODOS, default="local")
    p.add_argument("--servidor", default=None, help="host de Qlik Sense")
    p.add_argument("--aprobador", action="append", default=[], help="login de GitHub; repetible")
    p.add_argument("--lider", choices=LIDER, default="siempre",
                   help="a_pedido: el lider se activa solo con /qlik-agents-kit:lider")
    a = p.parse_args(argv)
    try:
        for linea in iniciar(Path.cwd(), a.modo, a.servidor, a.aprobador, a.lider):
            print(linea)
    except (ValueError, OSError) as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
