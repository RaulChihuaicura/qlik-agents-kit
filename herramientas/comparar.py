"""Compara dos extracciones de la misma app: script, variables, medidas maestras y objetos.

Se usa en el ciclo de cambio: al publicar un cambio, el diff entre la extracción de antes y la
de después va en el PR. Solo lee los dos `extraccion.json`; no se conecta a Qlik.
Uso:  python -m herramientas.comparar <antes.json> <despues.json> [-o salida.md]
"""
import argparse
import difflib
import io
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from herramientas.consola import preparar_salida
from herramientas.esquema import VERSION_ESQUEMA, EsquemaDesconocido, exigir_version
from herramientas.generar_catalogo import celda, linea

CLAVES_IGNORADAS = frozenset({"qMeta", "modifiedDate", "createdDate"})


def _normalizar(valor):
    """Copia del árbol sin las claves que cambian con solo guardar la app, a cualquier profundidad."""
    if isinstance(valor, dict):
        return {k: _normalizar(v) for k, v in valor.items() if k not in CLAVES_IGNORADAS}
    if isinstance(valor, list):
        return [_normalizar(v) for v in valor]
    return valor


def _lf(texto):
    return (texto or "").replace("\r\n", "\n").replace("\r", "\n")


def _lineas_script(texto):
    return _lf(texto).split("\n") if texto else []


def _variables(lista):
    """nombre -> definición. Las variables de Qlik Sense traen qName/qDefinition."""
    salida = {}
    for v in lista or []:
        nombre = v.get("qName", v.get("nombre", ""))
        salida[nombre] = _lf(v.get("qDefinition", v.get("valor")) or "")
    return salida


def _guarda_resultado_recarga(inv):
    """True si la extracción es de esquema anterior al 3. Sin `version_esquema` se toma la
    actual: `_cargar` siempre la trae, y un inventario armado en memoria es de esta versión."""
    version = inv.get("version_esquema", VERSION_ESQUEMA)
    return isinstance(version, int) and version < 3


def _con_ocurrencia(items, clave):
    """Lista de ((*clave, n), item): n es el número de ocurrencia de esa clave, desde 1."""
    cuenta = defaultdict(int)
    salida = {}
    for item in items:
        k = clave(item)
        cuenta[k] += 1
        salida[k + (cuenta[k],)] = item
    return salida


def _titulo_medida(o):
    meta = (o.get("propiedades") or {}).get("qMetaDef") or {}
    return meta.get("title") or o["id"]


def _dif_mapas(antes, despues):
    agregadas = sorted(k for k in despues if k not in antes)
    eliminadas = sorted(k for k in antes if k not in despues)
    cambiadas = sorted(k for k in antes if k in despues and antes[k] != despues[k])
    return agregadas, eliminadas, cambiadas


SIN_DATO = "sin dato"
SIN_DATO_ANTES = "sin dato en antes"
SIN_DATO_DESPUES = "sin dato en después"
SIN_DATO_LAS_DOS = "sin dato en las dos"


def _sin_dato(falta_antes, falta_despues):
    """Qué lado no trae el dato: el valor de `SIN_DATO_*` que corresponde, o None si trae los dos."""
    if falta_antes and falta_despues:
        return SIN_DATO_LAS_DOS
    if falta_antes:
        return SIN_DATO_ANTES
    if falta_despues:
        return SIN_DATO_DESPUES
    return None


def _nombre_campo(c):
    return c.get("nombre") if isinstance(c, dict) else c


def _par(antes, despues, clave_a, clave_e):
    return {clave_a: sorted(despues - antes), clave_e: sorted(antes - despues)}


def _modelo(antes, despues):
    ma, md = antes.get("modelo_datos"), despues.get("modelo_datos")
    sd = _sin_dato(ma is None, md is None)
    if sd:
        return {"tablas": sd, "campos": sd}
    ta, td = ma.get("tablas") or [], md.get("tablas") or []
    salida = {"tablas": _par({t["nombre"] for t in ta}, {t["nombre"] for t in td},
                             "agregadas", "eliminadas")}
    sd = _sin_dato(any(t.get("campos") is None for t in ta), any(t.get("campos") is None for t in td))
    if sd:
        salida["campos"] = sd
    else:
        def campos(tablas):
            return {f"{t['nombre']}.{_nombre_campo(c)}" for t in tablas for c in t["campos"]}
        salida["campos"] = _par(campos(ta), campos(td), "agregados", "eliminados")
    return salida


def _linaje(antes, despues):
    la, ld = antes.get("linaje"), despues.get("linaje")
    sd = _sin_dato(la is None, ld is None)
    if sd:
        return {"lee": sd, "escribe": sd}
    return {
        "lee": _par({x["fuente"] for x in la.get("lee") or []},
                    {x["fuente"] for x in ld.get("lee") or []}, "agregadas", "eliminadas"),
        "escribe": _par({x["destino"] for x in la.get("escribe") or []},
                        {x["destino"] for x in ld.get("escribe") or []}, "agregadas", "eliminadas"),
    }


def comparar(antes, despues):
    """Compara dos inventarios con la forma común {script, variables, objetos}."""
    script = list(difflib.unified_diff(
        _lineas_script(antes.get("script")), _lineas_script(despues.get("script")),
        fromfile="antes", tofile="despues", lineterm=""))

    va, vd = _variables(antes.get("variables")), _variables(despues.get("variables"))
    agregadas, eliminadas, cambiadas = _dif_mapas(va, vd)
    # Antes del esquema 3 la definición de una variable de LET era el resultado de la recarga:
    # contra esa extracción no se comparan definiciones, solo nombres.
    sin_definiciones = [lado for lado, inv in (("antes", antes), ("después", despues))
                        if _guarda_resultado_recarga(inv)]
    variables = {
        "agregadas": agregadas,
        "eliminadas": eliminadas,
        "cambiadas": [] if sin_definiciones else [
            {"nombre": n, "antes": va[n], "despues": vd[n]} for n in cambiadas],
        "sin_definiciones": sin_definiciones,
    }

    def maestras(inv):
        objs = [o for o in inv.get("objetos") or [] if o["tipo"] == "measure"]
        return {k: _normalizar(o["propiedades"]) for k, o in
                _con_ocurrencia(objs, lambda o: (_titulo_medida(o),)).items()}

    ma, md = maestras(antes), maestras(despues)
    a, e, c = _dif_mapas(ma, md)
    medidas = {"agregadas": [k[0] for k in a], "eliminadas": [k[0] for k in e],
               "cambiadas": [k[0] for k in c]}

    def resto(inv):
        objs = [o for o in inv.get("objetos") or [] if o["tipo"] != "measure"]
        return {k: _normalizar(o["propiedades"]) for k, o in
                _con_ocurrencia(objs, lambda o: (o["tipo"], o["id"])).items()}

    oa, od = resto(antes), resto(despues)
    a, e, c = _dif_mapas(oa, od)

    def como_dict(k):
        return {"tipo": k[0], "id": k[1], "n": k[2]}

    objetos = {"agregados": [como_dict(k) for k in a], "eliminados": [como_dict(k) for k in e],
               "cambiados": [como_dict(k) for k in c]}
    return {"script": script, "variables": variables, "medidas": medidas, "objetos": objetos,
            "modelo": _modelo(antes, despues), "linaje": _linaje(antes, despues)}


def _cerca(texto):
    corridas = [len(m) for m in re.findall(r"`+", texto)]
    return "`" * max(3, max(corridas, default=0) + 1)


def _lista(titulo, nombres):
    if not nombres:
        return []
    return [f"{titulo} ({len(nombres)}):", ""] + [f"- `{linea(n)}`" for n in nombres] + [""]


def _objeto(o):
    return f"{linea(o['tipo'])} `{linea(o['id'])}`" + (f" (copia {o['n']})" if o["n"] > 1 else "")


def a_markdown(dif):
    md = ["# Cambios entre dos extracciones", "", "## Script", ""]
    if dif["script"]:
        cuerpo = "\n".join(dif["script"])
        cerca = _cerca(cuerpo)
        md += [cerca + "diff", cuerpo, cerca, ""]
    else:
        md += ["Sin cambios.", ""]

    v = dif["variables"]
    md += ["## Variables", ""]
    lados = v.get("sin_definiciones") or []
    if lados:
        sujeto = (f"La extracción de {lados[0]} es de un esquema anterior al 3 y guarda"
                  if len(lados) == 1 else
                  "Las extracciones de antes y de después son de un esquema anterior al 3 y guardan")
        md += [f"Definiciones: no se comparan. {sujeto}, en las variables de LET, el resultado de "
               "la última recarga en lugar de la definición del script. Se comparan solo los "
               "nombres.", ""]
    if not (v["agregadas"] or v["eliminadas"] or v["cambiadas"]):
        md += ["Sin nombres agregados ni eliminados." if lados else "Sin cambios.", ""]
    md += _lista("Agregadas", v["agregadas"]) + _lista("Eliminadas", v["eliminadas"])
    if v["cambiadas"]:
        md += [f"Cambiadas ({len(v['cambiadas'])}):", "",
               "| Variable | Antes | Después |", "|---|---|---|"]
        md += [f"| `{linea(c['nombre'])}` | {celda(c['antes'])} | {celda(c['despues'])} |"
               for c in v["cambiadas"]]
        md.append("")

    m = dif["medidas"]
    md += ["## Medidas maestras", ""]
    if not (m["agregadas"] or m["eliminadas"] or m["cambiadas"]):
        md += ["Sin cambios.", ""]
    md += (_lista("Agregadas", m["agregadas"]) + _lista("Eliminadas", m["eliminadas"])
           + _lista("Cambiadas", m["cambiadas"]))

    o = dif["objetos"]
    md += ["## Objetos", ""]
    if not (o["agregados"] or o["eliminados"] or o["cambiados"]):
        md += ["Sin cambios.", ""]
    for titulo, clave in (("Agregados", "agregados"), ("Eliminados", "eliminados"),
                          ("Cambiados", "cambiados")):
        if o[clave]:
            md += [f"{titulo} ({len(o[clave])}):", ""] + [f"- {_objeto(x)}" for x in o[clave]] + [""]
    md += ["## Modelo de datos", ""]
    md += _seccion_par(dif.get("modelo"), (("Tablas", "tablas", "agregadas", "eliminadas"),
                                           ("Campos", "campos", "agregados", "eliminados")))
    md += ["## Linaje", ""]
    md += _seccion_par(dif.get("linaje"), (("Lecturas", "lee", "agregadas", "eliminadas"),
                                           ("Escrituras", "escribe", "agregadas", "eliminadas")))
    return "\n".join(md).rstrip() + "\n"


def _seccion_par(dif, partes):
    """Líneas Markdown de una sección con sub-claves que pueden valer "sin dato"."""
    if dif is None:
        return ["Sin dato: la comparación no trae esta sección.", ""]
    md, hubo = [], False
    for rotulo, clave, ag, el in partes:
        valor = dif[clave]
        if isinstance(valor, str):
            lado = {SIN_DATO_ANTES: "la extracción de antes no trae",
                    SIN_DATO_DESPUES: "la extracción de después no trae",
                    SIN_DATO_LAS_DOS: "ninguna de las dos extracciones trae"}[valor]
            md += [f"{rotulo}: {valor}. Se compara solo lo que traen las dos: {lado} esta información "
                   "(extracción de esquema 1, o sin campos en QlikView).", ""]
            hubo = True
            continue
        if valor[ag] or valor[el]:
            hubo = True
        md += _lista(f"{rotulo} {ag}", valor[ag]) + _lista(f"{rotulo} {el}", valor[el])
    return md if hubo else ["Sin cambios.", ""]


def _cargar(ruta):
    with io.open(ruta, encoding="utf-8") as fh:
        inv = json.load(fh)
    exigir_version(inv)
    return {"version_esquema": inv["version_esquema"],
            "script": inv["script"], "variables": inv["variables"], "objetos": inv["objetos"],
            "modelo_datos": inv.get("modelo_datos"), "linaje": inv.get("linaje")}


def main(argv=None):
    preparar_salida()
    parser = argparse.ArgumentParser(description="Compara dos extracciones de la misma app")
    parser.add_argument("antes", type=Path, help="extraccion.json anterior")
    parser.add_argument("despues", type=Path, help="extraccion.json nueva")
    parser.add_argument("-o", "--salida", type=Path, help="Archivo Markdown de salida")
    args = parser.parse_args(argv)
    cargados = []
    for ruta in (args.antes, args.despues):
        try:
            cargados.append(_cargar(ruta))
        except EsquemaDesconocido as error:
            print(f"{ruta}: {error}", file=sys.stderr)
            return 1
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            print(f"No pude leer {ruta} ({type(error).__name__}). Revisa que exista y que sea "
                  "una extracción válida; si está dañada, vuelve a extraer la app.", file=sys.stderr)
            return 1
    try:
        md = a_markdown(comparar(*cargados))
    except (KeyError, TypeError, AttributeError) as error:
        print(f"Una extracción no tiene la forma esperada ({type(error).__name__}).", file=sys.stderr)
        return 1
    if args.salida:
        args.salida.parent.mkdir(parents=True, exist_ok=True)
        with io.open(args.salida, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(md)
        print("Comparación escrita en", args.salida)
    else:
        sys.stdout.buffer.write(md.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
