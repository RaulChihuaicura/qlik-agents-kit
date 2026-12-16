#!/usr/bin/env python3
"""Lector de QVD (QlikView/Qlik Sense) para verificar supuestos contra el dato real.

Existe para convertir en comando ejecutable la regla de CLAUDE.md: antes de fijar
la logica de un script de carga que depende de un supuesto sobre un QVD (unicidad
de una llave, riesgo de fan-out en un JOIN, formato de un campo), hay que
verificarlo leyendo el QVD, no darlo por hecho. La misma disciplina aplica al fix.

Cada subcomando responde UNA pregunta y devuelve poco texto, porque el consumidor
habitual es un subagente cuyo retorno no debe inundar el hilo principal.

    info        que hay aca
    fields      que campos y con que cardinalidad
    unique      es unica esta llave
    join-check  este JOIN hace fan-out
    values      que formato y precision tiene este campo
    agg         cuanto pesa esto en cifras

Solo stdlib. Solo lectura: nunca escribe un QVD ni ejecuta una recarga.

Formato QVD, para quien tenga que mantener esto:
  [header XML] </QvdTableHeader> \\r\\n \\x00 [symbol tables] [record section]
  Las symbol tables guardan los valores distintos de cada campo. La record
  section guarda, por fila, un indice hacia la symbol table de cada campo,
  empaquetado en bits (no en bytes), por eso hay que desempaquetar a mano.
"""

import argparse
import json
import struct
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

from herramientas.consola import preparar_salida

HEADER_TAG = b"</QvdTableHeader>"

# Tipos de simbolo en la symbol table
SYM_INT = 1  # entero de 4 bytes
SYM_REAL = 2  # double de 8 bytes
SYM_STR = 4  # string terminado en nulo
SYM_DUAL_INT = 5  # entero de 4 bytes + string
SYM_DUAL_REAL = 6  # double de 8 bytes + string


class QvdError(Exception):
    pass


class Symbol:
    """Un valor distinto de un campo. Puede tener cara numerica, textual o ambas."""

    __slots__ = ("num", "text")

    def __init__(self, num=None, text=None):
        self.num = num
        self.text = text

    def display(self):
        if self.text is not None:
            return self.text
        if self.num is None:
            return ""
        if isinstance(self.num, float) and self.num.is_integer():
            return str(int(self.num))
        return str(self.num)

    def numeric(self):
        """Valor numerico si lo tiene. Un dual devuelve su numero, no su texto."""
        return self.num

    def key(self):
        """Valor con el que Qlik asocia este simbolo.

        Qlik compara duales por su parte NUMERICA, no por su texto. Importa
        mucho en fechas: una tabla puede guardar 46204 sin mascara y otra el
        dual (46204, '27-07-2026'), y en Qlik esas dos asocian sin problema.
        Comparar el texto daria un 'sin match' falso, que es peor que no medir
        porque parece un hallazgo.
        """
        if self.num is not None:
            n = self.num
            if isinstance(n, float) and n.is_integer():
                n = int(n)
            return ("n", n)
        return ("s", self.text)


class Field:
    __slots__ = ("name", "bit_offset", "bit_width", "bias", "n_symbols",
                 "offset", "length", "symbols", "tags")

    def __init__(self, name, bit_offset, bit_width, bias, n_symbols, offset, length, tags):
        self.name = name
        self.bit_offset = bit_offset
        self.bit_width = bit_width
        self.bias = bias
        self.n_symbols = n_symbols
        self.offset = offset
        self.length = length
        self.tags = tags
        self.symbols = []


class Qvd:
    def __init__(self, path):
        self.path = path
        with open(path, "rb") as fh:
            self.data = fh.read()
        self._parse_header()
        self._parse_symbols()

    # -- header ------------------------------------------------------------

    def _parse_header(self):
        end = self.data.find(HEADER_TAG)
        if end == -1:
            raise QvdError(f"no parece un QVD (falta {HEADER_TAG.decode()}): {self.path}")
        raw = self.data[: end + len(HEADER_TAG)]
        # Tras el tag vienen \r\n\x00 antes de las symbol tables.
        self.data_start = end + len(HEADER_TAG)
        while self.data_start < len(self.data) and self.data[self.data_start] in (0x0D, 0x0A, 0x00):
            self.data_start += 1

        root = ET.fromstring(raw.decode("utf-8", "replace"))

        def txt(node, tag, default=""):
            el = node.find(tag)
            return el.text if el is not None and el.text is not None else default

        self.table_name = txt(root, "TableName")
        self.created = txt(root, "CreateUtcTime")
        self.creator = txt(root, "CreatorDoc")
        self.n_records = int(txt(root, "NoOfRecords", "0"))
        self.record_size = int(txt(root, "RecordByteSize", "0"))
        self.record_offset = int(txt(root, "Offset", "0"))

        self.fields = []
        for fh in root.findall("./Fields/QvdFieldHeader"):
            tags = [t.text for t in fh.findall("./Tags/String") if t.text]
            self.fields.append(Field(
                name=txt(fh, "FieldName"),
                bit_offset=int(txt(fh, "BitOffset", "0")),
                bit_width=int(txt(fh, "BitWidth", "0")),
                bias=int(txt(fh, "Bias", "0")),
                n_symbols=int(txt(fh, "NoOfSymbols", "0")),
                offset=int(txt(fh, "Offset", "0")),
                length=int(txt(fh, "Length", "0")),
                tags=tags,
            ))

    # -- symbol tables -----------------------------------------------------

    def _parse_symbols(self):
        for f in self.fields:
            start = self.data_start + f.offset
            buf = self.data[start:start + f.length]
            f.symbols = self._read_symbols(buf, f.n_symbols, f.name)

    @staticmethod
    def _read_symbols(buf, count, field_name):
        out = []
        i = 0
        n = len(buf)
        for _ in range(count):
            if i >= n:
                break
            t = buf[i]
            i += 1
            if t == SYM_INT:
                out.append(Symbol(num=int.from_bytes(buf[i:i + 4], "little", signed=True)))
                i += 4
            elif t == SYM_REAL:
                out.append(Symbol(num=struct.unpack("<d", buf[i:i + 8])[0]))
                i += 8
            elif t == SYM_STR:
                j = buf.find(b"\x00", i)
                if j == -1:
                    j = n
                out.append(Symbol(text=buf[i:j].decode("utf-8", "replace")))
                i = j + 1
            elif t == SYM_DUAL_INT:
                num = int.from_bytes(buf[i:i + 4], "little", signed=True)
                i += 4
                j = buf.find(b"\x00", i)
                if j == -1:
                    j = n
                out.append(Symbol(num=num, text=buf[i:j].decode("utf-8", "replace")))
                i = j + 1
            elif t == SYM_DUAL_REAL:
                num = struct.unpack("<d", buf[i:i + 8])[0]
                i += 8
                j = buf.find(b"\x00", i)
                if j == -1:
                    j = n
                out.append(Symbol(num=num, text=buf[i:j].decode("utf-8", "replace")))
                i = j + 1
            else:
                raise QvdError(
                    f"tipo de simbolo desconocido 0x{t:02x} en el campo '{field_name}'"
                )
        return out

    # -- record section ----------------------------------------------------

    def field(self, name):
        for f in self.fields:
            if f.name.lower() == name.lower():
                return f
        disponibles = ", ".join(f.name for f in self.fields)
        raise QvdError(f"el campo '{name}' no existe en {self.table_name}. Hay: {disponibles}")

    def indices(self, names):
        """Genera, por fila, la tupla de indices de simbolo de los campos pedidos.

        Un indice negativo es NULL (Qlik lo codifica con el Bias).
        """
        fields = [self.field(n) for n in names]
        start = self.data_start + self.record_offset
        size = self.record_size
        data = self.data
        specs = [(f.bit_offset, (1 << f.bit_width) - 1, f.bias, f.bit_width) for f in fields]

        for r in range(self.n_records):
            off = start + r * size
            packed = int.from_bytes(data[off:off + size], "little")
            row = []
            for bit_offset, mask, bias, width in specs:
                idx = bias if width == 0 else ((packed >> bit_offset) & mask) + bias
                row.append(idx)
            yield row

    def column(self, name):
        """Genera los valores (Symbol o None si es NULL) de un campo."""
        f = self.field(name)
        syms = f.symbols
        for (idx,) in self.indices([name]):
            yield syms[idx] if 0 <= idx < len(syms) else None

    def keys(self, names):
        """Genera la llave de cada fila como tupla comparable, o None si hay NULL.

        Acepta varios campos porque en Qlik la llave de un JOIN suele ser
        compuesta. Tratar una llave compuesta como si fuera de un solo campo
        da un 'sin fan-out' falso, que es peor que no medir.

        Usa `Symbol.key()` y no `display()`: la comparacion tiene que ser por
        valor numerico cuando lo hay, como asocia Qlik, o dos fechas iguales
        con distinta mascara no cruzarian.
        """
        fields = [self.field(n) for n in names]
        for row in self.indices(names):
            clave = []
            nulo = False
            for f, idx in zip(fields, row):
                if 0 <= idx < len(f.symbols):
                    clave.append(f.symbols[idx].key())
                else:
                    nulo = True
                    break
            yield None if nulo else tuple(clave)

    @staticmethod
    def key_texto(clave):
        """Version legible de una llave, para mostrarla en un hallazgo."""
        partes = []
        for tipo, val in clave:
            partes.append(str(val) if tipo == "n" else val)
        return "+".join(partes)


# -- formato de salida -----------------------------------------------------

def fmt(n):
    """Miles con punto, al modo es-CL."""
    if isinstance(n, float):
        if n.is_integer():
            n = int(n)
        else:
            return f"{n:,.2f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    return f"{n:,}".replace(",", ".")


def parse_where(spec):
    """Interpreta 'CAMPO=v1,v2,...' y devuelve (campo, set de valores).

    Existe porque los scripts Qlik casi siempre filtran antes de usar una tabla
    (`Where Match(...)`, `Where a or b`), y medir sin ese filtro devuelve una
    cota superior en vez de la cifra. Una cota presentada como cifra es peor
    que no medir.
    """
    if not spec:
        return None, None
    if "=" not in spec:
        raise QvdError(
            f"filtro mal formado: '{spec}'. Se espera CAMPO=valor o CAMPO=val1,val2,..."
        )
    campo, valores = spec.split("=", 1)
    campo = campo.strip()
    vals = {v.strip() for v in valores.split(",") if v.strip()}
    if not campo or not vals:
        raise QvdError(f"filtro mal formado: '{spec}'")
    return campo, vals


def emit(payload, text_lines, as_json):
    # En Windows la consola suele venir en cp1252 y se come los acentos y los
    # separadores. Forzar UTF-8 evita que el consumidor (a menudo un subagente)
    # reciba mojibake en nombres de campo o valores.
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    else:
        print("\n".join(text_lines))


# -- subcomandos -----------------------------------------------------------

def cmd_info(args):
    q = Qvd(args.qvd)
    payload = {
        "tabla": q.table_name,
        "registros": q.n_records,
        "campos": len(q.fields),
        "creado": q.created,
        "creador": q.creator,
        "bytes_por_registro": q.record_size,
    }
    lines = [
        f"{q.table_name}  ·  {fmt(q.n_records)} registros  ·  {len(q.fields)} campos",
        f"creado: {q.created}",
        f"origen: {q.creator}",
    ]
    emit(payload, lines, args.json)


def cmd_fields(args):
    q = Qvd(args.qvd)
    nulls = {f.name: 0 for f in q.fields}
    if not args.no_nulls:
        names = [f.name for f in q.fields]
        for row in q.indices(names):
            for name, idx in zip(names, row):
                if idx < 0:
                    nulls[name] += 1

    payload = {"tabla": q.table_name, "registros": q.n_records, "campos": []}
    lines = [f"{q.table_name}  ·  {fmt(q.n_records)} registros",
             f"{'campo':<28} {'distintos':>10} {'nulos':>10}"]
    for f in q.fields:
        nl = "-" if args.no_nulls else fmt(nulls[f.name])
        payload["campos"].append({
            "nombre": f.name,
            "distintos": f.n_symbols,
            "nulos": None if args.no_nulls else nulls[f.name],
        })
        lines.append(f"{f.name:<28} {fmt(f.n_symbols):>10} {nl:>10}")
    emit(payload, lines, args.json)


def cmd_unique(args):
    q = Qvd(args.qvd)
    f = q.field(args.campo)
    w_campo, w_vals = parse_where(getattr(args, "where", None))
    campos = [f.name] + ([w_campo] if w_campo else [])
    fields = [q.field(c) for c in campos]

    counts = Counter()
    nulls = 0
    descartadas = 0
    for row in q.indices(campos):
        if w_campo:
            fw = fields[1]
            iw = row[1]
            vw = fw.symbols[iw].display() if 0 <= iw < len(fw.symbols) else None
            if vw not in w_vals:
                descartadas += 1
                continue
        idx = row[0]
        if idx < 0:
            nulls += 1
        else:
            counts[idx] += 1

    distintos = len(counts)
    total = sum(counts.values()) + nulls
    dups = {i: c for i, c in counts.items() if c > 1}
    filas_duplicadas = sum(c for c in dups.values()) - len(dups)
    es_unica = not dups and nulls == 0

    ejemplos = []
    for i, c in sorted(dups.items(), key=lambda kv: -kv[1])[:5]:
        val = f.symbols[i].display() if i < len(f.symbols) else "?"
        ejemplos.append({"valor": val, "veces": c})

    payload = {
        "tabla": q.table_name, "campo": f.name, "unica": es_unica,
        "registros": total, "distintos": distintos,
        "valores_repetidos": len(dups), "filas_sobrantes": filas_duplicadas,
        "nulos": nulls, "ejemplos": ejemplos,
    }
    veredicto = "UNICA" if es_unica else "NO UNICA"
    filtro = f"  ·  filtro {w_campo} en {{{', '.join(sorted(w_vals))}}}" if w_campo else ""
    lines = [
        f"{veredicto}  ·  {q.table_name}.{f.name}{filtro}",
        f"registros: {fmt(total)} · distintos: {fmt(distintos)} · nulos: {fmt(nulls)}"
        + (f" · descartados por filtro: {fmt(descartadas)}" if w_campo else ""),
    ]
    if dups:
        lines.append(
            f"valores repetidos: {fmt(len(dups))} · filas sobrantes: {fmt(filas_duplicadas)}"
        )
        lines.append("ejemplos: " + ", ".join(f"{e['valor']} ({fmt(e['veces'])})" for e in ejemplos))
    emit(payload, lines, args.json)


def cmd_join_check(args):
    izq = Qvd(args.izq)
    der = Qvd(args.der)
    campos_izq = [c.strip() for c in args.campo_izq.split(",")]
    campos_der = [c.strip() for c in args.campo_der.split(",")]
    if len(campos_izq) != len(campos_der):
        raise QvdError(
            f"la llave izquierda tiene {len(campos_izq)} campo(s) y la derecha "
            f"{len(campos_der)}. Una llave compuesta debe tener el mismo numero a ambos lados."
        )
    f_izq = [izq.field(c) for c in campos_izq]
    f_der = [der.field(c) for c in campos_der]

    # Se compara por valor mostrado, no por indice: son symbol tables distintas.
    der_counts = Counter()
    for k in der.keys([f.name for f in f_der]):
        if k is not None:
            der_counts[k] += 1

    izq_keys = Counter()
    izq_nulls = 0
    for k in izq.keys([f.name for f in f_izq]):
        if k is None:
            izq_nulls += 1
        else:
            izq_keys[k] += 1

    filas_post = 0
    sin_match = 0
    peor = (None, 0)
    llaves_multiples = 0
    for k, veces_izq in izq_keys.items():
        n_der = der_counts.get(k, 0)
        if n_der == 0:
            sin_match += veces_izq
            filas_post += veces_izq  # LEFT JOIN conserva la fila
        else:
            filas_post += veces_izq * n_der
            if n_der > 1:
                llaves_multiples += 1
                if n_der > peor[1]:
                    peor = (k, n_der)

    filas_pre = izq.n_records
    delta = filas_post - filas_pre
    factor = (filas_post / filas_pre) if filas_pre else 0
    hay_fanout = llaves_multiples > 0

    lado_izq = f"{izq.table_name}.[{'+'.join(campos_izq)}]"
    lado_der = f"{der.table_name}.[{'+'.join(campos_der)}]"
    peor_txt = Qvd.key_texto(peor[0]) if peor[0] else None

    payload = {
        "izquierda": lado_izq,
        "derecha": lado_der,
        "llave_compuesta": len(campos_izq) > 1,
        "fan_out": hay_fanout,
        "filas_antes": filas_pre, "filas_despues": filas_post,
        "filas_agregadas": delta, "factor": round(factor, 4),
        "llaves_izq_distintas": len(izq_keys),
        "llaves_der_con_multiples_filas": llaves_multiples,
        "peor_llave": {"valor": peor_txt, "filas": peor[1]} if hay_fanout else None,
        "filas_izq_sin_match": sin_match,
        "nulos_izq": izq_nulls,
    }
    veredicto = "FAN-OUT" if hay_fanout else "SIN FAN-OUT"
    lines = [
        f"{veredicto}  ·  {lado_izq} JOIN {lado_der}",
        f"filas: {fmt(filas_pre)} -> {fmt(filas_post)} "
        f"({'+' if delta > 0 else ''}{fmt(delta)} · x{factor:.3f})",
        f"llaves izq distintas: {fmt(len(izq_keys))} · nulas: {fmt(izq_nulls)}",
    ]
    if hay_fanout:
        lines.append(
            f"llaves de la derecha con mas de una fila: {fmt(llaves_multiples)} "
            f"· peor: '{peor_txt}' con {fmt(peor[1])}"
        )
    if sin_match:
        lines.append(
            f"filas izq sin match en la derecha: {fmt(sin_match)} "
            f"({sin_match * 100 / filas_pre:.1f}% de la tabla)"
        )
    else:
        lines.append("todas las filas de la izquierda encuentran match")
    emit(payload, lines, args.json)


def cmd_values(args):
    q = Qvd(args.qvd)
    f = q.field(args.campo)
    if args.contar:
        counts = Counter()
        nulls = 0
        for (idx,) in q.indices([f.name]):
            if idx < 0:
                nulls += 1
            else:
                counts[idx] += 1
        filas = [
            {"valor": f.symbols[i].display(), "filas": c}
            for i, c in counts.most_common(args.limit)
        ]
        payload = {"tabla": q.table_name, "campo": f.name,
                   "distintos": f.n_symbols, "nulos": nulls, "valores": filas}
        lines = [f"{q.table_name}.{f.name}  ·  {fmt(f.n_symbols)} distintos · {fmt(nulls)} nulos"]
        lines += [f"  {v['valor']:<40} {fmt(v['filas']):>10}" for v in filas]
        if f.n_symbols > args.limit:
            lines.append(f"  ... {fmt(f.n_symbols - args.limit)} valores mas")
    else:
        vals = [s.display() for s in f.symbols[: args.limit]]
        payload = {"tabla": q.table_name, "campo": f.name,
                   "distintos": f.n_symbols, "tags": f.tags, "muestra": vals}
        lines = [
            f"{q.table_name}.{f.name}  ·  {fmt(f.n_symbols)} distintos"
            f"{'  ·  tags: ' + ', '.join(f.tags) if f.tags else ''}",
            "  " + " | ".join(vals),
        ]
        if f.n_symbols > args.limit:
            lines.append(f"  ... {fmt(f.n_symbols - args.limit)} valores mas")
    emit(payload, lines, args.json)


def cmd_agg(args):
    q = Qvd(args.qvd)
    grupos = [g.strip() for g in args.group_by.split(",")] if args.group_by else []
    campos = list(grupos)
    i_sum = None
    if args.sum:
        i_sum = len(campos)
        campos.append(args.sum)
    w_campo, w_vals = parse_where(getattr(args, "where", None))
    i_where = None
    if w_campo:
        i_where = len(campos)
        campos.append(w_campo)
    fields = [q.field(c) for c in campos]

    acum = defaultdict(lambda: [0, 0.0])  # clave -> [filas, suma]
    sin_numero = 0
    descartadas = 0
    for row in q.indices(campos):
        if i_where is not None:
            fw = fields[i_where]
            iw = row[i_where]
            vw = fw.symbols[iw].display() if 0 <= iw < len(fw.symbols) else None
            if vw not in w_vals:
                descartadas += 1
                continue
        clave = []
        for f, idx in zip(fields[: len(grupos)], row[: len(grupos)]):
            clave.append(f.symbols[idx].display() if 0 <= idx < len(f.symbols) else "<NULL>")
        clave = tuple(clave)
        acum[clave][0] += 1
        if i_sum is not None:
            idx = row[i_sum]
            f = fields[i_sum]
            s = f.symbols[idx] if 0 <= idx < len(f.symbols) else None
            v = s.numeric() if s is not None else None
            if v is None:
                sin_numero += 1
            else:
                acum[clave][1] += v

    filas = sorted(acum.items(), key=lambda kv: -(kv[1][1] if args.sum else kv[1][0]))
    total_filas = sum(v[0] for v in acum.values())
    total_suma = sum(v[1] for v in acum.values())

    payload = {
        "tabla": q.table_name, "group_by": grupos, "sum": args.sum,
        "grupos": len(acum), "total_filas": total_filas,
        "total_suma": total_suma if args.sum else None,
        "sin_valor_numerico": sin_numero,
        "detalle": [
            {"clave": list(k), "filas": v[0], "suma": v[1] if args.sum else None}
            for k, v in filas[: args.limit]
        ],
    }
    cab = " · ".join(grupos) if grupos else "(total)"
    filtro = f"  ·  filtro {w_campo} en {{{', '.join(sorted(w_vals))}}}" if w_campo else ""
    lines = [f"{q.table_name}  ·  agrupado por {cab}{filtro}  ·  {fmt(len(acum))} grupos"]
    if w_campo:
        lines.append(
            f"  filas que pasan el filtro: {fmt(total_filas)} "
            f"(descartadas {fmt(descartadas)} de {fmt(q.n_records)})"
        )
    for k, v in filas[: args.limit]:
        etiqueta = " | ".join(k) if k else "(total)"
        if args.sum:
            lines.append(f"  {etiqueta:<44} {fmt(v[0]):>9} filas  {fmt(v[1]):>16}")
        else:
            lines.append(f"  {etiqueta:<44} {fmt(v[0]):>9} filas")
    if len(acum) > args.limit:
        lines.append(f"  ... {fmt(len(acum) - args.limit)} grupos mas")
    if args.sum:
        lines.append(f"TOTAL  {fmt(total_filas)} filas  ·  suma {fmt(total_suma)}")
        if sin_numero:
            lines.append(f"  ojo: {fmt(sin_numero)} filas sin valor numerico en '{args.sum}'")
    emit(payload, lines, args.json)


# -- cli -------------------------------------------------------------------

def main(argv=None):
    preparar_salida()
    p = argparse.ArgumentParser(
        prog="qvd.py",
        description="Lee un QVD para verificar supuestos contra el dato real (solo lectura).",
    )
    p.add_argument("--json", action="store_true", help="salida en JSON")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("info", help="tabla, registros, campos, fecha de creacion")
    s.add_argument("qvd")
    s.set_defaults(func=cmd_info)

    s = sub.add_parser("fields", help="campos con cardinalidad y nulos")
    s.add_argument("qvd")
    s.add_argument("--no-nulls", action="store_true",
                   help="no contar nulos (evita recorrer la record section)")
    s.set_defaults(func=cmd_fields)

    s = sub.add_parser("unique", help="es unica esta llave")
    s.add_argument("qvd")
    s.add_argument("campo")
    s.add_argument("--where", help="filtro CAMPO=val1,val2,... para replicar el Where del script")
    s.set_defaults(func=cmd_unique)

    s = sub.add_parser("join-check", help="este JOIN hace fan-out")
    s.add_argument("izq")
    s.add_argument("campo_izq", help="campo, o varios separados por coma si la llave es compuesta")
    s.add_argument("der")
    s.add_argument("campo_der", help="idem, en el mismo orden que la llave izquierda")
    s.set_defaults(func=cmd_join_check)

    s = sub.add_parser("values", help="muestra de valores de un campo")
    s.add_argument("qvd")
    s.add_argument("campo")
    s.add_argument("--limit", type=int, default=20)
    s.add_argument("--contar", action="store_true", help="contar filas por valor")
    s.set_defaults(func=cmd_values)

    s = sub.add_parser("agg", help="agregacion para medir impacto en cifras")
    s.add_argument("qvd")
    s.add_argument("--group-by", default="", help="campos separados por coma")
    s.add_argument("--sum", help="campo a sumar")
    s.add_argument("--limit", type=int, default=20)
    s.add_argument("--where", help="filtro CAMPO=val1,val2,... para replicar el Where del script")
    s.set_defaults(func=cmd_agg)

    args = p.parse_args(argv)
    try:
        args.func(args)
    except QvdError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except FileNotFoundError as e:
        print(f"error: no se encuentra el archivo: {e.filename}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
