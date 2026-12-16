"""Genera el catálogo de una app desde `extraccion.json`: `script.qvs`, `catalogo-medidas.md`,
`catalogo-por-hoja.md`, `modelo-datos.md` y `linaje.md`.

Solo lee el inventario del esquema común; no se conecta a Qlik. El formato (limpiar, norm,
bloque, celda y las secciones de medidas y hojas) viene del generador del proyecto 007.
Uso:  python -m herramientas.generar_catalogo <carpeta del modelo>
"""
import argparse
import io
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from herramientas.consola import preparar_salida
from herramientas.cruzar_campos import cruzar
from herramientas.esquema import EsquemaDesconocido, exigir_version
from herramientas.objetos import huerfanos, hijos, ids_ambiguos, objetos_por_hoja

NOMBRE_SCRIPT = "script.qvs"
NOMBRE_MEDIDAS = "catalogo-medidas.md"
NOMBRE_HOJAS = "catalogo-por-hoja.md"
NOMBRE_MODELO = "modelo-datos.md"
NOMBRE_LINAJE = "linaje.md"
RAZON_DEFECTO = "no extraído"


def limpiar(expr):
    return (expr or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def norm(expr):
    return re.sub(r"\s+", "", limpiar(expr).lstrip("=")).lower()


def texto(valor):
    """Un título de Qlik puede ser texto o {'qStringExpression': {'qExpr': ...}}."""
    if isinstance(valor, dict):
        return limpiar((valor.get("qStringExpression") or {}).get("qExpr", ""))
    return limpiar(valor or "")


def linea(valor):
    """Texto de la app para un encabezado o una fila de tabla: una línea, sin `|` ni acentos graves."""
    partes = limpiar(valor if isinstance(valor, str) else texto(valor)).split("\n")
    return partes[0].strip().replace("|", "/").replace("`", "")


def _rank(o):
    try:
        return float(o["propiedades"].get("rank") or 0)
    except (TypeError, ValueError):
        return 0.0


def bloque(expr):
    cuerpo = limpiar(expr)
    corridas = [len(m) for m in re.findall(r"`+", cuerpo)]
    cerca = "`" * max(3, max(corridas, default=0) + 1)
    return cerca + "qlik\n" + cuerpo + "\n" + cerca


def celda(valor):
    return "`" + limpiar(valor).replace("\n", " ").replace("|", "\\|").replace("`", "'") + "`" if valor else ""


def _nombre_maestro(o):
    return (linea((o["propiedades"].get("qMetaDef") or {}).get("title"))
            or linea(o["propiedades"].get("titulo")) or o["id"])


def _origen(v):
    """Origen de la definición para la tabla de variables. Vacío en una extracción de esquema
    anterior al 3, que no lo registra."""
    origen = v.get("origen_definicion")
    if origen == "sin dato":
        return "sin dato: asignada fuera del texto del script"
    texto = linea(origen) if isinstance(origen, str) else ""
    n = v.get("n_asignaciones")
    if texto and isinstance(n, int) and n > 1:
        return f"{texto} (última de {n} asignaciones)"
    return texto


def _variable(v):
    """Las variables traen qName/qDefinition; las extracciones antiguas, nombre/valor."""
    nombre = v.get("qName", v.get("nombre", ""))
    definicion = v.get("qDefinition", v.get("valor"))
    return nombre, _origen(v), definicion, v.get("qDescription")


def _padres(objetos):
    """qId del hijo -> (qId del contenedor, etiqueta, condición). Solo da contexto de lectura."""
    por_id = {o["id"] for o in objetos}
    por_ref = defaultdict(list)
    for o in objetos:
        for k in ("containerChildId", "childRefId"):
            if o["propiedades"].get(k):
                por_ref[o["propiedades"][k]].append(o["id"])
    padres = {}
    for o in objetos:
        for ref, etiqueta, cond in hijos(o["propiedades"]):
            for c in ([ref] if ref in por_id else por_ref.get(ref, [])):
                padres.setdefault(c, (o["id"], etiqueta, cond))
    return padres


def _fecha_hora(inv):
    return str(inv.get("extraido", "")).replace("T", " ")


def _encabezado(titulo, inv, conteos):
    red = inv.get("redacciones") or {}
    lineas_script = red.get("lineas_script") or []
    return [
        f"# {titulo}",
        "",
        "> Catálogo generado desde `extraccion.json`. No se edita a mano: se vuelve a extraer y se regenera.",
        "",
        f"- Origen: `{inv.get('origen', '')}` ({inv.get('plataforma', '')}), app `{inv.get('app', '')}`",
        f"- Extraído el {_fecha_hora(inv)} con la versión {inv.get('version_extractor', '')} del extractor",
        "",
        "| Cobertura | Cantidad |",
        "|---|---|",
        f"| Hojas | {conteos['hojas']} |",
        f"| Objetos documentados | {conteos['objetos']} |",
        f"| Objetos huérfanos | {conteos['huerfanos']} |",
        f"| Objetos con id ambiguo | {conteos['ambiguos']} |",
        f"| Objetos que no se pudieron leer | {conteos['con_error']} |",
        f"| Medidas maestras | {conteos['medidas']} |",
        f"| Dimensiones maestras | {conteos['dimensiones']} |",
        f"| Variables | {conteos['variables']} |",
        f"| Redacciones | {red.get('total', 0)} valores en total, {len(lineas_script)} líneas del script |",
        "",
    ]


def _sin_dato(razon):
    razon = linea(razon) or RAZON_DEFECTO
    return f"Sin dato: {razon}" + ("" if razon.endswith(".") else ".")


def _razon(inv, clave):
    return (inv.get("sin_dato") or {}).get(clave)


def _o_sin_dato(valor):
    return "sin dato" if valor is None else str(valor)


def _modelo_md(inv, cr, conteos):
    modelo = inv.get("modelo_datos")
    md = _encabezado("Modelo de datos", inv, conteos)
    if modelo is None:
        md += [_sin_dato(_razon(inv, "modelo_datos")), ""]
    else:
        md += [f"Tipo inferido: {linea(modelo.get('tipo_inferido'))}. "
               "Lo confirma una persona en la ficha (tipo_modelo_confirmado_por).", "",
               "## Tablas", "", "| Tabla | Filas | Campos | Sintética |", "|---|---|---|---|"]
        for t in modelo.get("tablas") or []:
            n_campos = None if t.get("campos") is None else len(t["campos"])
            md.append(f"| {celda(t.get('nombre'))} | {_o_sin_dato(t.get('n_filas'))} | "
                      f"{_o_sin_dato(n_campos)} | {'sí' if t.get('sintetica') else 'no'} |")
        md += ["", "## Llaves", ""]
        llaves = modelo.get("llaves")
        if llaves is None:
            md += [_sin_dato(f"el origen del modelo ({modelo.get('origen')}) no trae llaves"), ""]
        elif not llaves:
            md += ["Ninguna.", ""]
        else:
            md += ["| Campos | Tablas |", "|---|---|"]
            for k in llaves:
                md.append("| " + ", ".join(celda(c) for c in k.get("campos") or []) + " | "
                          + ", ".join(celda(t) for t in k.get("tablas") or []) + " |")
            md.append("")
    md += ["## Campos sin uso en el front", ""]
    if not cr["aplica"]:
        md += [_sin_dato(cr["razon"]), ""]
    elif cr["campos_sin_uso"]:
        md += [f"- {celda(c)}" for c in cr["campos_sin_uso"]] + [""]
    else:
        md += ["Ninguno.", ""]
    md += ["## Expresiones que nombran campos inexistentes", ""]
    if not cr["aplica"]:
        md += [_sin_dato(cr["razon"]), ""]
    elif cr["referencias_inexistentes"]:
        md += ["| Nombre | Dónde |", "|---|---|"]
        md += [f"| {celda(r['nombre'])} | " + ", ".join(celda(d) for d in r["donde"]) + " |"
               for r in cr["referencias_inexistentes"]] + [""]
    else:
        md += ["Ninguna.", ""]
    return "\n".join(md)


def _linaje_md(inv, conteos):
    linaje = inv.get("linaje")
    conexiones = inv.get("conexiones")
    md = _encabezado("Linaje", inv, conteos)
    md += ["## Lee", ""]
    if linaje is None:
        md += [_sin_dato(_razon(inv, "linaje")), "", "## Escribe", "", _sin_dato(_razon(inv, "linaje")), ""]
    else:
        por_tipo = defaultdict(list)
        for f in linaje.get("lee") or []:
            por_tipo[linea(f.get("tipo"))].append(f.get("fuente"))
        for tipo in sorted(por_tipo):
            md += [f"### {tipo}", ""] + [f"- {celda(f)}" for f in por_tipo[tipo]] + [""]
        if not por_tipo:
            md += ["Ninguna.", ""]
        internas = linaje.get("internas") or {}
        md += [f"Lecturas internas, que no salen del script: {internas.get('resident', 0)} RESIDENT y "
               f"{internas.get('inline', 0)} INLINE.", ""]
        origen = linaje.get("origen") or {}
        if origen:
            md += [f"Origen del dato: lecturas desde {linea(origen.get('lee'))}, "
                   f"escrituras desde {linea(origen.get('escribe'))}.", ""]
        md += ["## Escribe", ""]
        if linaje.get("escribe"):
            md += ["| Tabla | Destino |", "|---|---|"]
            md += [f"| {celda(e.get('tabla'))} | {celda(e.get('destino'))} |" for e in linaje["escribe"]]
            md.append("")
        else:
            md += ["Ninguna.", ""]
    md += ["## Conexiones en uso", ""]
    if conexiones is None:
        md += [_sin_dato(_razon(inv, "conexiones")), ""]
    elif not conexiones:
        md += ["Ninguna.", ""]
    else:
        md += ["| Conexión | Tipo | Ruta real |", "|---|---|---|"]
        md += [f"| {celda(c.get('nombre'))} | {linea(c.get('tipo'))} | {celda(c.get('ruta_real'))} |"
               for c in conexiones]
        md.append("")
    return "\n".join(md)


def _es_list_box(tipo):
    return re.sub(r"\s+", "", tipo or "").lower() == "listbox"


def _describir_qlikview(o):
    p = o["propiedades"]
    titulo = linea(p.get("titulo"))
    cuerpo = []
    if _es_list_box(o["tipo"]) and p.get("campo"):
        cuerpo.append(f"- Campo: {celda(p['campo'])}")
    for e in p.get("expresiones") or []:
        etiqueta = linea(e.get("etiqueta")) or "(sin etiqueta)"
        cuerpo.append(f"- Expresión «{etiqueta[:80]}»:\n\n" + bloque(e.get("definicion")))
    cab = f"### {linea(o['tipo'])} · `{linea(o['id'])}`" + (f" · {titulo[:90]}" if titulo else "")
    return [cab, ""] + (cuerpo or ["- Sin expresiones."]) + [""]


def generar(inv, carpeta):
    exigir_version(inv)
    carpeta = Path(carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)

    objetos = inv["objetos"]
    errores = inv.get("errores") or []
    aplica = inv.get("medidas_maestras_aplica", True)
    medidas = sorted((o for o in objetos if o["tipo"] == "measure"),
                     key=lambda o: _nombre_maestro(o).lower())
    dims = sorted((o for o in objetos if o["tipo"] == "dimension"),
                  key=lambda o: _nombre_maestro(o).lower())
    nombre_lib = {o["id"]: _nombre_maestro(o) for o in medidas + dims}
    expr_maestra = {}
    for o in medidas:
        expr_maestra.setdefault(norm((o["propiedades"].get("qMeasure") or {}).get("qDef")), nombre_lib[o["id"]])

    qlikview = inv.get("plataforma") == "qlikview"
    if qlikview:
        # QlikView no tiene celdas ni contenedores: cada hoja lista sus objetos en `hijos`.
        por_id = {o["id"]: o for o in objetos if o["tipo"] != "sheet"}
        por_hoja = {o["id"]: [por_id[i] for i in o["propiedades"].get("hijos") or [] if i in por_id]
                    for o in objetos if o["tipo"] == "sheet"}
        colgados = {x["id"] for lista in por_hoja.values() for x in lista}
        sueltos = [o for o in por_id.values() if o["id"] not in colgados]
        ambiguos = set()
        padres = {}
    else:
        por_hoja = objetos_por_hoja(objetos)
        sueltos = huerfanos(objetos)
        ambiguos = set(ids_ambiguos(objetos))
        padres = _padres(objetos)
    hojas = sorted((o for o in objetos if o["tipo"] == "sheet"),
                   key=_rank)
    conteos = {
        "medidas": len(medidas),
        "dimensiones": len(dims),
        "variables": len(inv.get("variables") or []),
        "hojas": len(hojas),
        "objetos": sum(len(v) for v in por_hoja.values()),
        "huerfanos": len(sueltos),
        "ambiguos": len(ambiguos),
        "con_error": len(errores),
    }

    usos = defaultdict(set)   # medida maestra -> hojas donde un objeto la usa

    def nivel(oid):
        n, vistos = 3, set()
        while oid in padres and oid not in vistos:
            vistos.add(oid)
            oid = padres[oid][0]
            n += 1
        return min(n, 6)

    def describir(o, hoja):
        if qlikview:
            return _describir_qlikview(o)
        oid, p = o["id"], o["propiedades"]
        titulo = linea(p.get("title")) or linea((p.get("qMetaDef") or {}).get("title"))
        cab = "#" * nivel(oid) + f" {linea(o['tipo'])} · `{linea(oid)}`" + (f" · {titulo[:90]}" if titulo else "")
        cuerpo = []
        if oid in padres:
            padre, etiqueta, cond = padres[oid]
            cuerpo.append(f"- Dentro de `{padre}`" + (f", pestaña «{linea(etiqueta)}»" if etiqueta else "")
                          + (f", visible si {celda(cond)}" if cond else ""))
        if oid in ambiguos:
            cuerpo.append("- **Ambiguo:** otro objeto declara el mismo id interno y la extracción no dice cuál "
                          "muestra el contenedor; se documentan todos.")
        hc = p.get("qHyperCubeDef") or {}
        for dm in hc.get("qDimensions", []) or []:
            if dm.get("qLibraryId"):
                cuerpo.append(f"- Dimensión maestra: **{nombre_lib.get(dm['qLibraryId'], dm['qLibraryId'])}**")
            else:
                for c in (dm.get("qDef") or {}).get("qFieldDefs") or []:
                    if limpiar(c).startswith("="):
                        cuerpo.append("- Dimensión calculada:\n\n" + bloque(c))
                    else:
                        cuerpo.append(f"- Dimensión: `{limpiar(c)}`")
        for ms in hc.get("qMeasures", []) or []:
            if ms.get("qLibraryId"):
                nombre = nombre_lib.get(ms["qLibraryId"], ms["qLibraryId"])
                usos[nombre].add(hoja)
                cuerpo.append(f"- Medida maestra: **{nombre}**")
                continue
            q = ms.get("qDef") or {}
            etiqueta = linea(q.get("qLabel")) or linea(q.get("qLabelExpression")) or "(sin etiqueta)"
            igual = expr_maestra.get(norm(q.get("qDef"))) if aplica else None
            marca = f" = medida maestra {igual}" if igual else ""
            cuerpo.append(f"- Medida «{etiqueta[:80]}»{marca}:\n\n" + bloque(q.get("qDef")))
        lo = (p.get("qListObjectDef") or {}).get("qDef") or {}
        for c in lo.get("qFieldDefs") or []:
            cuerpo.append(f"- Campo de lista: `{limpiar(c)}`")
        for a in p.get("actions", []) or []:
            if isinstance(a, dict) and a.get("actionType"):
                partes = [a.get("actionType")] + [f"{k}={a[k]}" for k in ("variable", "field", "value") if a.get(k)]
                cuerpo.append("- Acción: `" + " · ".join(str(x) for x in partes).replace("`", "'") + "`")
        return [cab, ""] + (cuerpo or ["- Sin dimensiones ni medidas."]) + [""]

    # --- catalogo-por-hoja.md ---------------------------------------------------------
    lineas = _encabezado("Catálogo por hoja", inv, conteos)
    indice = ["| Hoja | Objetos en la hoja | Objetos documentados (con contenedores) |", "|---|---|---|"]
    cuerpo_hojas = []
    for h in hojas:
        nombre = _nombre_maestro(h)
        celdas = (h["propiedades"].get("hijos") if qlikview else h["propiedades"].get("cells", [])) or []
        cuerpo_hojas += [f"## {nombre}", ""]
        for o in por_hoja.get(h["id"], []):
            cuerpo_hojas += describir(o, nombre)
        indice.append(f"| {nombre} | {len(celdas)} | {len(por_hoja.get(h['id'], []))} |")
    lineas += indice + [""] + cuerpo_hojas
    lineas += ["## Objetos que no se ven desde ninguna hoja", ""]
    if sueltos:
        lineas += ["Están en la app pero ninguna hoja ni contenedor los referencia: suelen ser restos de copias "
                   "de objetos. Se documentan por si alguna expresión sirve.", ""]
        for o in sueltos:
            lineas += describir(o, "(sin hoja)")
    else:
        lineas += ["Ninguno.", ""]
    lineas += ["## Objetos que no se pudieron leer", ""]
    if errores:
        for e in errores:
            lineas.append(f"- {linea(e.get('tipo')) or '(tipo desconocido)'} · `{linea(e.get('id'))}`")
        lineas.append("")
    else:
        lineas += ["Ninguno.", ""]
    hojas_md = "\n".join(lineas)

    # --- catalogo-medidas.md ----------------------------------------------------------
    md = _encabezado("Catálogo de medidas, dimensiones y variables", inv, conteos)
    md += ["## Medidas maestras", ""]
    if not aplica:
        md += ["No aplica en QlikView: la plataforma no tiene medidas ni dimensiones maestras.", ""]
    else:
        for o in medidas:
            q = o["propiedades"].get("qMeasure") or {}
            n = nombre_lib[o["id"]]
            desc = linea((o["propiedades"].get("qMetaDef") or {}).get("description"))
            md += [f"#### {n}", ""]
            if desc:
                md += [f"{desc}.", ""]
            meta = []
            etiqueta = texto(q.get("qLabelExpression"))
            fmt = (q.get("qNumFormat") or {}).get("qFmt")
            if etiqueta:
                meta.append(f"etiqueta {celda(etiqueta)}")
            if fmt:
                meta.append(f"formato `{fmt}`")
            uso = sorted(usos.get(n, []))
            meta.append("usada como maestra en " + (", ".join(uso) if uso else "ninguna hoja (solo dentro de otras expresiones o sin uso)"))
            md += ["- " + " · ".join(meta), "", bloque(q.get("qDef")), ""]
        md += ["## Dimensiones maestras", ""]
        for o in dims:
            q = o["propiedades"].get("qDim") or {}
            md.append(f"- **{nombre_lib[o['id']]}** (`{q.get('qGrouping')}`): "
                      + ", ".join(celda(f) for f in q.get("qFieldDefs") or []))
        md.append("")
    md += ["## Variables", "", "| Variable | Origen | Definición | Descripción |",
           "|---|---|---|---|"]
    for nombre, origen, definicion, desc in sorted(
            (_variable(v) for v in inv.get("variables") or []), key=lambda t: t[0].lower()):
        md.append(f"| `{linea(nombre)}` | {origen} | {celda(definicion)} | {linea(desc)} |")
    md.append("")
    medidas_md = "\n".join(md)

    # --- modelo-datos.md y linaje.md ----------------------------------------------------
    cr = cruzar(inv)
    modelo = inv.get("modelo_datos")
    linaje = inv.get("linaje")
    tablas = None if modelo is None else modelo.get("tablas") or []
    n_campos = None
    if tablas is not None and all(t.get("campos") is not None for t in tablas):
        n_campos = sum(len(t["campos"]) for t in tablas)
    llaves = None if modelo is None or modelo.get("llaves") is None else len(modelo["llaves"])
    resumen = {
        "tablas": None if tablas is None else len(tablas),
        "campos": n_campos,
        "llaves": llaves,
        "fuentes": None if linaje is None else len(linaje.get("lee") or []),
        "destinos": None if linaje is None else len(linaje.get("escribe") or []),
        "campos_sin_uso": len(cr["campos_sin_uso"]) if cr["aplica"] else None,
        "referencias_inexistentes": len(cr["referencias_inexistentes"]) if cr["aplica"] else None,
    }
    modelo_md = _modelo_md(inv, cr, conteos)
    linaje_md = _linaje_md(inv, conteos)

    # --- escritura ----------------------------------------------------------------------
    script = (inv.get("script") or "").replace("\r\n", "\n").replace("\r", "\n")
    for nombre, contenido in ((NOMBRE_SCRIPT, script), (NOMBRE_MEDIDAS, medidas_md), (NOMBRE_HOJAS, hojas_md),
                              (NOMBRE_MODELO, modelo_md), (NOMBRE_LINAJE, linaje_md)):
        with io.open(carpeta / nombre, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(contenido if nombre == NOMBRE_SCRIPT else contenido.rstrip() + "\n")
    return {**conteos, **resumen}


def main(argv=None):
    preparar_salida()
    parser = argparse.ArgumentParser(description="Genera el catálogo desde extraccion.json")
    parser.add_argument("carpeta", type=Path, help="Carpeta del modelo, con extraccion.json")
    args = parser.parse_args(argv)
    ruta = args.carpeta / "extraccion.json"
    if not ruta.exists():
        print(f"No encuentro {ruta}. Extrae la app primero.", file=sys.stderr)
        return 1
    try:
        with io.open(ruta, encoding="utf-8") as fh:
            inv = json.load(fh)
        conteos = generar(inv, args.carpeta)
    except EsquemaDesconocido as error:
        print(str(error), file=sys.stderr)
        return 1
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"{ruta} está dañado o no tiene la forma esperada ({type(error).__name__}). "
              "Vuelve a extraer la app.", file=sys.stderr)
        return 1
    print("Catálogo escrito en", args.carpeta)
    print(" · ".join(f"{k} {v}" for k, v in conteos.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
