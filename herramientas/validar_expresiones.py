"""Valida expresiones de front de Qlik: las de una propuesta o las de una extracción.

Uso: python -m herramientas.validar_expresiones <propuesta.md | extraccion.json> [--modelo modelos/<slug>]

De una `propuesta.md` revisa los bloques ```qlik de `## Cambios de front`; de un `extraccion.json`,
las expresiones de objetos, medidas maestras y variables. Con `--modelo` busca además campos que no
existen y salta lo que la app publicada ya traía. No evalúa nada en Qlik: que salga limpio no prueba
que la cifra esté bien. Nunca imprime una expresión, solo dónde está. Sale con 0 si no encuentra
nada, 1 si encuentra algo y 2 si no pudo leer un archivo.
"""
import argparse
import json
import re
import sys
from pathlib import Path

from herramientas.consola import preparar_salida
from herramientas.cruzar_campos import _nombres_conocidos, _titulo, _variable
from herramientas.esquema import EsquemaDesconocido, exigir_version
from herramientas.sintaxis import quitar_comentarios

_I = re.IGNORECASE

_AGREGACION = frozenset("""sum count avg min max only concat mode median stdev sterr skew kurtosis
fractile fractileexc correl firstsortedvalue minstring maxstring nullcount missingcount numericcount
textcount maxn""".split())
# No agregan filas, pero también aceptan TOTAL.
_ACEPTA_TOTAL = _AGREGACION | frozenset("""rank hrank above below before after top bottom first last
rowno columnno noofrows noofcolumns""".split())
_NO_EXISTE = {"roundup": "Ceil", "rounddown": "Floor"}
_PALABRAS = frozenset("""and or not xor like div mod bitand bitor bitxor bitnot precedes follows
distinct nodistinct total numeric text frequency load_order ascending descending reverse""".split())
_PALABRAS_SQL = frozenset("is null between case when then else end".split())
_SQL = [
    (re.compile(r"\bIS\s+(?:NOT\s+)?NULL\b", _I), "IS NULL no existe en Qlik: usa IsNull(campo)."),
    (re.compile(r"\bBETWEEN\b", _I), "BETWEEN no existe en Qlik: usa campo >= a and campo <= b."),
    (re.compile(r"\bCASE\s+(?:\S+\s+)?WHEN\b", _I), "CASE WHEN no existe en Qlik: usa If(), Pick() o Match()."),
]

_DIN = "\0"   # marca lo que ocupaba un $(...): su contenido no se conoce sin evaluarlo
_TOKEN = re.compile(r"""(?P<lit>'(?:[^']|'')*')|(?P<dobles>"[^"]*")|(?P<corchetes>\[[^\[\]]*\])
|(?P<numero>\d[\w.]*)|(?P<nombre>(?:[^\W\d]|[%@#$\0])[\w.%@#$\0]*)|(?P<blanco>\s+)|(?P<signo>.)""",
                    re.VERBOSE | re.DOTALL)
_PARAMETROS = re.compile(r"\s*[^\s()=]+\s*\((.*)\)\s*", re.DOTALL)
_VARIABLE = re.compile(r"\s*([^\W\d][\w.]*)\s*(?:\(.*)?$", re.DOTALL)
_LLAMA_AGREGACION = re.compile(r"\b(?:" + "|".join(sorted(_AGREGACION)) + r")\s*\(", _I)
_CIERRA = {")": "(", "}": "{"}


def _separar_expansiones(texto):
    """Devuelve el texto con cada `$(...)` tapado, del mismo largo, y la lista (posición, interior)."""
    salida, dentro, i, n = [], [], 0, len(texto)
    while i < n:
        if not texto.startswith("$(", i):
            salida.append(texto[i])
            i += 1
            continue
        inicio, prof, i = i, 1, i + 2
        while i < n and prof:
            prof += (texto[i] == "(") - (texto[i] == ")")
            i += 1
        dentro.append((inicio + 2, texto[inicio + 2:i - 1 if not prof else i]))
        salida.append(re.sub(r"[^\n]", _DIN, texto[inicio:i]))
    return "".join(salida), dentro


def _coma_en_set(parametros):
    prof = 0
    for m in _TOKEN.finditer(parametros):
        prof += (m[0] == "{") - (m[0] == "}")
        if m[0] == "," and prof > 0:
            return True
    return False


def _es_dimension(argumento):
    """Un campo, un campo con su orden `(Campo, (NUMERIC, ASCENDING))` o algo con `$(...)`."""
    return not argumento or _DIN in argumento or argumento in (["campo"], ["grupo"])


class _Lector:
    """Recorre una expresión con una pila de paréntesis, llaves y listas `<...>`."""

    def __init__(self, texto, conocidos):
        self.texto, self.conocidos = texto, conocidos
        self.pila, self.hallazgos, self.rotos = [], [], []
        self.limpio = []
        self.previo = ""
        self.sin_cierre = None

    def anotar(self, pos, regla, mensaje):
        self.hallazgos.append((pos, regla, mensaje))

    def tope(self):
        return self.pila[-1]["tipo"] if self.pila else ""

    def abrir(self, tipo, pos, funcion=""):
        self.pila.append({"tipo": tipo, "pos": pos, "funcion": funcion, "total": False, "args": [[]]})

    def argumento(self, que):
        if self.pila:
            self.pila[-1]["args"][-1].append(que)

    def cerrar(self, tipo, pos):
        if not any(m["tipo"][0] == tipo for m in self.pila):
            self.rotos.append(pos)
            return
        while self.pila[-1]["tipo"][0] != tipo:
            self.rotos.append(self.pila.pop()["pos"])
        marco = self.pila.pop()
        funcion = marco["funcion"]
        if funcion in _AGREGACION and not marco["total"]:
            for externo in reversed(self.pila):
                if externo["funcion"] == "aggr":
                    break
                if externo["funcion"] in _AGREGACION:
                    self.anotar(marco["pos"], "agregacion-anidada",
                                "una agregación dentro de otra solo vale con Aggr() o con TOTAL en la interna.")
                    break
        if funcion == "aggr" and not all(_es_dimension(a) for a in marco["args"][1:]):
            self.anotar(marco["pos"], "aggr-dimension",
                        "cada dimensión de Aggr() tiene que ser un campo, no una expresión.")
        if tipo == "(":
            self.argumento("funcion" if funcion else "grupo")

    def campo(self, nombre, pos):
        if self.conocidos is None or _DIN in nombre or not nombre.strip() or nombre.startswith("$"):
            return
        if nombre not in self.conocidos and nombre.strip("[]") not in self.conocidos:
            self.anotar(pos, "campo-inexistente",
                        f"[{nombre}] no es un campo, una variable ni una medida del modelo "
                        "(se distinguen mayúsculas).")

    def nombre(self, texto, pos, siguiente):
        minus, tope = texto.lower(), self.tope()
        if siguiente == "(":
            return   # la función se anota al abrir su paréntesis
        if minus == "total" and siguiente not in ("", ")", ",", "+", "-", "*", "/", "&", "="):
            marco = next((m for m in reversed(self.pila) if m["tipo"] == "("), None)
            if marco and marco["funcion"] in _ACEPTA_TOTAL:
                marco["total"] = True
            else:
                self.anotar(pos, "total-fuera", "TOTAL va dentro de una función de agregación.")
            return
        if tope == "{":
            return   # identificador del conjunto: $, 1, un marcador o un estado alterno
        if tope == "<" and self.previo not in ("<", ","):
            return
        if minus in _PALABRAS:
            return
        self.argumento(_DIN if _DIN in texto else "campo")
        self.campo(texto, pos)

    def signo(self, c, pos):
        tope = self.tope()
        if c == "(":
            m = re.search(r"([^\W\d][\w.]*)\s*$", self.texto[:pos])
            funcion = m[1].lower() if m and m[1].lower() not in _PALABRAS else ""
            inicio = m.start(1) if funcion else pos
            if funcion in _NO_EXISTE:
                self.anotar(inicio, "funcion-inexistente",
                            f"{m[1]}() no existe en Qlik: usa {_NO_EXISTE[funcion]}().")
            self.abrir("(", inicio, funcion)
        elif c == "{":
            self.abrir("{valores" if tope == "<" else "{", pos)
        elif c == "<" and tope == "{":
            self.abrir("<", pos)
        elif c == "<" and self.previo.lower() == "total":
            self.abrir("<total", pos)
        elif c == ">" and tope.startswith("<"):
            self.pila.pop()
        elif c in _CIERRA:
            self.cerrar(_CIERRA[c], pos)
        elif c == "," and self.pila:
            self.pila[-1]["args"].append([])
        elif c != "=" or self.pila:
            self.argumento("signo")

    def leer(self):
        for m in _TOKEN.finditer(self.texto):
            clase, valor, pos = m.lastgroup, m[0], m.start()
            tapar = clase in ("lit", "dobles", "corchetes")
            self.limpio.append(re.sub(r"[^\n]", " ", valor) if tapar else valor)
            if clase == "blanco":
                continue
            if self.tope() == "{valores" and valor not in "{}":
                continue
            if clase in ("corchetes", "dobles"):
                self.argumento(_DIN if _DIN in valor else "campo")
                if self.tope() != "<" or self.previo in ("<", ","):
                    self.campo(valor[1:-1], pos)
            elif clase == "nombre":
                resto = self.texto[m.end():].lstrip()
                self.nombre(valor, pos, resto[:1])
            elif clase == "signo":
                if valor in "'\"[":
                    self.sin_cierre = pos
                    break
                self.signo(valor, pos)
            else:
                self.argumento("valor")
            self.previo = valor
        self.rotos += [m["pos"] for m in self.pila]
        return "".join(self.limpio)


def _analizar(texto, conocidos):
    """Hallazgos como (posición, regla, mensaje) sobre un texto ya sin comentarios."""
    tapado, expansiones = _separar_expansiones(texto)
    lector = _Lector(tapado, conocidos)
    limpio = lector.leer()
    hallazgos = lector.hallazgos
    if lector.sin_cierre is not None:
        hallazgos.append((lector.sin_cierre, "comillas", "comilla o corchete abierto sin su cierre."))
    elif lector.rotos:
        hallazgos.append((min(lector.rotos), "parentesis", "paréntesis, llave o lista sin su par."))
    sql = [(m.start(), "sql", mensaje) for patron, mensaje in _SQL for m in patron.finditer(limpio)]
    if sql:
        hallazgos = [h for h in hallazgos if h[1] != "campo-inexistente"
                     or re.match(r"\w+", texto[h[0]:] or " ") is None
                     or re.match(r"\w+", texto[h[0]:])[0].lower() not in _PALABRAS_SQL]
    hallazgos = hallazgos + sql
    for inicio, interior in expansiones:
        if interior.lstrip().startswith("="):
            hallazgos += [(inicio + p, r, m) for p, r, m in _analizar(interior, conocidos)]
            continue
        variable = _VARIABLE.match(interior)
        if conocidos is not None and variable and variable[1] not in conocidos:
            hallazgos.append((inicio, "variable-inexistente",
                              f"$({variable[1]}) no es una variable del modelo (se distinguen mayúsculas)."))
        parametros = _PARAMETROS.fullmatch(interior)
        if parametros and _coma_en_set(parametros[1]):
            hallazgos.append((inicio, "coma-en-parametro",
                              "la coma separa parámetros: un set analysis con comas llega cortado a la variable."))
    return hallazgos


def revisar(texto: str, conocidos=None) -> list[dict]:
    """Hallazgos de una expresión: `linea` (dentro de ella), `regla` y `mensaje`.

    Sin `conocidos` (los nombres de campos, variables y medidas) no busca campos inexistentes.
    """
    texto = quitar_comentarios(texto.replace("\r\n", "\n").replace("\r", "\n"))
    return [{"linea": texto.count("\n", 0, pos) + 1, "regla": regla, "mensaje": mensaje}
            for pos, regla, mensaje in sorted(_analizar(texto, conocidos))]


def _textos(valor):
    """Las expresiones de las propiedades de un objeto de Sense.

    Un título solo es expresión si empieza con `=`; una dimensión escrita como nombre pelado y los
    parámetros sueltos (`qv`: `10`, `Otros`) no se revisan.
    """
    if isinstance(valor, list):
        for v in valor:
            yield from _textos(v)
    if not isinstance(valor, dict):
        return
    for clave, v in valor.items():
        if clave == "qFieldDefs" and isinstance(v, list):
            yield from (t for t in v if isinstance(t, str) and t.lstrip().startswith("="))
        elif not isinstance(v, str):
            yield from _textos(v)
        elif not v.strip():
            continue
        elif clave in ("qDef", "qExpr", "qExpression", "colorExpression", "qCond"):
            yield v
        elif clave == "qLabelExpression" and v.lstrip().startswith("="):
            yield v
        elif clave == "qv" and (v.lstrip().startswith("=") or "(" in v):
            yield v


def _etiquetas(objeto):
    """Nombres de las medidas del propio objeto: sus otras expresiones pueden usarlos."""
    cubo = (objeto.get("propiedades") or {}).get("qHyperCubeDef") or {}
    etiquetas = ((m.get("qDef") or {}).get("qLabel") for m in cubo.get("qMeasures") or [])
    return {e for e in etiquetas if isinstance(e, str) and e}


def _expresiones(inv):
    """Pares (dónde, texto) de lo que Qlik evalúa como expresión."""
    salida = []
    for o in inv.get("objetos") or []:
        props = o.get("propiedades") or {}
        titulo = _titulo(o) if o.get("tipo") == "measure" else None
        donde = f"medida {titulo}" if titulo else f"objeto {o.get('id')}"
        if inv.get("plataforma") == "qlikview":
            textos = [e.get("definicion") for e in props.get("expresiones") or []]
        else:
            textos = _textos(props)
        salida += [(donde, t) for t in textos if isinstance(t, str) and t.strip()]
    for v in inv.get("variables") or []:
        nombre, definicion = _variable(v)
        if isinstance(definicion, str) and _LLAMA_AGREGACION.search(definicion):
            salida.append((f"variable {nombre}", definicion))
    return salida


def _conocidos(inv):
    """Nombres que una expresión puede usar, o None si la extracción no trae los campos."""
    tablas = ((inv or {}).get("modelo_datos") or {}).get("tablas") or []
    if not tablas or any(t.get("campos") is None for t in tablas):
        return None
    return _nombres_conocidos(inv, [c for t in tablas for c in t["campos"]])


def _plano(texto):
    return re.sub(r"\s+", "", texto)


def revisar_extraccion(inv: dict, base: dict | None = None) -> dict:
    """Revisa una extracción completa, o solo lo que no estaba en `base`."""
    conocidos = _conocidos(inv)
    antes = {_plano(t) for _, t in _expresiones(base)} if base else set()
    etiquetas = {f"objeto {o.get('id')}": _etiquetas(o) for o in inv.get("objetos") or []}
    revisadas = ya_estaban = 0
    hallazgos = []
    for donde, texto in dict.fromkeys(_expresiones(inv)):
        if _plano(texto) in antes:
            ya_estaban += 1
            continue
        revisadas += 1
        propios = None if conocidos is None else conocidos | etiquetas.get(donde, set())
        hallazgos += [{"donde": donde, **h} for h in revisar(texto, propios)]
    return {"revisadas": revisadas, "ya_estaban": ya_estaban, "hallazgos": hallazgos,
            "fragmentos": [], "mira_campos": conocidos is not None}


_SECCION = re.compile(r"^## Cambios de front[ \t]*\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
_BLOQUE = re.compile(r"^[ \t]*```qlik[ \t]*\n(.*?)^[ \t]*```", re.MULTILINE | re.DOTALL | _I)
_NUEVA = re.compile(r"\b(?:variable|medida maestra|dimensión maestra) nueva:[ \t]*`([^`\n]+)`", _I)


def _nombres_del_bloque(bloque):
    texto = quitar_comentarios(bloque)
    return {m[0].strip('[]"') for m in _TOKEN.finditer(texto)
            if m.lastgroup in ("nombre", "corchetes", "dobles")}


def revisar_propuesta(texto: str, base: dict | None = None, bloque: str = "") -> dict:
    """Revisa los bloques ```qlik de `## Cambios de front`.

    Acepta los campos de `base`, los nombres que aparecen en `bloque` y los declarados con
    `Variable nueva:`. Un texto que ya está en `base` es el de antes, y se salta. Uno con
    paréntesis o comillas sin par se informa como fragmento: puede ser un trozo que se reemplaza.
    """
    texto = texto.replace("\r\n", "\n")
    conocidos = _conocidos(base)
    if conocidos is not None:
        conocidos = conocidos | _nombres_del_bloque(bloque) | set(_NUEVA.findall(texto))
    antes = [_plano(t) for _, t in _expresiones(base)] if base else []
    r = {"revisadas": 0, "ya_estaban": 0, "hallazgos": [], "fragmentos": [],
         "mira_campos": conocidos is not None}
    seccion = _SECCION.search(texto)
    for m in _BLOQUE.finditer(texto, *seccion.span(1)) if seccion else ():
        if not m[1].strip():
            continue
        if any(_plano(m[1]) in t for t in antes):
            r["ya_estaban"] += 1
            continue
        r["revisadas"] += 1
        inicio = texto.count("\n", 0, m.start(1))
        for h in revisar(m[1], conocidos):
            if h["regla"] in ("parentesis", "comillas"):
                r["fragmentos"].append(inicio + 1)
            else:
                r["hallazgos"].append({"donde": "propuesta", **h, "linea": inicio + h["linea"]})
    return r


def _leer_extraccion(ruta: Path) -> dict:
    inv = json.loads(ruta.read_text(encoding="utf-8"))
    if "version_esquema" in inv:
        exigir_version(inv)
    return inv


def _informar(ruta, r):
    for h in r["hallazgos"]:
        if h["donde"] == "propuesta":
            print(f"{ruta}:{h['linea']} {h['regla']}: {h['mensaje']}")
        else:
            print(f"{ruta}: {h['donde']}, línea {h['linea']} de la expresión, {h['regla']}: {h['mensaje']}")
    for linea in r["fragmentos"]:
        print(f"{ruta}:{linea} aviso: paréntesis o comilla sin par. Si es una expresión completa, está mal; "
              "si es un fragmento, revísala entera después de recargar.")
    if not r["mira_campos"]:
        print(f"{ruta}: no se buscaron campos inexistentes, falta un modelo con sus campos.")
    print(f"{ruta}: {r['revisadas']} expresión(es) revisada(s), {len(r['hallazgos'])} hallazgo(s), "
          f"{r['ya_estaban']} ya estaban en la app")


def main(argv=None) -> int:
    preparar_salida()
    parser = argparse.ArgumentParser(description="Valida expresiones de front de Qlik")
    parser.add_argument("archivo", type=Path, help="propuesta.md o extraccion.json")
    parser.add_argument("--modelo", type=Path, help="Carpeta del modelo publicado, con extraccion.json")
    args = parser.parse_args(argv)
    ruta = args.archivo
    try:
        if args.modelo:
            ruta = args.modelo / "extraccion.json"
        base = _leer_extraccion(ruta) if args.modelo else None
        ruta = args.archivo
        if ruta.suffix.lower() == ".json":
            r = revisar_extraccion(_leer_extraccion(ruta), base)
        else:
            texto = ruta.read_text(encoding="utf-8-sig")
            vecino = ruta.with_name("bloque.qvs")
            bloque = vecino.read_text(encoding="utf-8-sig") if vecino.exists() else ""
            r = revisar_propuesta(texto, base, bloque)
    except EsquemaDesconocido as error:
        print(str(error), file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"No pude leer {ruta} ({type(error).__name__}).", file=sys.stderr)
        return 2
    _informar(args.archivo, r)
    return 1 if r["hallazgos"] else 0


if __name__ == "__main__":
    sys.exit(main())
