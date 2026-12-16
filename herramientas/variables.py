"""Definición de las variables tomada del texto del script, nunca del valor que dejó la recarga.

En Qlik Sense `qDefinition`, y en QlikView `<RawValue>`, de una variable creada con `LET` guardan
el resultado de la última recarga, que puede ser un valor de negocio (`Peek(...)`, una fecha, un
total). Aquí ese valor se descarta: la definición sale de la última asignación del script y, si el
script no la trae a la vista, la variable queda sin dato. Ante la duda se falla cerrado: un error
al leer el script solo puede perder una definición, nunca conservar un valor. Sin I/O: solo
transforma lo que recibe.
"""
import re

from herramientas.sintaxis import quitar_comentarios

ORIGENES_DEFINICION = ("script-let", "script-set", "interfaz", "sin dato")

# LET o SET como palabra entera en cualquier posición (así entran WHEN, UNLESS, CASE y cualquier
# prefijo), seguida de un nombre y `=`. El nombre es un `[...]` o una palabra que puede llevar
# `$(...)` con espacios y paréntesis balanceados (`v$(i + 1)`).
_NOMBRE = r"(?:\$\((?:[^()\n]|\([^()\n]*\))*\)|\$(?!\()|[^\s=;\[\]()$])+"
_ASIGNACION = re.compile(
    r"\b(LET|SET)[ \t\n]+(\[[^\]\n]*\]|" + _NOMBRE + r")[ \t\n]*=", re.IGNORECASE)
_INCLUDE = re.compile(r"\$\((?:Must_)?Include\s*=", re.IGNORECASE)
_ASIGNACION_DINAMICA = re.compile(r"\b(?:LET|SET)\s+[^=;\n]*\$\(", re.IGNORECASE)
_COMILLAS = {"'": "'", '"': '"'}


def _texto(script):
    return quitar_comentarios((script or "").replace("\r\n", "\n").replace("\r", "\n"))


def _fin_definicion(texto, i):
    """Posición del primer `;` desde `i` que no esté entre comillas, corchetes ni paréntesis;
    el largo del texto si no hay ninguno. Las comillas cierran en el salto de línea, igual que en
    `quitar_comentarios`, para que una comilla suelta no se trague las sentencias siguientes."""
    cierre, profundidad = None, 0
    for j in range(i, len(texto)):
        c = texto[j]
        if cierre:
            if c == cierre or (c == "\n" and cierre in _COMILLAS):
                cierre = None
        elif c in _COMILLAS:
            cierre = _COMILLAS[c]
        elif c == "[":
            cierre = "]"
        elif c == "(":
            profundidad += 1
        elif c == ")":
            profundidad = max(profundidad - 1, 0)
        elif c == ";" and profundidad == 0:
            return j
    return len(texto)


def asignaciones(script: str) -> dict[str, list[dict]]:
    """Asignaciones `LET`/`SET` del script, por nombre en minúsculas y sin corchetes.

    Cada valor es la lista, en orden de aparición, de {"tipo", "nombre", "definicion"}. Lo que
    está comentado no cuenta. La definición va sin espacios en los extremos y con LF.

    `LET` y `SET` se reconocen como palabra entera en cualquier posición. Eso deja entrar falsos
    positivos (el `SET campo = 1` de un `UPDATE` de SQL), que se aceptan: solo pueden poner texto
    del script donde había un valor, nunca al revés."""
    texto = _texto(script)
    salida: dict[str, list[dict]] = {}
    m = _ASIGNACION.search(texto)
    while m:
        nombre = m.group(2)
        if nombre.startswith("["):
            nombre = nombre[1:-1]
        fin = _fin_definicion(texto, m.end())
        salida.setdefault(nombre.lower(), []).append(
            {"tipo": m.group(1).upper(), "nombre": nombre,
             "definicion": texto[m.end():fin].strip()})
        # La búsqueda sigue después de la definición: un LET dentro de ella no es otra sentencia.
        m = _ASIGNACION.search(texto, fin + 1)
    return salida


def _mencionada(nombre, texto):
    """True si el nombre aparece en el script como palabra entera o como `[nombre]`, sin
    distinguir mayúsculas."""
    if not nombre:
        return False
    escapado = re.escape(nombre)
    patron = r"(?<!\w)" + escapado + r"(?!\w)|\[" + escapado + r"\]"
    return re.search(patron, texto, re.IGNORECASE) is not None


def definir_variables(variables: list[dict], script: str, plataforma: str) -> tuple[list[dict], dict]:
    """Copia de `variables` con `qDefinition` tomada del script, `origen_definicion` y
    `n_asignaciones`, más el resumen {script, interfaz, sin_dato, asignaciones_multiples}.

    Reglas, en orden:
    1. Con asignación `LET`/`SET` en el script: la última (`script-let` o `script-set`).
    2. Sense: sin `qIsScriptCreated` es `interfaz` y conserva su definición; con él, `sin dato`.
    3. QlikView falla cerrado: es `sin dato` si el script trae `$(Include=` o `$(Must_Include=`,
       si asigna algún nombre armado con `$(...)` (`LET v$(i) = ...`), o si nombra a la variable
       como palabra entera o entre corchetes (la de un `FOR` o `FOR EACH`, o una asignación que
       este lector no reconoce). Solo si no pasa nada de eso es `interfaz`.

    Una `sin dato` queda con `qDefinition` en None. No modifica la lista ni los diccionarios que
    recibe."""
    por_nombre = asignaciones(script)
    qlikview = plataforma == "qlikview"
    texto = _texto(script)
    fuera_del_texto = bool(_INCLUDE.search(texto) or _ASIGNACION_DINAMICA.search(texto))
    salida = []
    resumen = {"script": 0, "interfaz": 0, "sin_dato": 0, "asignaciones_multiples": 0}
    for v in variables or []:
        nombre = v.get("qName", v.get("nombre")) or ""
        # Sin distinguir mayúsculas: un cruce de más toma la definición del script, nunca un valor.
        lista = por_nombre.get(nombre.lower(), [])
        nueva = dict(v)
        if lista:
            ultima = lista[-1]
            origen = "script-let" if ultima["tipo"] == "LET" else "script-set"
            nueva["qDefinition"] = ultima["definicion"]
        else:
            if qlikview:
                cerrado = fuera_del_texto or _mencionada(nombre, texto)
            else:
                cerrado = bool(v.get("qIsScriptCreated"))
            origen = "sin dato" if cerrado else "interfaz"
            nueva["qDefinition"] = None if cerrado else v.get("qDefinition")
        nueva["origen_definicion"] = origen
        nueva["n_asignaciones"] = len(lista)
        clave = "script" if lista else ("interfaz" if origen == "interfaz" else "sin_dato")
        resumen[clave] += 1
        if len(lista) > 1:
            resumen["asignaciones_multiples"] += 1
        salida.append(nueva)
    return salida, resumen


def describir_variables(inv) -> str:
    """Una línea con las variables por origen de su definición, para la consola del extractor.
    Solo conteos: nunca nombres ni definiciones."""
    cuenta = {o: 0 for o in ORIGENES_DEFINICION}
    for v in inv.get("variables") or []:
        if v.get("origen_definicion") in cuenta:
            cuenta[v["origen_definicion"]] += 1
    multiples = ((inv.get("cobertura") or {}).get("variables") or {}).get("asignaciones_multiples", 0)
    return ("Variables: " + ", ".join(f"{cuenta[o]} {o}" for o in ORIGENES_DEFINICION)
            + f"; {multiples} con más de una asignación en el script.")
