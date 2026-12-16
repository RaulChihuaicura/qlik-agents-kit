"""Lectura y validación de la ficha de un modelo (modelos/<modelo>/ficha.md).

Uso: python -m herramientas.ficha <carpeta del modelo>
Sale con 0 si la ficha no tiene problemas y con 1 si los tiene.
"""
import argparse
import datetime
import re
import sys
from pathlib import Path

import yaml

from herramientas.consola import preparar_salida
from herramientas.esquema import PLATAFORMAS, TIPOS_MODELO

CAMPOS_FICHA = (
    "plataforma", "app_publicada", "copia_trabajo", "dueno_tecnico", "area_negocio",
    "tipo_modelo", "tipo_modelo_confirmado_por", "ultima_extraccion",
)
_GUID = re.compile(r"^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
_FRONTMATTER = re.compile(r"\A\ufeff?---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)


def leer_ficha(ruta: Path) -> dict:
    texto = Path(ruta).read_text(encoding="utf-8")
    m = _FRONTMATTER.match(texto)
    if not m:
        raise ValueError(f"{ruta}: la ficha no tiene frontmatter entre líneas '---'.")
    datos = yaml.safe_load(m.group(1))
    if datos is None:
        return {}
    if not isinstance(datos, dict):
        raise ValueError(f"{ruta}: el frontmatter no es una lista de campos.")
    return datos


def _vacio(valor) -> bool:
    return valor is None or (isinstance(valor, str) and not valor.strip())


def validar_ficha(ficha: dict) -> list[str]:
    problemas = []
    for campo in CAMPOS_FICHA:
        if campo not in ficha:
            problemas.append(f"Falta el campo '{campo}' en la ficha.")

    plataforma = ficha.get("plataforma")
    if _vacio(plataforma):
        problemas.append("El campo 'plataforma' está vacío.")
    elif plataforma not in PLATAFORMAS:
        problemas.append(
            f"La plataforma {plataforma!r} no es válida. Valores: {', '.join(PLATAFORMAS)}."
        )

    app = ficha.get("app_publicada")
    if "app_publicada" in ficha:
        if _vacio(app):
            problemas.append("El campo 'app_publicada' está vacío.")
        else:
            app = str(app).strip()
            if re.match(r"^[A-Za-z]:", app):
                problemas.append(
                    "'app_publicada' trae letra de unidad; usa la ruta UNC del recurso compartido."
                )
            elif plataforma in ("qlik-sense", "qlik-sense-qvf") and not _GUID.match(app):
                problemas.append("En Qlik Sense, 'app_publicada' debe ser un GUID.")

    tipo = ficha.get("tipo_modelo")
    if not _vacio(tipo):
        if tipo not in TIPOS_MODELO or tipo == "sin dato":
            validos = ", ".join(t for t in TIPOS_MODELO if t != "sin dato")
            problemas.append(f"El 'tipo_modelo' {tipo!r} no es válido. Valores: {validos}.")
        if _vacio(ficha.get("tipo_modelo_confirmado_por")):
            problemas.append(
                "Hay 'tipo_modelo' pero falta quién lo confirmó ('tipo_modelo_confirmado_por')."
            )

    ext = ficha.get("ultima_extraccion")
    if not _vacio(ext):
        if isinstance(ext, datetime.datetime):
            ext = ext.date()
        if not isinstance(ext, datetime.date):
            try:
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(ext).strip()):
                    raise ValueError
                datetime.date.fromisoformat(str(ext).strip())
            except ValueError:
                problemas.append(
                    f"'ultima_extraccion' {ext!r} no está en formato AAAA-MM-DD."
                )
    return problemas


def main(argv=None) -> int:
    preparar_salida()
    parser = argparse.ArgumentParser(description="Valida la ficha de un modelo")
    parser.add_argument("carpeta", type=Path, help="Carpeta del modelo, con ficha.md")
    args = parser.parse_args(argv)
    ruta = args.carpeta / "ficha.md"
    if not ruta.exists():
        print(f"No existe {ruta}.")
        return 1
    try:
        problemas = validar_ficha(leer_ficha(ruta))
    except (ValueError, yaml.YAMLError) as e:
        print(f"No se pudo leer la ficha: {e}")
        return 1
    for p in problemas:
        print(f"- {p}")
    if not problemas:
        print("La ficha no tiene problemas.")
    return 1 if problemas else 0


if __name__ == "__main__":
    sys.exit(main())
