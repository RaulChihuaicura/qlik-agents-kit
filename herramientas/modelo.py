"""Modelo de datos de una app Qlik Sense: proyección por lista blanca e inferencia de tipo.

`proyectar_tablas` copia solo seis rutas de la respuesta de GetTablesAndKeys; cualquier
otra clave (qSample, qValue, qText, qComment...) nunca llega al inventario.
"""
from itertools import combinations


def _textos(valores) -> list:
    """Solo los elementos de tipo str; un dict u otro tipo se descarta."""
    return [v for v in (valores or []) if isinstance(v, str)]


def proyectar_tablas(respuesta: dict) -> dict:
    """Respuesta de GetTablesAndKeys -> forma `modelo_datos` (sin `tipo_inferido`).

    La lista blanca es por clave y por tipo: nombres y elementos de llaves solo si son str,
    n_filas solo si es int (no bool).
    """
    if "qtr" not in respuesta:
        raise ValueError("La respuesta de GetTablesAndKeys no trae 'qtr'.")
    tablas = []
    for tabla in respuesta["qtr"] or []:
        nombre = tabla.get("qName")
        if not isinstance(nombre, str):
            continue
        n_filas = tabla.get("qNoOfRows")
        if isinstance(n_filas, bool) or not isinstance(n_filas, int):
            n_filas = None
        tablas.append({
            "nombre": nombre,
            "campos": _textos(c.get("qName") if isinstance(c, dict) else None
                              for c in (tabla.get("qFields") or [])),
            "n_filas": n_filas,
            "sintetica": tabla.get("qIsSynthetic") is True,
        })
    llaves = [
        {"campos": _textos(llave.get("qKeyFields")), "tablas": _textos(llave.get("qTables"))}
        for llave in respuesta.get("qk") or []
    ]
    return {"tablas": tablas, "llaves": llaves, "origen": "motor"}


def inferir_tipo(modelo: dict | None) -> str:
    """Clasifica el modelo según las llaves que unen tablas de a pares.

    Una llave con 2 o más campos entre las mismas tablas es una llave sintética (con
    qSyntheticMode False el motor no lista las tablas $Syn), así que cuenta como mixto.
    """
    if not modelo or not modelo.get("tablas"):
        return "sin dato"
    tablas = modelo["tablas"]
    if any(t.get("sintetica") for t in tablas):
        return "mixto"
    if any(len(llave.get("campos") or []) >= 2 for llave in (modelo.get("llaves") or [])):
        return "mixto"
    if len(tablas) == 1:
        return "tabla única"

    nombres = [t["nombre"] for t in tablas]
    llaves = modelo.get("llaves") or []
    aristas = set()
    for llave in llaves:
        for a, b in combinations(sorted(set(llave.get("tablas") or [])), 2):
            aristas.add((a, b))
    vecinos = {n: set() for n in nombres}
    for a, b in aristas:
        if a in vecinos and b in vecinos:
            vecinos[a].add(b)
            vecinos[b].add(a)

    en_llaves = {c for llave in llaves for c in (llave.get("campos") or [])}
    for t in tablas:
        campos = t.get("campos")
        if campos and all(c in en_llaves for c in campos) and len(vecinos[t["nombre"]]) >= 2:
            return "vínculo"

    if len(tablas) == 2 and len(aristas) == 1:
        return "estrella"
    centros = [n for n in nombres if len(vecinos[n]) >= 2]
    if len(centros) == 1 and all(vecinos[n] == {centros[0]} for n in nombres if n != centros[0]):
        return "estrella"

    if len(aristas) == len(nombres) - 1 and _conexo(nombres, vecinos):
        return "copo"
    return "mixto"


def _conexo(nombres, vecinos) -> bool:
    vistos, pila = set(), [nombres[0]]
    while pila:
        n = pila.pop()
        if n not in vistos:
            vistos.add(n)
            pila.extend(vecinos[n] - vistos)
    return len(vistos) == len(nombres)
