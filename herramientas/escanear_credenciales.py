"""Escáner de credenciales y de listas de identificadores.

Es el núcleo de seguridad del kit: el hook de pre-commit, la acción de GitHub
y el extractor lo usan. Nunca guarda ni imprime el valor de un secreto.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass

from herramientas.consola import preparar_salida

MARCA = "[REDACTADO]"
_NO_REDACTADO = r"(?!\[REDACTADO\])"
# Valor de la sintaxis QlikView (clave, "is", valor): una sola palabra, sin coma.
_VALOR_IS = r"[^;\s\]\)'\",]+"
# Valor tras "=" o ":": entre comillas, entre llaves, o sin envolver.
# Las comillas y las llaves son un solo token, así que no se corta en , ni ;.
_VALOR = (
    # entre comillas: el cuerpo llega hasta la MISMA comilla de cierre
    r"(?:(?P<q>['\"])" + _NO_REDACTADO + r"(?:(?!(?P=q)).)+(?P=q)"
    # comilla sin cierre en la línea: se redacta el resto del valor
    r"|(?P<u>['\"])" + _NO_REDACTADO + r"[^;\s\]\)]+"
    # entre llaves, con o sin cierre
    r"|\{" + _NO_REDACTADO + r"(?:[^}]+\}|[^\s;]+)"
    # sin envolver
    r"|" + _NO_REDACTADO + r"[^;\s\]\)'\"{]+)"
)
# Separador: "=" (con o sin comillas de la clave) o ":" solo si la clave va entre comillas (JSON).
_SEP = r"(?:\s*=\s*|['\"]\s*[=:]\s*)"


def _con_valor(nombre: str) -> "re.Pattern[str]":
    return re.compile(r"(?i)(" + nombre + _SEP + r")" + _VALOR)


# Tokens en cadenas de conexión (spec §9). Se redacta el valor y se conserva el prefijo.
# Todos son lineales: ninguna repetición anidada, y el esquema va en un grupo atómico para
# que no se devuelva y termine tomado como valor.
_ESQUEMA = r"(?:Bearer|Basic|Digest|Negotiate|NTLM|Token)\s+"
_CARACTER_TOKEN = r"A-Za-z0-9\-._~+/"
# Encabezado de autorización: con dos puntos o con igual, la forma JSON con la clave entre
# comillas, y la del conector REST (HTTPHEADER, clave y valor entre comillas, separados por
# un espacio). El valor pide 8 caracteres o más, para no tomar una palabra de un texto.
_AUTORIZACION = re.compile(
    r"(?i)(\bAuthorization(?:\s*[:=]\s*['\"]?|['\"]\s*[:=]?\s*['\"])"
    r"(?!(?:" + _ESQUEMA + r")?\[REDACTADO\])(?>(?:" + _ESQUEMA + r")?))"
    r"[^\s'\";,)]{8,}")
# Con el esquema delante, el valor se marca desde 1 carácter.
_AUTORIZACION_ESQUEMA = re.compile(
    r"(?i)(\bAuthorization(?:\s*[:=]\s*['\"]?|['\"]\s*[:=]?\s*['\"])"
    r"(?:" + _ESQUEMA + r"))(?!\[REDACTADO\])[^\s'\";,)]+")
# Bearer suelto: un token68 con al menos un dígito (desde 1 carácter), así
# "Bearer de la tarjeta" no cuenta.
_BEARER = re.compile(
    r"(?i)(\bBearer\s+)" + _NO_REDACTADO
    + r"(?=[A-Za-z\-._~+/]*\d)[" + _CARACTER_TOKEN + r"]+=*")
# Parámetro de una query o de una cadena de conexión, tras ?, & o ;, con "=".
_PARAMETRO_TOKEN = re.compile(
    r"(?i)([?&;]\s*(?:api_?key|access_token|refresh_token|client_secret|token)\s*=\s*)"
    + _NO_REDACTADO + r"[^&;\s'\"#)\]]+")
# Consulta del conector REST: la palabra QUERY, la clave y valor entre comillas.
_QUERY_REST = re.compile(
    r'(?i)(\bQUERY\s+"(?:api_?key|apikey|access_token|refresh_token|token|client_secret|secret)"\s+")'
    + _NO_REDACTADO + r'[^"]+(?=")')
_URL = re.compile(r"(?<!\w)(\w{1,20}://[^/\s:@]{1,100}:)" + _NO_REDACTADO + r"[^@\s/]{1,200}@")

# Cada patrón captura el prefijo en el grupo 1. Authorization va antes que Bearer: el primero
# conserva el esquema y deja "Bearer [REDACTADO]", que el segundo ya no toca.
_PATRONES = [
    re.compile(r"(?i)(XPassword\s+is\s+)" + _NO_REDACTADO + _VALOR_IS),
    re.compile(r"(?i)(XUserId\s+is\s+)" + _NO_REDACTADO + _VALOR_IS),
    _con_valor(r"x?password"),
    _con_valor(r"pwd"),
    _con_valor(r"user\s*id"),
    _con_valor(r"\buid"),
    _AUTORIZACION_ESQUEMA,
    _AUTORIZACION,
    _BEARER,
    _PARAMETRO_TOKEN,
    _QUERY_REST,
    _URL,
]

_TOKEN_ID = re.compile(r"\b\d{6,}\b")
_MIN_IDS = 5


@dataclass(frozen=True)
class Hallazgo:
    """En un JSON escaneado por hojas, `linea` es 0 y `camino` dice dónde está la hoja."""
    ruta: str
    linea: int
    regla: str
    camino: str = ""

    def ubicacion(self) -> str:
        return f"{self.ruta}:{self.camino}" if self.camino else f"{self.ruta}:{self.linea}"


# Claves de un JSON cuyo valor string es una contraseña aunque el texto del valor no lo diga.
CLAVES_SECRETAS = frozenset({"password", "pwd", "passwd", "xpassword"})


def _segmento(clave) -> str:
    """El texto de una clave en una ruta; si parece una credencial, no se escribe."""
    return "{clave}" if isinstance(clave, str) and _texto_con_credencial(clave) else str(clave)


def _ruta_hijo(ruta, clave):
    return f"{ruta}.{_segmento(clave)}" if ruta else _segmento(clave)


def _hijos(nodo, ruta):
    """Hijos directos de un dict o una lista, como (ruta, valor), en orden."""
    if isinstance(nodo, dict):
        return [(_ruta_hijo(ruta, clave), valor) for clave, valor in nodo.items()]
    if isinstance(nodo, list):
        return [(f"{ruta}[{i}]", valor) for i, valor in enumerate(nodo)]
    return []


def _hojas(nodo, ruta=""):
    """Recorre las hojas string: (ruta, texto). Pila explícita: un JSON muy anidado no revienta."""
    pila = [(ruta, nodo)]
    while pila:
        ruta_actual, actual = pila.pop()
        if isinstance(actual, str):
            yield ruta_actual, actual
        else:
            pila.extend(reversed(_hijos(actual, ruta_actual)))


def _es_escalar_con_valor(valor) -> bool:
    if isinstance(valor, bool):
        return False
    if isinstance(valor, str):
        return bool(valor) and valor != MARCA
    return isinstance(valor, (int, float))


def _claves_secretas(nodo, ruta=""):
    """Caminos de los escalares con valor (string sin redactar, int o float) que cuelgan,
    a cualquier profundidad, de una clave secreta."""
    pila = [(ruta, nodo, False)]
    while pila:
        ruta_actual, actual, bajo_secreta = pila.pop()
        if isinstance(actual, (dict, list)):
            hijos = []
            if isinstance(actual, dict):
                for clave, valor in actual.items():
                    secreta = bajo_secreta or (isinstance(clave, str) and clave.lower() in CLAVES_SECRETAS)
                    hijos.append((_ruta_hijo(ruta_actual, clave), valor, secreta))
            else:
                hijos = [(f"{ruta_actual}[{i}]", valor, bajo_secreta) for i, valor in enumerate(actual)]
            pila.extend(reversed(hijos))
        elif bajo_secreta and _es_escalar_con_valor(actual):
            yield ruta_actual


def _claves_con_credencial(nodo, ruta=""):
    """Rutas de los dicts que tienen una clave cuyo texto parece una credencial: `<ruta>{clave}`.
    No se escribe el texto de la clave, que es justo lo que se quiere proteger."""
    pila = [(ruta, nodo)]
    while pila:
        ruta_actual, actual = pila.pop()
        if isinstance(actual, dict):
            for clave in actual:
                if isinstance(clave, str) and _texto_con_credencial(clave):
                    yield f"{ruta_actual}{{clave}}"
        pila.extend(reversed(_hijos(actual, ruta_actual)))


def _texto_con_credencial(texto: str) -> bool:
    return any(p.search(linea) for linea in texto.splitlines() for p in _PATRONES)


def caminos_con_credencial(nodo) -> list[str]:
    """Caminos de un árbol JSON ya cargado donde queda algo que parece una credencial.

    Mira cada hoja string por separado, así una comilla escapada al serializar no cuenta,
    y cada clave secreta con valor. Nunca devuelve el valor.
    """
    caminos = [ruta for ruta, texto in _hojas(nodo) if _texto_con_credencial(texto)]
    caminos += [c for c in _claves_secretas(nodo) if c not in caminos]
    caminos += [c for c in _claves_con_credencial(nodo) if c not in caminos]
    return caminos


def _sin_duplicadas(pares):
    claves = [k for k, _ in pares]
    if len(set(claves)) != len(claves):
        raise ValueError("clave duplicada")
    return dict(pares)


def _cargar_json(texto: str):
    """El árbol del JSON, o None si no parsea o repite una clave (la primera quedaría oculta)."""
    try:
        return True, json.loads(texto, object_pairs_hook=_sin_duplicadas)
    except (ValueError, RecursionError):
        return False, None


def _reemplazo(m: "re.Match[str]") -> str:
    if m.re is _URL:
        return m.group(1) + MARCA + "@"
    if "q" in m.re.groupindex:
        if m.group("q"):
            return m.group(1) + m.group("q") + MARCA + m.group("q")
        if m.group("u"):
            return m.group(1) + m.group("u") + MARCA
        if m.group(0)[len(m.group(1)):].startswith("{"):
            return m.group(1) + "{" + MARCA + "}"
    return m.group(1) + MARCA


def redactar(texto: str) -> tuple[str, list[int]]:
    """Devuelve el texto redactado y las líneas (base 1) donde hubo redacción."""
    salida, lineas = [], []
    for n, linea in enumerate(texto.splitlines(keepends=True), start=1):
        total = 0
        for patron in _PATRONES:
            linea, k = patron.subn(_reemplazo, linea)
            total += k
        if total:
            lineas.append(n)
        salida.append(linea)
    return "".join(salida), lineas


_EXTRACCION_DE_CAMBIO = re.compile(r"(?:^|/)cambios/[^/]+/extraccion-[^/]+/")


def _es_cambios(ruta: str) -> bool:
    """Dónde corre la regla de listas: lo que se escribe a mano en un cambio. La extracción de
    la copia de trabajo (`cambios/NNN-*/extraccion-<lado>/`) trae el script tal cual, como
    `modelos/`, y sus listas (por ejemplo, los SKU de un Where) no son datos copiados."""
    r = ruta.replace("\\", "/")
    if not (r.startswith("cambios/") or "/cambios/" in r):
        return False
    return not _EXTRACCION_DE_CAMBIO.search(r)


# Marca visible para permitir una línea de código fuente que el escáner marca sin
# ser un secreto (por ejemplo, el nombre de un campo de formulario). Solo vale como
# comentario de Python al final de la línea, y solo para escanear: redactar la
# ignora, así que lo que viene de Qlik nunca puede saltarse la redacción. La CLI
# lista cada línea permitida, para que se vea en el pre-commit y en el CI.
MARCA_PERMITIR = "# escaner: permitir"


def _permitida(linea: str, ruta: str) -> bool:
    """La marca solo se honra en código fuente Python; en cualquier otra ruta se ignora."""
    if not ruta.replace("\\", "/").lower().endswith(".py"):
        return False
    return linea.rstrip().endswith(MARCA_PERMITIR)


def _escanear(texto: str, ruta: str) -> tuple[list[Hallazgo], list[int]]:
    """Hallazgos y líneas (base 1) que se saltaron por la marca.

    Un `.json` que parsea se escanea por hojas: al serializar, la comilla doble que rodea un
    valor ya redactado queda escapada con barra invertida, y el texto parecería una credencial.
    Si no parsea, se escanea por líneas como cualquier otro archivo.
    """
    hallazgos, permitidas = [], []
    parseado, arbol = (_cargar_json(texto) if ruta.lower().endswith(".json") else (False, None))
    if parseado:
        hallazgos = [Hallazgo(ruta, 0, "credencial", camino or "$")
                     for camino in caminos_con_credencial(arbol)]
    for n, linea in enumerate([] if parseado else texto.splitlines(), start=1):
        if any(p.search(linea) for p in _PATRONES):
            if _permitida(linea, ruta):
                permitidas.append(n)
            else:
                hallazgos.append(Hallazgo(ruta, n, "credencial"))
    if _es_cambios(ruta):
        vistos, primera = set(), None
        for n, linea in enumerate(texto.splitlines(), start=1):
            for t in _TOKEN_ID.findall(linea):
                if primera is None:
                    primera = n
                vistos.add(t)
        if len(vistos) >= _MIN_IDS:
            hallazgos.append(Hallazgo(ruta, primera, "lista-identificadores"))
    return hallazgos, permitidas


def escanear(texto: str, ruta: str) -> list[Hallazgo]:
    return _escanear(texto, ruta)[0]


def _casos():
    """Casos compartidos por --autotest y por los tests: (nombre, ok)."""
    cred = "p" + "wd=Zz9;"
    ids = "\n".join(str(4000000 + i) for i in range(5))
    qv = "CONNECT TO [x] (XUser" + "Id is abc, XPass" + "word is Ab12);"
    out_qv, lin_qv = redactar(qv)
    out_url, _ = redactar("lib://x https://u:cl" + "ave@host/a")
    out_com, lin_com = redactar("x\nCONNECT TO 'Provider=SQLOLEDB;Pass" + "word=Abc123;User " + "ID=u1';")
    sets = [
        ("SET vPass" + "word = 'Secreto';", "Secreto"),
        ("LET vP" + "wd = 'Secreto';", "Secreto"),
        ("Pass" + 'word="Secreto";User ' + "ID=x", "Secreto"),
        ('"pass' + 'word": "Secreto"', "Secreto"),
        ("Pass" + "word=Secre,to;", "to;"),
        ("P" + "wd={Secr;eto};", "eto"),
    ]
    casos = [
        ("credencial detecta", escanear(cred, "a.qvs") == [Hallazgo("a.qvs", 1, "credencial")]),
        ("credencial no marca redactado", escanear(redactar(cred)[0], "a.qvs") == []),
        ("XUserId y XPassword", "Ab12" not in out_qv and "abc" not in out_qv
         and out_qv.count(MARCA) == 2 and lin_qv == [1]),
        ("comillas simples", "Abc123" not in out_com and "u1" not in out_com
         and out_com.rstrip().endswith("';") and lin_com == [2]),
        ("url con usuario y clave", "clave" not in out_url),
        ("lista detecta en cambios", [h.regla for h in escanear(ids, "cambios/x/a.md")] == ["lista-identificadores"]),
        ("lista ignora fuera de cambios", escanear(ids, "modelos/a.md") == []),
        ("lista ignora cifras con separador", escanear("1.234.567 h, 973", "cambios/x/a.md") == []),
        ("lista acepta barra invertida", len(escanear(ids, "cambios" + chr(92) + "x" + chr(92) + "a.md")) == 1),
        ("lista ignora la extracción de trabajo", escanear(ids, "cambios/001-m-c/extraccion-trabajo/script.qvs") == []),
        ("lista ignora la extracción con barra invertida",
         escanear(ids, chr(92).join(("cambios", "001-m-c", "extraccion-trabajo", "script.qvs"))) == []),
        ("lista detecta un archivo suelto llamado extraccion", len(escanear(ids, "cambios/001-m-c/extraccion-notas.md")) == 1),
        ("credencial detecta en la extracción de trabajo",
         [h.regla for h in escanear(cred, "cambios/001-m-c/extraccion-trabajo/script.qvs")] == ["credencial"]),
        ("marca al final permite", _escanear(cred + "  " + MARCA_PERMITIR, "a.py") == ([], [1])),
        ("marca con espacios finales permite", escanear(cred + " " + MARCA_PERMITIR + "  ", "a.py") == []),
        ("marca al medio no permite", len(escanear(cred + " " + MARCA_PERMITIR + " x", "a.py")) == 1),
        ("marca no vale fuera de py", len(escanear(cred + " " + MARCA_PERMITIR, "modelos/x/script.qvs")) == 1),
        ("marca no vale en json", len(escanear(cred + " " + MARCA_PERMITIR, "extraccion.json")) == 1),
        ("marca vale en py con barra invertida", escanear(cred + " " + MARCA_PERMITIR, "herramientas" + chr(92) + "A.PY") == []),
        ("redactar ignora la marca",MARCA in redactar(cred + " " + MARCA_PERMITIR)[0]),
        ("json redactado con comilla escapada pasa",
         escanear(json.dumps({"s": "Pass" + 'word="' + MARCA + '"'}), "e.json") == []),
        ("json con credencial en una hoja falla con su camino",
         [h.ubicacion() for h in escanear(json.dumps({"s": ["ok", cred]}), "e.json")] == ["e.json:s[1]"]),
        ("json con clave secreta falla", len(escanear(json.dumps({"p" + "wd": "Zz9"}), "e.json")) == 1),
        ("json que no parsea se escanea por líneas",
         escanear('{"s": "' + cred, "e.json") == [Hallazgo("e.json", 1, "credencial")]),
    ]
    for texto, resto in sets:
        out, _ = redactar(texto)
        casos.append(("redacta: " + texto[:6], resto not in out and escanear(out, "a.qvs") == []
                      and len(escanear(texto, "a.qvs")) == 1))
    # Tokens: (nombre, texto, cómo debe quedar). Las claves van partidas para que este
    # archivo no se marque a sí mismo.
    tok = "Zz9aB3cD4eF5"
    tokens = [
        ("token Authorization con Bearer", "Authori" + "zation: Bea" + "rer " + tok,
         "Authori" + "zation: Bea" + "rer " + MARCA),
        ("token Bearer suelto", "h = 'Bea" + "rer " + tok + "';", "h = 'Bea" + "rer " + MARCA + "';"),
        ("token HTTPHEADER del conector REST",
         'HTTPHEADER "Authori' + 'zation" "Bas' + 'ic ' + tok + '=="',
         'HTTPHEADER "Authori' + 'zation" "Bas' + 'ic ' + MARCA + '"'),
        ("token Authorization en JSON", '{"Authori' + 'zation": "' + tok + '"}',
         '{"Authori' + 'zation": "' + MARCA + '"}'),
        ("token api_key", "https://h/x?api_" + "key=" + tok + "&n=1", "https://h/x?api_" + "key=" + MARCA + "&n=1"),
        ("token apikey", "https://h/x?a=1&api" + "key=" + tok, "https://h/x?a=1&api" + "key=" + MARCA),
        ("token access_token", "https://h/x?access" + "_token=" + tok + "#f",
         "https://h/x?access" + "_token=" + MARCA + "#f"),
        ("token refresh_token", "S=h;refresh" + "_token=" + tok + ";D=x", "S=h;refresh" + "_token=" + MARCA + ";D=x"),
        ("token client_secret", "S=h; client" + "_secret = " + tok + ";", "S=h; client" + "_secret = " + MARCA + ";"),
        ("token parámetro token", "https://h/f?to" + "ken=" + tok, "https://h/f?to" + "ken=" + MARCA),
    ]
    for nombre, texto, queda in tokens:
        out, lineas = redactar(texto)
        casos.append((nombre, out == queda and lineas == [1] and tok not in out
                      and len(escanear(texto, "a.qvs")) == 1 and escanear(out, "a.qvs") == []
                      and redactar(out) == (out, [])))
    casos += [
        ("query REST redacta el valor", "Ab12cd34" not in redactar('QUERY "api_' + 'key" "Ab12cd34"')[0]),
        ("Bearer corto tras Authorization", len(escanear("Authori" + "zation: Bea" + "rer abcdef", "a.txt")) == 1),
        ("json con número bajo clave secreta", escanear(json.dumps({"pass" + "word": 12345678}), "e.json") != []),
    ]
    no_secretos = [
        ("no secreto: la palabra token en prosa", "El token de sesión expira; pide uno nuevo."),
        ("no secreto: TokenCount", "LET vTokenCount = Count(DISTINCT TokenCount);"),
        ("no secreto: URL sin esos parámetros", "https://h/api/v1/tokens?page=2&limit=10&TokenCount=5"),
        ("no secreto: Bearer en prosa", "Bearer de la tarjeta: ver anexo."),
    ]
    for nombre, texto in no_secretos:
        casos.append((nombre, escanear(texto, "a.qvs") == [] and redactar(texto) == (texto, [])))
    return casos


def _autotest() -> str | None:
    """Devuelve None si todos los casos pasan, o el nombre del primero que falla."""
    for nombre, ok in _casos():
        if not ok:
            return nombre
    return None


def _git(*args, cwd=None, binario=False, nul=False):
    r = subprocess.run(["git", *args], capture_output=True, cwd=cwd,
                       **({} if binario or nul else {"text": True, "encoding": "utf-8"}))
    if r.returncode != 0:
        raise RuntimeError("git " + " ".join(args) + " falló")
    if binario:
        return r.stdout
    if nul:
        return [x.decode("utf-8") for x in r.stdout.split(b"\x00") if x]
    return [x for x in r.stdout.splitlines() if x]


def _decodificar(datos: bytes) -> str | None:
    """None si el archivo es binario de verdad."""
    if datos[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return datos.decode("utf-16", errors="replace")
    if b"\x00" in datos[:8192]:
        return None
    return datos.decode("utf-8", errors="replace")


def _historial(rango: str):
    """Por cada commit del rango y archivo tocado: (sha, ruta, [(linea_nueva, texto)], binario).

    Un archivo binario para git no trae líneas: va con binario=True y sin hunks.
    """
    r = subprocess.run(
        ["git", "-c", "core.quotepath=off", "log", "-p", "-U0", "--format=%H", rango],
        capture_output=True,
    )
    if r.returncode != 0:
        raise RuntimeError("git log " + rango + " falló")
    sha = ruta = None
    lineas: list = []
    n = 0
    en_cabecera = False
    pendiente = []

    def cerrar():
        nonlocal ruta, lineas
        if sha and ruta and lineas:
            pendiente.append((sha, ruta, lineas, False))
        ruta, lineas = None, []

    for crudo in r.stdout.decode("utf-8", errors="replace").splitlines():
        if re.fullmatch(r"[0-9a-f]{40}", crudo):
            cerrar()
            sha, en_cabecera = crudo, False
        elif crudo.startswith("diff --git "):
            cerrar()
            en_cabecera = True
        elif en_cabecera and crudo.startswith("+++ "):
            ruta = None if crudo == "+++ /dev/null" else crudo[6:].rstrip("\t")
        elif en_cabecera and crudo.startswith("Binary files "):
            m = re.fullmatch(r"Binary files .* and b/(.+) differ", crudo)
            if m:
                pendiente.append((sha, m.group(1), [], True))
        elif crudo.startswith("@@"):
            en_cabecera = False
            m = re.match(r"@@ -\S+ \+(\d+)", crudo)
            n = int(m.group(1)) if m else 0
        elif not en_cabecera and ruta and crudo.startswith("+"):
            lineas.append((n, crudo[1:]))
            n += 1
    cerrar()
    yield from pendiente


def _escanear_commits(rango: str) -> list[str]:
    """Hallazgos por commit, como `<sha corto>:<ruta>:<línea> <regla>`. Nunca el valor.

    Se escanea todo lo que el commit agregó a un archivo, junto, con todas las reglas. Un archivo
    que git ve como binario pero que decodifica como texto (UTF-16) se lee entero.
    """
    salida = []
    for sha, ruta, lineas, binario in _historial(rango):
        if binario:
            try:
                datos = _git("show", sha + ":" + ruta, binario=True)
            except (RuntimeError, OSError):
                continue
            texto = _decodificar(datos)
            if texto is None:
                continue
            numeros = None
        else:
            texto = "\n".join(t for _, t in lineas)
            numeros = [n for n, _ in lineas]
        for h in escanear(texto, ruta):
            linea = h.linea if numeros is None or not h.linea else numeros[h.linea - 1]
            donde = h.camino if h.camino else linea
            salida.append(f"{sha[:7]}:{ruta}:{donde} {h.regla}")
    return salida


def main(argv: list[str] | None = None) -> int:
    preparar_salida()
    ap = argparse.ArgumentParser(prog="escanear_credenciales")
    ap.add_argument("rutas", nargs="*")
    ap.add_argument("--staged", action="store_true")
    ap.add_argument("--autotest", action="store_true")
    ap.add_argument("--commits", metavar="RANGO",
                    help="escanea las líneas que agrega cada commit del rango (ej. origin/main..HEAD)")
    args = ap.parse_args(argv)
    try:  # una ruta con tilde no debe romper la salida en una consola cp1252
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass

    if args.autotest:
        fallo = _autotest()
        print("autotest ok" if fallo is None else "autotest falló: " + fallo)
        return 0 if fallo is None else 1

    if args.commits:
        try:
            hallazgos = _escanear_commits(args.commits)
        except FileNotFoundError:
            print("error: git no está instalado o no está en el PATH", file=sys.stderr)
            return 1
        except (RuntimeError, OSError) as e:
            print("error: no se pudo leer el historial de git (" + str(e) + ")", file=sys.stderr)
            return 2
        for linea in hallazgos:
            print(linea)
        return 1 if hallazgos else 0

    raiz = None
    explicitas = bool(args.rutas)
    if explicitas:
        rutas = args.rutas
    else:
        try:
            raiz = _git("rev-parse", "--show-toplevel")[0]
            if args.staged:
                rutas = _git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z", cwd=raiz, nul=True)
            else:
                rutas = _git("ls-files", "-z", cwd=raiz, nul=True)
        except FileNotFoundError:
            print("error: git no está instalado o no está en el PATH", file=sys.stderr)
            return 1
        except (RuntimeError, OSError, IndexError) as e:
            print("error: no se pudo listar los archivos de git (" + str(e) + ")", file=sys.stderr)
            return 2

    total = 0
    errores = 0
    permitidas = []
    for ruta in rutas:
        try:
            if args.staged and not explicitas:
                datos = _git("show", ":" + ruta, cwd=raiz, binario=True)
            else:
                with open(os.path.join(raiz, ruta) if raiz else ruta, "rb") as f:
                    datos = f.read()
        except FileNotFoundError:
            if explicitas:
                print(f"error: {ruta} no existe", file=sys.stderr)
                errores += 1
            continue  # un archivo rastreado y borrado en el árbol no se lee
        except (OSError, RuntimeError) as e:
            print(f"error: no se pudo leer {ruta} ({e})", file=sys.stderr)
            errores += 1
            continue
        texto = _decodificar(datos)
        if texto is None:
            continue
        hallazgos, lineas_permitidas = _escanear(texto, ruta)
        for h in hallazgos:
            print(f"{h.ubicacion()} {h.regla}")
            total += 1
        permitidas.extend(f"{ruta}:{n}" for n in lineas_permitidas)
    if permitidas:
        print(f"Líneas permitidas por marca: {len(permitidas)}")
        for p in permitidas:
            print("  " + p)
    if errores:
        return 2
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
