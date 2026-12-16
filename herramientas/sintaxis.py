"""Sintaxis del script de carga de Qlik: limpieza de comentarios."""

import re

_CIERRE = {"'": "'", '"': '"', "[": "]"}
_REM = re.compile(r"REM(?=\s)", re.IGNORECASE)


_CIERRA_CONTROL = re.compile(
    r"(?:\bEND\s+(?:IF|SUB)|\b(?:THEN|ELSE|DO|LOOP|NEXT|ENDIF|ENDSUB))$", re.IGNORECASE
)
_ENCABEZADO_CONTROL = re.compile(
    r"^\s*(?:IF|ELSEIF|ELSE|END|FOR|NEXT|DO|LOOP|SUB|SWITCH|CASE|DEFAULT|EXIT)\b",
    re.IGNORECASE,
)


def _inicio_de_sentencia(salida):
    """True si lo emitido termina en `;`, en el inicio, o en una sentencia de control.

    Una sentencia de control (FOR, DO, SUB, CASE...) o una etiqueta (`Tabla:`) termina
    al fin de la línea; si no, una palabra suelta (`Rem as X`) es un campo.
    """
    previo = "".join(salida[-600:])
    corte = previo.rstrip()
    if not corte or corte[-1] == ";":
        return True
    if "\n" not in previo[len(corte):]:
        return bool(_CIERRA_CONTROL.search(corte))
    ultima = corte.rsplit("\n", 1)[-1]
    if ultima.rstrip().endswith(","):
        return False
    return bool(_ENCABEZADO_CONTROL.match(ultima)) or ultima.rstrip().endswith(":")


def quitar_comentarios(texto: str) -> str:
    """Saca `// ...`, `/* ... */` y `REM ...;`, conservando los saltos de línea.

    Un `//` precedido de `:` (una URL) o dentro de `'...'`, `"..."` o `[...]`
    no abre comentario. Las comillas y los corchetes no cruzan una línea.
    """
    salida = []
    i, n = 0, len(texto)
    cierre = None
    while i < n:
        c = texto[i]
        if cierre:
            salida.append(c)
            if c == cierre or c == "\n":
                cierre = None
            i += 1
            continue
        if c in _CIERRE:
            cierre = _CIERRE[c]
            salida.append(c)
            i += 1
        elif texto.startswith("//", i) and not (i > 0 and texto[i - 1] == ":"):
            while i < n and texto[i] != "\n":
                i += 1
        elif texto.startswith("/*", i):
            fin = texto.find("*/", i + 2)
            fin = n if fin == -1 else fin + 2
            salida.append("\n" * texto.count("\n", i, fin))
            i = fin
        elif _REM.match(texto, i) and _inicio_de_sentencia(salida):
            fin = texto.find(";", i)
            fin = n if fin == -1 else fin + 1
            salida.append("\n" * texto.count("\n", i, fin))
            i = fin
        else:
            salida.append(c)
            i += 1
    return "".join(salida)
