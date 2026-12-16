"""Lectura de un `.qvw` y de su log de recarga sin abrir QlikView. Solo lectura de bytes.

Devuelve texto de script, metadatos y definiciones; nunca valores de datos. De una variable se lee
`<RawValue>` y jamás `<ShownValue>` (el valor calculado). `<RawValue>` es la definición en una
variable de `SET`, pero en una de `LET` es el resultado de la última recarga: ese valor se descarta
en `definir_variables` (`variables.py`), que toma la definición del script. El script sale sin
redactar: la redacción la hace `inventario`.
"""

import html
import re
import zlib

ZLIB_HEADERS = (b"\x78\x01", b"\x78\x5e", b"\x78\x9c", b"\x78\xda")
SONDA = 262144             # bytes que se descomprimen para descartar candidatos falsos
TOPE = 64 * 1024 * 1024    # tope de descompresión del bloque bueno
PISTAS = (b"///$tab", b"SET ThousandSep", b"$(Must_Include", b"SET DateFormat")

RE_CABECERA_ZLIB = re.compile(rb"\x78[\x01\x5e\x9c\xda]")
# ShownValue es un valor calculado: se quita del bloque antes de leer cualquier campo, también si
# viene anidado dentro de otro campo o sin cierre (en ese caso se descarta hasta el final del bloque).
RE_SHOWN = re.compile(rb"<ShownValue\b[^>]*>.*?</ShownValue>|<ShownValue\b.*\Z", re.S)
RE_RESUMEN =re.compile(rb"<DocumentSummary>.*?</DocumentSummary>", re.S)
RE_HOJA = re.compile(rb"<Sheet>(.*?)</Sheet>", re.S)
RE_OBJETO = re.compile(rb"<SheetObject>(.*?)</SheetObject>", re.S)
RE_EXPRESION = re.compile(rb"<Expression>(.*?)</Expression>", re.S)
RE_VARIABLE = re.compile(rb"<VariableDescription>(.*?)</VariableDescription>", re.S)
RE_DISCRIMINADOR = re.compile(rb"<Discriminator>(.*?)</Discriminator>", re.S)
RE_HIJOS = re.compile(rb"<ChildObjects>(.*?)</ChildObjects>", re.S)
RE_OBJECT_ID = re.compile(rb"<ObjectId>(.*?)</ObjectId>", re.S)

# Prefijos del log: "20260101T080000.123-0300 0012 " o "20260101 08:00:00: 0012 ".
RE_PREFIJO_NUEVO = re.compile(
    r"^\s*(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})\.\d+[-+]\d{4}\s*(?:\d{1,5}\s+)?")
RE_PREFIJO_ANTIGUO = re.compile(
    r"^\s*(\d{4})(\d{2})(\d{2})\s+(\d{1,2}):(\d{2}):(\d{2}):\s*(?:\d{1,5}\s+)?")
RE_STORE = re.compile(
    r"(?i)^\s*store\s+(?:\[([^\]]+)\]|([^\s,]+))\s+into\s+"
    r"(?:\[([^\]]+)\]|\"([^\"]+)\"|'([^']+)'|(.+))")
# Un destino sin comillas llega hasta el formato `(qvd)`/`(txt)`/`(...)`, con o sin espacio antes,
# hasta `;` o hasta el fin de línea; no se corta en el primer espacio.


def _destino(sin_comillas: str) -> str:
    resto = sin_comillas.strip()
    if resto.endswith(";"):
        resto = resto[:-1].rstrip()
    # Solo el último paréntesis es el formato; uno dentro de la ruta (`Copia (2)\\x.qvd`) no lo es.
    return re.sub(r"\s*\([^()]*\)\s*$", "", resto).strip()


def _texto(datos: bytes) -> str:
    """UTF-8 con caída a latin-1, y entidades HTML resueltas."""
    try:
        txt = datos.decode("utf-8")
    except UnicodeDecodeError:
        txt = datos.decode("latin-1")
    return html.unescape(txt)


def _campo(bloque: bytes, etiqueta: str) -> str:
    """Contenido de la primera `<etiqueta>`; vacío si no está. No se usa con ShownValue."""
    et = etiqueta.encode()
    m = re.search(rb"<" + et + rb">(.*?)</" + et + rb">", bloque, re.S)
    return _texto(m.group(1)).strip() if m else ""


def _sin_prefijo(oid: str) -> str:
    return oid[len("Document\\"):] if oid.startswith("Document\\") else oid


def extraer_script(raw: bytes) -> str | None:
    """Script de carga del binario: el bloque zlib que contiene `///$tab`. Sin redactar."""
    mv = memoryview(raw)  # rebanar sin copiar; sin esto el escaneo es cuadrático
    # Una sola pasada por las cabeceras: buscar cada una con find() en cada vuelta reescaneaba
    # hasta el final las que ya no aparecen (cuadrático sobre entrada densa en cabeceras).
    for m in RE_CABECERA_ZLIB.finditer(raw):
        off = m.start()
        try:
            cabeza = zlib.decompressobj().decompress(mv[off:], SONDA)
        except zlib.error:
            continue
        if len(cabeza) < 200 or not any(p in cabeza for p in PISTAS):
            continue
        try:
            blob = zlib.decompressobj().decompress(mv[off:], TOPE)
        except zlib.error:
            continue
        for enc in ("utf-8", "utf-16-le", "latin-1"):
            texto = blob.decode(enc, errors="ignore")
            if "///$tab" in texto:
                return _limpiar_script(texto)
    return None


def _limpiar_script(texto: str) -> str:
    texto = texto.replace("\x00", "")
    i = texto.find("///$tab")
    if i > 0:
        texto = texto[i:]
    texto = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f]{4,}.*$", "", texto, flags=re.S)
    return texto.replace("\r\n", "\n")


def resumenes(raw: bytes) -> list[bytes]:
    """Bloques `<DocumentSummary>…</DocumentSummary>`. El resto del módulo trabaja sobre el último."""
    return RE_RESUMEN.findall(raw)


def variables(resumen: bytes) -> list[dict]:
    """Variables no reservadas: nombre, `RawValue` y si es de configuración. En una variable de
    `LET` el `RawValue` es el resultado de la recarga y se descarta en `definir_variables`."""
    salida = []
    for bloque in RE_VARIABLE.findall(resumen):
        bloque = RE_SHOWN.sub(b"", bloque)
        if _campo(bloque, "IsReserved").lower() != "false":
            continue
        salida.append({"qName": _campo(bloque, "Name"),
                       "qDefinition": _campo(bloque, "RawValue"),
                       "qIsConfig": _campo(bloque, "IsConfig").lower() == "true"})
    return salida


def hojas_y_objetos(resumen: bytes) -> tuple[list[dict], list[dict]]:
    """Hojas y objetos de hoja, con los ids de los dos sin `Document\\` y las expresiones colgadas
    por id."""
    expresiones: dict[str, list[dict]] = {}
    for bloque in RE_EXPRESION.findall(resumen):
        oid = _sin_prefijo(_campo(bloque, "ObjectId"))
        exp = {"etiqueta": _campo(bloque, "Label"), "definicion": _campo(bloque, "Definition"),
               "comentario": _campo(bloque, "Comment")}
        lista = expresiones.setdefault(oid, [])
        if exp not in lista:
            lista.append(exp)

    hojas, vistas = [], set()
    for bloque in RE_HOJA.findall(resumen):
        hid = _sin_prefijo(_campo(bloque, "SheetId"))
        if hid in vistas:
            continue
        vistas.add(hid)
        hijos = []
        for h in RE_HIJOS.findall(bloque):
            hijos += [_sin_prefijo(_texto(x).strip()) for x in RE_OBJECT_ID.findall(h)]
        hojas.append({"tipo": "sheet", "id": hid,
                      "propiedades": {"titulo": _campo(bloque, "Title"), "hijos": hijos}})

    objetos, vistos = [], set()
    for bloque in RE_OBJETO.findall(resumen):
        oid = _sin_prefijo(_campo(bloque, "ObjectId"))
        if oid in vistos:
            continue
        vistos.add(oid)
        objetos.append({"tipo": _campo(bloque, "Type"), "id": oid, "propiedades": {
            "titulo": _campo(bloque, "Caption"), "campo": _campo(bloque, "Field"),
            "texto": _campo(bloque, "Text"), "expresiones": expresiones.get(oid, [])}})
    return hojas, objetos


def linaje_plano(resumen: bytes) -> list[str]:
    """`Discriminator` distintos del resumen, en orden de aparición y sin entidades HTML."""
    vistos: dict[str, None] = {}
    for d in RE_DISCRIMINADOR.findall(resumen):
        t = _texto(d).strip()
        if t:
            vistos.setdefault(t, None)
    return list(vistos)


def tarea(resumen: bytes) -> str | None:
    """Nombre de la tarea del programador, o `None` si viene vacío."""
    return _campo(resumen, "SchedulerTaskName") or None


def _fecha_linea(linea: str) -> tuple[str | None, str]:
    """(fecha ISO o None, línea sin prefijo)."""
    for rx in (RE_PREFIJO_NUEVO, RE_PREFIJO_ANTIGUO):
        m = rx.match(linea)
        if m:
            a, mes, d, h, mi, s = m.groups()
            return f"{a}-{mes}-{d}T{int(h):02d}:{mi}:{s}", linea[m.end():]
    return None, linea


def leer_log(datos: bytes) -> dict:
    """`{"stores": [{"tabla", "destino"}], "ultima_fecha": ISO | None}` desde el `.log` de recarga."""
    if datos[:2] in (b"\xff\xfe", b"\xfe\xff"):
        texto = datos.decode("utf-16", errors="replace")
    else:
        try:
            texto = datos.decode("utf-8-sig")
        except UnicodeDecodeError:
            texto = datos.decode("latin-1")
    texto = html.unescape(texto).lstrip("﻿")
    stores, ultima = [], None
    for linea in texto.splitlines():
        fecha, resto = _fecha_linea(linea)
        if fecha:
            ultima = fecha
        m = RE_STORE.match(resto)
        if m:
            destino = (m.group(3) or m.group(4) or m.group(5) or _destino(m.group(6) or "")).strip()
            stores.append({"tabla": (m.group(1) or m.group(2)).strip(), "destino": destino})
    return {"stores": stores, "ultima_fecha": ultima}
