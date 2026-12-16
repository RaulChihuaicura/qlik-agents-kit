"""Configuración del kit que no va en el código: hoy, el servidor de Qlik Sense.

Vive en `config/kit.json` de la raíz del kit. Además, cada carpeta de trabajo se marca con
`.qlik-agents-kit/config.json` (versión, modo de aprobación y, opcionales, servidor de Sense y
`lider`). `lider` dice si la sesión actúa como el lider siempre (`siempre`, el valor si falta)
o solo cuando la persona lo pide con `/qlik-agents-kit:lider` (`a_pedido`).
"""
import json
from pathlib import Path

RAIZ_PLUGIN = Path(__file__).resolve().parent.parent
MARCADOR = Path(".qlik-agents-kit") / "config.json"
MODOS = ("local", "pr")
LIDER = ("siempre", "a_pedido")


def buscar_raiz(desde) -> Path | None:
    """Carpeta de trabajo que contiene el marcador, subiendo desde `desde`; None si no hay.

    Normaliza con `resolve()` porque Claude Code entrega rutas con barras invertidas,
    con barras normales o con nombres cortos 8.3.
    """
    inicio = Path(desde).resolve()
    if inicio.is_file():
        inicio = inicio.parent
    for carpeta in (inicio, *inicio.parents):
        if (carpeta / MARCADOR).is_file():
            return carpeta
    return None


def leer_config(raiz: Path) -> dict:
    """Lee y valida el marcador de la carpeta de trabajo `raiz`."""
    ruta = Path(raiz) / MARCADOR
    if not ruta.is_file():
        raise ValueError(f"Falta {ruta}: la carpeta no está marcada como carpeta de trabajo.")
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ValueError(f"{ruta} no es un JSON válido: {e}") from e
    if not isinstance(datos, dict) or datos.get("version") != 1:
        raise ValueError(f"{ruta}: se espera un objeto con \"version\": 1.")
    if datos.get("modo_aprobacion") not in MODOS:
        raise ValueError(f"{ruta}: \"modo_aprobacion\" debe ser uno de {MODOS}.")
    if datos.get("lider", "siempre") not in LIDER:
        raise ValueError(f"{ruta}: \"lider\" debe ser uno de {LIDER}.")
    return datos


def modo_aprobacion(raiz: Path) -> str:
    return leer_config(raiz)["modo_aprobacion"]


def modo_lider(raiz: Path) -> str:
    """`siempre` o `a_pedido`; un marcador sin el campo es `siempre`."""
    return leer_config(raiz).get("lider", "siempre")


def servidor_sense(raiz: Path | None = None) -> str:
    """Servidor de Qlik Sense: el del marcador de `raiz` si lo trae; si no, el de `config/kit.json`."""
    if raiz is not None and (Path(raiz) / MARCADOR).is_file():
        propio = leer_config(raiz).get("servidor_sense")
        if isinstance(propio, str) and propio.strip():
            return propio.strip()
    ruta = RAIZ_PLUGIN / "config" / "kit.json"
    if not ruta.is_file():
        raise ValueError(f"Falta {ruta}: no hay servidor de Qlik Sense configurado. "
                         "Fíjalo con `iniciar --servidor <host>`, o copia config/kit.ejemplo.json a config/kit.json.")
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ValueError(f"{ruta} no es un JSON válido: {e}") from e
    servidor = datos.get("servidor_sense") if isinstance(datos, dict) else None
    if not isinstance(servidor, str) or not servidor.strip():
        raise ValueError(f"{ruta} no trae la clave \"servidor_sense\".")
    return servidor.strip()
