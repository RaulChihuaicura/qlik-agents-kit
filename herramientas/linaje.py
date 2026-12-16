"""Linaje y conexiones de una app de Qlik Sense, a partir de GetLineage, el script y la QRS."""

import re

from herramientas.sintaxis import quitar_comentarios

_DESTINO = r"""\[[^\]\r\n]*\]|'[^'\r\n]*'|"[^"\r\n]*"|[^\s(;\[]+"""
_REF = re.compile(
    r"\b(?:FROM|INTO|BINARY)\s+(?P<ruta>" + _DESTINO + ")", re.IGNORECASE
)
# Tras el INTO de un STORE solo puede venir el formato `(qvd)` o el fin de la sentencia, así que un
# destino sin corchetes puede traer espacios (`lib://Con/Panel Ventas/x.qvd(qvd);`): llega hasta ahí.
_DESTINO_STORE = (r"""\[[^\]\r\n]*\]|'[^'\r\n]*'|"[^"\r\n]*"|"""
                  r"""[^\s(;\[][^(;\r\n]*?(?=\s*(?:\(|;|$))""")
_STORE = re.compile(
    r"\bSTORE\s+(?P<cuerpo>[^;]*?)\s+INTO\s+(?P<destino>" + _DESTINO_STORE + ")",
    re.IGNORECASE | re.MULTILINE,
)
_CUERPO_FROM = re.compile(r"\bFROM\s+(?P<tabla>.+)$", re.IGNORECASE | re.DOTALL)


_SOLO_CONEXION = re.compile(
    r"(?:LIB\s+)?CONNECT\s+TO\s+(?:\[([^\]=(;]+)\]|'([^'=(;]+)')$", re.IGNORECASE
)


def _pelar(token):
    token = token.strip()
    if len(token) >= 2 and (token[0], token[-1]) in (("[", "]"), ("'", "'"), ('"', '"')):
        token = token[1:-1].strip()
    return token


def referencias_lib(script: str) -> list:
    """Rutas `lib://...` distintas tras FROM, INTO o BINARY, en orden de aparición."""
    vistas = []
    for m in _REF.finditer(quitar_comentarios(script)):
        ruta = _pelar(m.group("ruta"))
        if ruta.lower().startswith("lib://") and ruta not in vistas:
            vistas.append(ruta)
    return vistas


def _nombre_y_subruta(ruta):
    resto = ruta[len("lib://"):]
    nombre, _, sub = resto.partition("/")
    return nombre, sub


def resolver_lib(ruta: str, conexiones_qrs) -> "str | None":
    """Traduce una ruta lib:// a su ruta de red. Solo resuelve conexiones tipo folder."""
    if not ruta.lower().startswith("lib://"):
        return None
    nombre, sub = _nombre_y_subruta(ruta)
    for c in conexiones_qrs or []:
        if str(c.get("name", "")).lower() == nombre.lower():
            if str(c.get("type", "")).lower() != "folder" or not c.get("connectionstring"):
                return None
            base = c["connectionstring"].rstrip("\\")
            return base + "\\" + sub.replace("/", "\\")
    return None


_CONNECT = re.compile(r"\bCONNECT(?:32|64)?\s+TO\b", re.IGNORECASE)
_ESQUEMA = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*)://([^/?#\]'\"\s]*)")


def _nucleo(fuente: str) -> str:
    """La fuente sin los corchetes o comillas que la envuelven. Si el cierre no está al final (por
    ejemplo, `[https://h/x] (txt)`), se quita solo la apertura: basta para leer esquema y host."""
    t = _pelar(fuente)
    return t.lstrip("[\"'").strip() if t[:1] in ("[", "'", '"') else t


def reducir_web(texto: str) -> str:
    """`esquema://host/[REDACTADO]` si el texto es una URL de un esquema distinto de `lib`, aunque
    venga entre corchetes o comillas; si no, el texto tal cual. Nunca deja usuario, clave, ruta,
    consulta ni fragmento."""
    m = _ESQUEMA.match(_nucleo(texto))
    if not m or m.group(1).lower() == "lib":
        return texto
    esquema, autoridad = m.group(1).lower(), m.group(2)
    resto = _nucleo(texto)[m.end():]
    if "@" in resto and "@" not in autoridad:
        # Un usuario o una clave con `/` sin codificar corta la autoridad antes de la `@`: lo
        # que parece el host puede ser el usuario. No se publica nada de la autoridad.
        return f"{esquema}://[REDACTADO]"
    return f"{esquema}://{autoridad.rsplit('@', 1)[-1]}/[REDACTADO]"


def clasificar(fuente: str) -> str:
    if _CONNECT.search(fuente):
        return "conexion"
    nucleo = _nucleo(fuente)
    bajo = nucleo.lower()
    if bajo.startswith(("http://", "https://")):
        return "web"
    if ";" in nucleo:
        return "conexion"
    m = re.search(r"\.([A-Za-z0-9]+)$", nucleo)
    if not m and not re.search(r"[\\/]", nucleo):
        return "conexion"
    ext = m.group(1).lower() if m else ""
    if ext == "qvd":
        return "qvd"
    if ext in ("xlsx", "xls"):
        return "excel"
    if ext in ("csv", "txt"):
        return "texto"
    return "archivo"


def fuente_publicable(fuente: str) -> str:
    if _CONNECT.search(fuente) or clasificar(fuente) == "conexion":
        m = _SOLO_CONEXION.match(fuente.strip())
        if m and not _ESQUEMA.match(_nucleo(fuente)):
            return f"CONNECT TO [{m.group(1) or m.group(2)}]"
        return "[CONEXION]"
    return reducir_web(fuente)


def escrituras(script: str, conexiones_qrs=None) -> list:
    """`{tabla, destino}` de cada STORE, con el destino resuelto si se puede."""
    return _escrituras_de(quitar_comentarios(script), conexiones_qrs)


_SENTENCIA_STORE = re.compile(r"^\{\s*STORE\s*-\s*(?P<sentencia>.*?)\s*\}\s*;?\s*$",
                              re.IGNORECASE | re.DOTALL)


def escrituras_de_linaje(qlineage, conexiones_qrs=None):
    """Las escrituras que ejecutó la última recarga, según GetLineage. En Sense cada STORE llega
    como `{STORE - <sentencia STORE ya expandida>};` (medido el 23-11-2026). None si el linaje no
    trae ninguna, o si alguna trae solo la ruta, sin la sentencia: sin ella no se sabe la tabla."""
    salida = []
    for e in qlineage or []:
        disc = str(e.get("qDiscriminator", "")).strip()
        if not _STORE_LINAJE.match(disc):
            continue
        m = _SENTENCIA_STORE.match(disc)
        hallada = _escrituras_de(m.group("sentencia") + ";", conexiones_qrs) if m else []
        if len(hallada) != 1:
            return None
        salida.extend(hallada)
    return salida or None


def _escrituras_de(texto: str, conexiones_qrs) -> list:
    salida = []
    for m in _STORE.finditer(texto):
        cuerpo = m.group("cuerpo").strip()
        f = _CUERPO_FROM.search(cuerpo)
        tabla = _pelar(f.group("tabla")) if f else _pelar(cuerpo)
        destino = _pelar(m.group("destino"))
        salida.append(
            {"tabla": tabla,
             "destino": resolver_lib(destino, conexiones_qrs) or reducir_web(destino)}
        )
    return salida


_STORE_LINAJE = re.compile(r"^\{\s*STORE\s*-", re.IGNORECASE)
_AUTOGENERATE = re.compile(r"^AUTOGENERATE(?:\s|\(|;|$)", re.IGNORECASE)


def es_escritura_o_generada(discriminador: str) -> bool:
    """Un STORE (`{STORE - ruta(qvd)}`) es una escritura y un AUTOGENERATE no lee nada: ninguno
    de los dos es una fuente de lectura, así que no entran en `lee` ni en `internas`."""
    d = discriminador.strip()
    return bool(_STORE_LINAJE.match(d) or _AUTOGENERATE.match(d))


def armar_linaje(qlineage, script: str, conexiones_qrs=None) -> dict:
    lee, resident, inline = [], 0, 0
    for e in qlineage or []:
        disc = str(e.get("qDiscriminator", "")).strip().rstrip(";").strip()
        if not disc:
            continue
        mayus = disc.upper()
        if es_escritura_o_generada(disc):
            continue
        if mayus.startswith("RESIDENT"):
            resident += 1
            continue
        if mayus.startswith("INLINE"):
            inline += 1
            continue
        fuente = fuente_publicable(disc)
        item = {"fuente": fuente, "tipo": clasificar(disc)}
        if item not in lee:
            lee.append(item)
    escribe = escrituras_de_linaje(qlineage, conexiones_qrs)
    origen_escribe = "GetLineage"
    if escribe is None:
        escribe, origen_escribe = escrituras(script, conexiones_qrs), "script"
    return {
        "lee": lee,
        "escribe": escribe,
        "internas": {"resident": resident, "inline": inline},
        "origen": {"lee": "GetLineage", "escribe": origen_escribe},
    }


def armar_conexiones(script: str, conexiones_qrs) -> tuple:
    """Una entrada por conexión usada en el script; ruta_real solo para tipo folder."""
    por_nombre = {str(c.get("name", "")).lower(): c for c in conexiones_qrs or []}
    entradas, faltan, vistos = [], [], set()
    for ruta in referencias_lib(script):
        nombre, _ = _nombre_y_subruta(ruta)
        if nombre.lower() in vistos:
            continue
        vistos.add(nombre.lower())
        c = por_nombre.get(nombre.lower())
        if c is None:
            faltan.append(nombre)
            entradas.append({"nombre": nombre, "tipo": "desconocido", "ruta_real": None})
            continue
        tipo = str(c.get("type", ""))
        real = None
        if tipo.lower() == "folder" and c.get("connectionstring"):
            real = c["connectionstring"].rstrip("\\")
        entradas.append({"nombre": nombre, "tipo": tipo, "ruta_real": real})
    return entradas, faltan
