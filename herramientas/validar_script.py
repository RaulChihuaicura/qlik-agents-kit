"""Valida un script de carga de Qlik antes de pegarlo en el editor.

Uso: python -m herramientas.validar_script <archivo.qvs> [<archivo.qvs> ...]

Busca dos clases de error que cortan la recarga y que se ven sin los datos: SQL escrito
dentro de un LOAD y bloques de control sin cerrar. Busca además un `ErrorMode = 0` que queda
puesto, porque desde ahí la recarga sigue de largo ante cualquier falla. No reemplaza una recarga. Sale con 0 si
no encuentra nada, 1 si encuentra algo y 2 si no pudo leer un archivo.
"""
import argparse
import re
import sys
from pathlib import Path

from herramientas.consola import preparar_salida
from herramientas.sintaxis import quitar_comentarios

_I = re.IGNORECASE

_SQL_EN_LOAD = [
    ("having", re.compile(r"\bHAVING\b", _I),
     "HAVING no existe en un LOAD: filtra con Where en un LOAD precedente."),
    ("count-asterisco", re.compile(r"\bCOUNT\s*\(\s*\*\s*\)", _I),
     "Count(*) no existe en un LOAD: para contar filas usa Count(1)."),
    ("is-null", re.compile(r"\bIS\s+(?:NOT\s+)?NULL\b", _I),
     "IS NULL no existe en un LOAD: usa IsNull(campo) o Not IsNull(campo)."),
    ("between", re.compile(r"\bBETWEEN\b", _I),
     "BETWEEN no existe en un LOAD: usa campo >= a and campo <= b."),
    ("case-when", re.compile(r"\bCASE(?:\s+|[ \t]+[^\s;]+[ \t]+)WHEN\b", _I),
     "CASE WHEN no existe en un LOAD: usa If(), Pick() o Match()."),
    ("in-lista", re.compile(r"\bIN\s*\(", _I),
     "IN (lista) no existe en un LOAD: usa Match(campo, a, b)."),
    ("limit", re.compile(r"\bLIMIT\s+\d", _I),
     "LIMIT no existe en un LOAD: usa el prefijo First n."),
]

_INLINE = re.compile(r"(\bINLINE\s*\[)(.*?)(\])", _I | re.DOTALL)
_LITERAL = re.compile(r"'[^'\n]*'|\"[^\"\n]*\"|\[[^\]\n]*\]")
_ETIQUETA = re.compile(r"\s*(?:\[[^\]\n]*\]|\"[^\"\n]*\"|[^\s:;,()'\"\[\]]+)\s*:")
_TIPO = re.compile(r"\b(LOAD|SQL|SELECT)\b", _I)
_NO_ES_CARGA = re.compile(r"\s*(?:SET|LET|TRACE)\b", _I)

_ERRORMODE = re.compile(r"\s*(?:SET|LET)\s+ErrorMode\s*=\s*['\"]?\s*(\d*)", _I)

_ABRE = [
    ("IF", re.compile(r"\s*IF\b.*\bTHEN\b", _I)),
    ("FOR", re.compile(r"\s*FOR\s+(?:EACH\b|[^\s=]+\s*=)", _I)),
    ("SUB", re.compile(r"\s*SUB\s+\S", _I)),
    ("DO", re.compile(r"\s*DO\s*(?:$|(?:WHILE|UNTIL)\b)", _I)),
    ("SWITCH", re.compile(r"\s*SWITCH\s+\S", _I)),
]
_CIERRA = [
    ("IF", re.compile(r"\s*END\s*IF\b", _I)),
    ("FOR", re.compile(r"\s*NEXT\b", _I)),
    ("SUB", re.compile(r"\s*END\s*SUB\b", _I)),
    ("DO", re.compile(r"\s*LOOP\b", _I)),
    ("SWITCH", re.compile(r"\s*END\s*SWITCH\b", _I)),
]
_OTRO_CONTROL = re.compile(r"\s*(?:ELSEIF\b.*\bTHEN\b|ELSE\b|CASE\b|DEFAULT\b|EXIT\b)", _I)
_CIERRE_DE = {"IF": "END IF", "FOR": "NEXT", "SUB": "END SUB", "DO": "LOOP",
              "SWITCH": "END SWITCH"}


def _tapar(texto: str) -> str:
    return re.sub(r"[^\n]", " ", texto)


def _solo_codigo(texto: str) -> str:
    """Saca comentarios y tapa literales, nombres entre comillas y tablas INLINE.

    Conserva los saltos de línea, para que los números de línea no se muevan.
    """
    texto = quitar_comentarios(texto)
    texto = _INLINE.sub(lambda m: m[1] + _tapar(m[2]) + m[3], texto)
    return _LITERAL.sub(lambda m: m[0][0] + _tapar(m[0][1:-1]) + m[0][-1], texto)


def _es_load(sentencia: str) -> bool:
    if _NO_ES_CARGA.match(sentencia):
        return False
    tipo = _TIPO.search(sentencia)
    return bool(tipo) and tipo[1].upper() == "LOAD"


def _control(trozo: str):
    for nombre, patron in _ABRE:
        if patron.match(trozo):
            return "abre", nombre
    for nombre, patron in _CIERRA:
        if patron.match(trozo):
            return "cierra", nombre
    return ("otro", "") if _OTRO_CONTROL.match(trozo) else None


def _partir(texto: str):
    """Separa el código en sentencias (línea, texto) y controles (línea, acción, bloque).

    Una sentencia de control solo cuenta al inicio de una sentencia y termina con la línea;
    las demás terminan en `;`. Así un campo llamado `Next` dentro de un LOAD no es un cierre.
    """
    sentencias, controles = [], []
    actual, inicio = "", 0
    for numero, linea in enumerate(texto.splitlines(), 1):
        trozos = linea.split(";")
        for i, trozo in enumerate(trozos):
            termina = i < len(trozos) - 1
            if not actual.strip():
                control = _control(trozo)
                if control:
                    controles.append((numero, *control))
                    continue
                actual, inicio = "", numero
            actual += trozo + ("" if termina else "\n")
            if termina or _ETIQUETA.fullmatch(actual.rstrip()):
                sentencias.append((inicio, actual))
                actual = ""
    sentencias.append((inicio, actual))
    return sentencias, controles


def _bloques(controles) -> list[dict]:
    hallazgos, abiertos = [], []

    def sin_cerrar(numero, nombre):
        hallazgos.append({"linea": numero, "regla": "bloque-sin-cerrar",
                          "mensaje": f"{nombre} abierto sin su {_CIERRE_DE[nombre]}."})

    for numero, accion, nombre in controles:
        if accion == "abre":
            abiertos.append((numero, nombre))
        elif accion == "cierra":
            if nombre not in [n for _, n in abiertos]:
                hallazgos.append({"linea": numero, "regla": "cierre-sin-abrir",
                                  "mensaje": f"{_CIERRE_DE[nombre]} sin un {nombre} abierto."})
                continue
            while abiertos[-1][1] != nombre:
                sin_cerrar(*abiertos.pop())
            abiertos.pop()
    for abierto in abiertos:
        sin_cerrar(*abierto)
    return hallazgos


def _errormode(texto, sentencias) -> list[dict]:
    """El último `ErrorMode` del script, si lo deja en 0."""
    asigna = [inicio for inicio, sentencia in sentencias if _ERRORMODE.match(sentencia)]
    if not asigna:
        return []
    # El valor puede ir entre comillas, que en las sentencias ya están tapadas: se lee del texto.
    valores = _ERRORMODE.findall(quitar_comentarios(texto).splitlines()[asigna[-1] - 1])
    if valores[-1:] != ["0"]:
        return []
    return [{"linea": asigna[-1], "regla": "errormode-abierto",
             "mensaje": "ErrorMode queda en 0: la recarga ignora toda falla que siga. "
                        "Vuelve a SET ErrorMode = 1 apenas termine la carga opcional."}]


def validar(texto: str) -> dict:
    """Devuelve `loads` (cuántos LOAD revisó) y `hallazgos` (línea, regla y mensaje)."""
    sentencias, controles = _partir(_solo_codigo(texto))
    hallazgos = _bloques(controles) + _errormode(texto, sentencias)
    loads = 0
    for inicio, sentencia in sentencias:
        if not _es_load(sentencia):
            continue
        loads += 1
        for regla, patron, mensaje in _SQL_EN_LOAD:
            for m in patron.finditer(sentencia):
                hallazgos.append({"linea": inicio + sentencia.count("\n", 0, m.start()),
                                  "regla": regla, "mensaje": mensaje})
    hallazgos.sort(key=lambda h: (h["linea"], h["regla"]))
    return {"loads": loads, "hallazgos": hallazgos}


def main(argv=None) -> int:
    preparar_salida()
    parser = argparse.ArgumentParser(description="Valida la sintaxis de un script de carga de Qlik")
    parser.add_argument("archivos", nargs="+", help="Archivos .qvs")
    args = parser.parse_args(argv)
    salida = 0
    for ruta in args.archivos:
        try:
            texto = Path(ruta).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as error:
            print(f"No pude leer {ruta} como UTF-8 ({type(error).__name__}).", file=sys.stderr)
            salida = 2
            continue
        r = validar(texto)
        for h in r["hallazgos"]:
            print(f"{ruta}:{h['linea']} {h['regla']}: {h['mensaje']}")
        print(f"{ruta}: {r['loads']} LOAD revisado(s), {len(r['hallazgos'])} hallazgo(s)")
        if r["hallazgos"] and salida == 0:
            salida = 1
    return salida


if __name__ == "__main__":
    sys.exit(main())
