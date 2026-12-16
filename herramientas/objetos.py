"""Resolución de objetos por hoja y contenedor.

Un contenedor apunta a sus hijos por un id interno (`containerChildId` o `childRefId`),
no por qId. Este módulo arma ese índice y recorre cada hoja siguiendo las celdas y los
hijos de cada contenedor, cortando los ciclos con un conjunto de visitados.

Forma de un objeto, igual que en la extracción: {"id": qId, "tipo": qType, "propiedades": qProp}.
"""
from collections import defaultdict

TIPOS_NO_VISUALES = ("sheet", "measure", "dimension", "appprops", "LoadModel", "listbox",
                     "masterobject", "story", "slide", "slideitem")


def es_tipo_excluido(tipo: str) -> bool:
    """Un marcador guarda selecciones y una instantánea (snapshot, embeddedsnapshot o cualquier
    variante futura) guarda datos: los dos traen valores, así que sus propiedades no se piden."""
    t = tipo.lower()
    return t == "bookmark" or "snapshot" in t


def hijos(props):
    """Ids de los objetos que cuelga un contenedor, con su condición de visibilidad si la hay."""
    out = []
    for o in props.get("objects", []) or []:          # sn-layout-container
        cond = ((o.get("condition") or {}).get("qValueExpression") or {}).get("qExpr")
        out.append((o.get("childRefId"), o.get("label"), cond))
    for o in props.get("children", []) or []:         # sn-tabbed-container / container
        if isinstance(o, dict):
            ref = o.get("childRefId") or o.get("refId")
            cond = (o.get("condition") or {}).get("qStringExpression", {}).get("qExpr") if isinstance(o.get("condition"), dict) else o.get("condition")
            out.append((ref, o.get("label"), cond or None))
    return [h for h in out if h[0]]


def _indice_por_ref(objetos):
    """Id interno de contenedor -> qIds de los objetos que lo declaran."""
    por_ref = defaultdict(list)
    for o in objetos:
        valores = {o["propiedades"].get(k) for k in ("containerChildId", "childRefId")}
        for valor in sorted(v for v in valores if v):   # el mismo valor en ambas claves cuenta una vez
            por_ref[valor].append(o["id"])
    return por_ref


def _candidatos(ref, por_id, por_ref):
    """Un ref que es un qId de la app se resuelve a sí mismo; si no, por el índice interno."""
    return [ref] if ref in por_id else por_ref.get(ref, [])


def _rank(valor):
    """El rank como número; uno que no lo es se ordena al final."""
    try:
        return (0, float(valor or 0))
    except (TypeError, ValueError):
        return (1, 0.0)


def _recorrer(objetos):
    """Recorre todas las hojas. Devuelve ({hoja: [objetos en orden]}, conjunto de qIds visitados)."""
    por_id = {o["id"]: o for o in objetos}
    por_ref = _indice_por_ref(objetos)
    hojas = sorted((o for o in objetos if o["tipo"] == "sheet"),
                   key=lambda o: _rank(o["propiedades"].get("rank")))
    visitados = set()
    resultado = {}

    def visitar(oid, acumulado):
        o = por_id.get(oid)
        if o is None or oid in visitados:
            return
        visitados.add(oid)
        acumulado.append(o)
        for ref, _etiqueta, _cond in hijos(o["propiedades"]):
            for c in _candidatos(ref, por_id, por_ref):
                visitar(c, acumulado)

    for h in hojas:
        lista = []
        celdas = h["propiedades"].get("cells", []) or []
        for c in sorted(celdas, key=lambda c: (c.get("row", 0), c.get("col", 0))):
            visitar(c["name"], lista)
        resultado[h["id"]] = lista
    return resultado, visitados


def objetos_por_hoja(objetos):
    """{id de la hoja: objetos en orden de celda, con los hijos de cada contenedor a continuación}."""
    return _recorrer(objetos)[0]


def huerfanos(objetos):
    """Objetos que ninguna hoja ni contenedor alcanza, sin contar los tipos no visuales."""
    visitados = _recorrer(objetos)[1]
    return [o for o in objetos
            if o["id"] not in visitados and o["tipo"] not in TIPOS_NO_VISUALES
            and not es_tipo_excluido(o["tipo"])]


def ids_ambiguos(objetos):
    """qIds de los objetos que son uno de 2 o más candidatos para una misma referencia de contenedor.

    Pasa cuando 2 o más objetos declaran el mismo id interno: la extracción no dice cuál muestra
    el contenedor. Se evalúa sobre todos los objetos, no solo los alcanzables desde una hoja.
    """
    por_id = {o["id"]: o for o in objetos}
    por_ref = _indice_por_ref(objetos)
    ambiguos = set()
    for o in objetos:
        for ref, _etiqueta, _cond in hijos(o["propiedades"]):
            candidatos = _candidatos(ref, por_id, por_ref)
            if len(candidatos) > 1:
                ambiguos.update(candidatos)
    return sorted(ambiguos)
