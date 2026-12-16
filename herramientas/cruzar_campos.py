"""Cruce de campos: campos sin uso, campos llave y referencias `[nombre]` que no existen.

Lee un `extraccion.json` y no se conecta a Qlik. La salida trae solo nombres y ubicaciones
(`objeto <id>`, `medida <título>`, `variable <nombre>`), nunca el texto de una expresión.
"""
import argparse
import io
import json
import re
import sys
from pathlib import Path

from herramientas.consola import preparar_salida
from herramientas.esquema import EsquemaDesconocido, exigir_version
from herramientas.sintaxis import quitar_comentarios

# "qExpression" (atributos) y "colorExpression" (color) se midieron en el 007: 38 y 44 casos.
CLAVES_EXPRESION = frozenset({"qDef", "qFieldDefs", "qExpr", "qLabelExpression", "qCond", "qv",
                              "qExpression", "colorExpression"})
_CORCHETES = re.compile(r"\[([^\[\]]+)\]")


def _textos(valor, bajo_clave=False):
    """Strings que cuelgan de una clave de expresión, a cualquier profundidad."""
    if isinstance(valor, str):
        if bajo_clave:
            yield valor
    elif isinstance(valor, dict):
        for k, v in valor.items():
            yield from _textos(v, bajo_clave or k in CLAVES_EXPRESION)
    elif isinstance(valor, list):
        for v in valor:
            yield from _textos(v, bajo_clave)


def _titulo(o):
    t = ((o.get("propiedades") or {}).get("qMetaDef") or {}).get("title")
    return t if isinstance(t, str) and t.strip() else None


def _variable(v):
    return v.get("qName", v.get("nombre")), v.get("qDefinition", v.get("valor"))


def expresiones(inv):
    """Pares (dónde, texto) de todo lo que puede nombrar un campo."""
    salida = []
    qlikview = inv.get("plataforma") == "qlikview"
    for o in inv.get("objetos") or []:
        props = o.get("propiedades") or {}
        if qlikview:
            donde = f"objeto {o.get('id')}"
            if isinstance(props.get("campo"), str) and props["campo"]:
                salida.append((donde, props["campo"]))
            for e in props.get("expresiones") or []:
                if isinstance(e.get("definicion"), str) and e["definicion"]:
                    salida.append((donde, e["definicion"]))
            continue
        titulo = _titulo(o) if o.get("tipo") == "measure" else None
        donde = f"medida {titulo}" if titulo else f"objeto {o.get('id')}"
        salida += [(donde, t) for t in _textos(props)]
    if not qlikview:
        for v in inv.get("variables") or []:
            nombre, definicion = _variable(v)
            if isinstance(definicion, str) and definicion:
                salida.append((f"variable {nombre}", definicion))
    return salida


def _sin_expansiones(texto):
    """Quita cada `$(...)` completo, con sus paréntesis anidados."""
    salida, i, n = [], 0, len(texto)
    while i < n:
        if texto.startswith("$(", i):
            prof, i = 1, i + 2
            while i < n and prof:
                prof += (texto[i] == "(") - (texto[i] == ")")
                i += 1
        else:
            salida.append(texto[i])
            i += 1
    return "".join(salida)


def _nombres_conocidos(inv, campos):
    conocidos = set(campos)
    for o in inv.get("objetos") or []:
        props = o.get("propiedades") or {}
        if o.get("tipo") in ("measure", "dimension"):
            if _titulo(o):
                conocidos.add(_titulo(o))
        etiqueta = (props.get("qMeasure") or {}).get("qLabel")
        if isinstance(etiqueta, str) and etiqueta:
            conocidos.add(etiqueta)
    for v in inv.get("variables") or []:
        nombre = _variable(v)[0]
        if nombre:
            conocidos.add(nombre)
    return conocidos


def cruzar(inv):
    vacio = {"campos_sin_uso": [], "llaves": [], "referencias_inexistentes": []}
    modelo = inv.get("modelo_datos")
    if modelo is None:
        return {"aplica": False, "razon": "El inventario no trae modelo de datos.", **vacio}
    tablas = modelo.get("tablas") or []
    if any(t.get("campos") is None for t in tablas):
        return {"aplica": False,
                "razon": "Las tablas no traen sus campos (QlikView: el log solo da las tablas guardadas).",
                **vacio}
    campos = []
    for t in tablas:
        campos += [c for c in t["campos"] if c not in campos]
    llaves = sorted({c for k in modelo.get("llaves") or [] for c in k.get("campos") or []})
    limpias = [(donde, quitar_comentarios(texto)) for donde, texto in expresiones(inv)]

    def en_uso(campo):
        if any(t.strip() == campo for _, t in limpias):   # dimensión simple: el nombre pelado
            return True
        if " " in campo:
            return any(f"[{campo}]" in t for _, t in limpias)
        patron = re.compile(r"(?<!\w)" + re.escape(campo) + r"(?!\w)")
        return any(f"[{campo}]" in t or patron.search(t) for _, t in limpias)

    sin_uso = sorted(c for c in campos if c not in llaves and not en_uso(c))
    conocidos = _nombres_conocidos(inv, campos)
    donde_de = {}
    for donde, texto in limpias:
        for m in _CORCHETES.finditer(_sin_expansiones(texto)):
            nombre = m.group(1)
            if nombre.startswith("$") or nombre in conocidos:
                continue
            ubicaciones = donde_de.setdefault(nombre, [])
            if donde not in ubicaciones:
                ubicaciones.append(donde)
    inexistentes = [{"nombre": n, "donde": sorted(d)} for n, d in sorted(donde_de.items())]
    return {"aplica": True, "razon": None, "campos_sin_uso": sin_uso, "llaves": llaves,
            "referencias_inexistentes": inexistentes}


def main(argv=None):
    preparar_salida()
    parser = argparse.ArgumentParser(description="Cruza campos, llaves y referencias de una extracción")
    parser.add_argument("carpeta", type=Path, help="Carpeta del modelo, con extraccion.json")
    args = parser.parse_args(argv)
    ruta = args.carpeta / "extraccion.json"
    if not ruta.exists():
        print(f"No encuentro {ruta}. Extrae la app primero.", file=sys.stderr)
        return 1
    try:
        with io.open(ruta, encoding="utf-8") as fh:
            inv = json.load(fh)
        if "version_esquema" in inv:
            exigir_version(inv)
        r = cruzar(inv)
    except EsquemaDesconocido as error:
        print(str(error), file=sys.stderr)
        return 1
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"{ruta} está dañado o no tiene la forma esperada ({type(error).__name__}). "
              "Vuelve a extraer la app.", file=sys.stderr)
        return 1
    if not r["aplica"]:
        print(f"El cruce de campos no aplica: {r['razon']}")
        return 0
    print(f"Campos sin uso: {len(r['campos_sin_uso'])}")
    print(f"Campos llave: {len(r['llaves'])}")
    print(f"Referencias inexistentes: {len(r['referencias_inexistentes'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
