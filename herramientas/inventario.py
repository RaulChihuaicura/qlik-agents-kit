"""Escritura común del inventario: redacción de secciones, escáner y escritura atómica.

Lo usan los dos extractores (Sense y QlikView), así que el criterio de qué se redacta y qué
se rechaza es uno solo.
"""
import json
import os
import re
import tempfile
from pathlib import Path

from herramientas.escanear_credenciales import (CLAVES_SECRETAS, MARCA, _ruta_hijo,
                                                caminos_con_credencial, redactar)
from herramientas.esquema import validar


class CredencialDetectada(Exception):
    """Después de redactar, el escáner todavía encuentra algo que parece una credencial."""


SECCIONES_REDACTADAS = ("script", "variables", "objetos", "propiedades_app", "errores",
                        "modelo_datos", "linaje", "conexiones", "administracion")
# Páginas de datos de un hipercubo o de una lista: son valores, no definición.
CLAVES_DE_DATOS = frozenset({"qDataPages", "qMatrix"})


def sin_datos(nodo):
    """Copia del árbol sin las claves de páginas de datos, a cualquier profundidad."""
    if isinstance(nodo, dict):
        return {k: sin_datos(v) for k, v in nodo.items() if k not in CLAVES_DE_DATOS}
    if isinstance(nodo, list):
        return [sin_datos(v) for v in nodo]
    return nodo


def _escalar_con_valor(nodo) -> bool:
    if isinstance(nodo, bool):
        return False
    if isinstance(nodo, str):
        return bool(nodo) and nodo != MARCA
    return isinstance(nodo, (int, float))


def redactar_arbol(nodo, ruta, rutas, _bajo_secreta=False):
    """Copia del árbol con cada string redactado. Devuelve (copia, total redactado).
    Todo escalar con valor (string, int, float) que cuelgue de una clave secreta, a cualquier
    profundidad, pasa a MARCA: es el mismo criterio del detector. bool y None no se tocan.
    Una clave cuyo texto parece una credencial no se renombra: el detector rechazará la
    escritura. En `rutas` solo van caminos de claves, nunca valores."""
    if isinstance(nodo, dict):
        copia, total = {}, 0
        for clave, valor in nodo.items():
            secreta = _bajo_secreta or (isinstance(clave, str) and clave.lower() in CLAVES_SECRETAS)
            copia[clave], n = redactar_arbol(valor, _ruta_hijo(ruta, clave), rutas, secreta)
            total += n
        return copia, total
    if isinstance(nodo, list):
        copia, total = [], 0
        for i, valor in enumerate(nodo):
            hijo, n = redactar_arbol(valor, f"{ruta}[{i}]", rutas, _bajo_secreta)
            copia.append(hijo)
            total += n
        return copia, total
    if _bajo_secreta and _escalar_con_valor(nodo):
        rutas.append(ruta)
        return MARCA, 1
    if isinstance(nodo, str):
        limpio, lineas = redactar(nodo)
        if lineas:
            rutas.append(ruta)
        return limpio, len(lineas)
    return nodo, 0


def redactar_secciones(inv, crudo):
    """Redacta cada sección de `crudo` que esté en SECCIONES_REDACTADAS y la deja en `inv`;
    llena `inv["redacciones"]`."""
    rutas = []
    total = 0
    for seccion in SECCIONES_REDACTADAS:
        if seccion in crudo:
            inv[seccion], n = redactar_arbol(crudo[seccion], seccion, rutas)
            total += n
    script = crudo.get("script")
    lineas = redactar(script)[1] if isinstance(script, str) else []
    inv["redacciones"] = {"total": total, "lineas_script": lineas, "rutas": rutas}


def escribir(inv, carpeta):
    problemas = validar(inv)
    if problemas:
        raise ValueError("Inventario inválido: " + "; ".join(problemas))
    carpeta = Path(carpeta)
    destino = carpeta / "extraccion.json"
    # El mismo criterio que aplica la CLI del escáner a un .json: por hojas y por claves secretas.
    sospechosas = caminos_con_credencial({k: v for k, v in inv.items() if k != "redacciones"})
    if sospechosas:
        nombres = []
        for ruta in sospechosas:
            m = re.match(r"objetos\[(\d+)\]", ruta)
            if m:
                ruta += f" (objeto {inv['objetos'][int(m.group(1))].get('id')})"
            nombres.append(ruta)
        aviso = (" Se dejó intacto el extraccion.json que ya había en la carpeta: es de una "
                 "extracción anterior." if destino.exists() else "")
        raise CredencialDetectada(
            "Después de redactar, estos campos todavía parecen contener una credencial: "
            + "; ".join(nombres) + ". No se escribió el archivo." + aviso)
    datos = json.dumps(inv, ensure_ascii=False, indent=1).encode("utf-8")
    carpeta.mkdir(parents=True, exist_ok=True)
    fd, temporal = tempfile.mkstemp(dir=carpeta, prefix=".extraccion-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(datos)
        os.replace(temporal, destino)
    except BaseException:
        try:
            os.unlink(temporal)
        except OSError:
            pass
        raise
    return destino
