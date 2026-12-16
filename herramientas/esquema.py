"""Esquema común del inventario que escriben los extractores de Qlik Sense y QlikView.

Lo que una plataforma no puede entregar va en None, con su razón en `sin_dato`;
nunca se omite la clave.
"""
from datetime import datetime

from herramientas.variables import ORIGENES_DEFINICION

VERSION_ESQUEMA = 3
VERSIONES_SOPORTADAS = (1, 2, 3)
PLATAFORMAS = ("qlik-sense", "qlikview", "qlik-sense-qvf")
TIPOS_MODELO = ("tabla única", "estrella", "copo", "vínculo", "mixto", "sin dato")
ORIGENES_MODELO = ("motor", "store-log")
CLAVES_ADMINISTRACION = (
    "dueno", "stream", "publicada", "publicada_el", "tarea_recarga", "ultima_recarga",
)
CAMPOS_OPCIONALES = ("modelo_datos", "linaje", "conexiones", "administracion")

CLAVES_OBLIGATORIAS = (
    "version_esquema",
    "plataforma",
    "origen",
    "app",
    "extraido",
    "version_extractor",
    "propiedades_app",
    "script",
    "variables",
    "objetos",
    "errores",
    "redacciones",
    "cobertura",
    "medidas_maestras_aplica",
    "sin_dato",
) + CAMPOS_OPCIONALES


class EsquemaDesconocido(Exception):
    """El inventario trae una versión de esquema que esta herramienta no conoce."""


def nuevo_inventario(plataforma, origen, app, version_extractor):
    if plataforma not in PLATAFORMAS:
        raise ValueError(
            f"Plataforma desconocida: {plataforma!r}. Válidas: {', '.join(PLATAFORMAS)}"
        )
    inv = {
        "version_esquema": VERSION_ESQUEMA,
        "plataforma": plataforma,
        "origen": origen,
        "app": app,
        "extraido": datetime.now().isoformat(timespec="seconds"),
        "version_extractor": version_extractor,
        "propiedades_app": {},
        "script": "",
        "variables": [],
        "objetos": [],
        "errores": [],
        "redacciones": {"total": 0, "lineas_script": []},
        "cobertura": {},
        "medidas_maestras_aplica": plataforma != "qlikview",
        "sin_dato": {campo: "no extraído" for campo in CAMPOS_OPCIONALES},
    }
    for campo in CAMPOS_OPCIONALES:
        inv[campo] = None
    return inv


def validar(inv):
    problemas = []
    for clave in CLAVES_OBLIGATORIAS:
        if clave not in inv:
            problemas.append(f"falta la clave {clave}")
    if "version_esquema" in inv and inv["version_esquema"] not in VERSIONES_SOPORTADAS:
        problemas.append(
            f"version_esquema es {inv['version_esquema']}, se esperaba una de "
            f"{', '.join(str(v) for v in VERSIONES_SOPORTADAS)}"
        )
    if "plataforma" in inv and inv["plataforma"] not in PLATAFORMAS:
        problemas.append(f"plataforma desconocida: {inv['plataforma']!r}")
    sin_dato = inv.get("sin_dato") or {}
    for campo in CAMPOS_OPCIONALES:
        if campo in inv and inv[campo] is None and not sin_dato.get(campo):
            problemas.append(f"{campo} es null sin razón en sin_dato")
    problemas += _problemas_modelo(inv.get("modelo_datos"))
    problemas += _problemas_linaje(inv.get("linaje"))
    problemas += _problemas_conexiones(inv.get("conexiones"))
    problemas += _problemas_administracion(inv.get("administracion"))
    if inv.get("version_esquema") == 3:
        problemas += _problemas_variables(inv.get("variables"))
    return problemas


def _vacio(valor):
    return not isinstance(valor, str) or not valor.strip()


def _problemas_modelo(modelo):
    if modelo is None:
        return []
    if not isinstance(modelo, dict):
        return ["modelo_datos no es un objeto"]
    p = []
    tablas = modelo.get("tablas")
    if not isinstance(tablas, list):
        p.append("modelo_datos.tablas no es una lista")
        tablas = []
    for i, t in enumerate(tablas):
        if not isinstance(t, dict) or _vacio(t.get("nombre")):
            p.append(f"modelo_datos.tablas[{i}] sin nombre")
            continue
        if t.get("campos") is not None and not isinstance(t["campos"], list):
            p.append(f"modelo_datos.tablas[{i}].campos no es una lista")
        n = t.get("n_filas")
        if n is not None and (not isinstance(n, int) or isinstance(n, bool)):
            p.append(f"modelo_datos.tablas[{i}].n_filas no es un entero")
        if not isinstance(t.get("sintetica"), bool):
            p.append(f"modelo_datos.tablas[{i}].sintetica no es booleano")
    llaves = modelo.get("llaves")
    if llaves is not None:
        if not isinstance(llaves, list):
            p.append("modelo_datos.llaves no es una lista")
        else:
            for i, k in enumerate(llaves):
                if (
                    not isinstance(k, dict)
                    or not isinstance(k.get("campos"), list)
                    or not isinstance(k.get("tablas"), list)
                ):
                    p.append(f"modelo_datos.llaves[{i}] sin campos o sin tablas")
    if modelo.get("origen") not in ORIGENES_MODELO:
        p.append(
            f"modelo_datos.origen inválido: {modelo.get('origen')!r}. "
            f"Válidos: {', '.join(ORIGENES_MODELO)}"
        )
    if modelo.get("tipo_inferido") not in TIPOS_MODELO:
        p.append(
            f"modelo_datos.tipo_inferido inválido: {modelo.get('tipo_inferido')!r}. "
            f"Válidos: {', '.join(TIPOS_MODELO)}"
        )
    return p


def _problemas_linaje(linaje):
    if linaje is None:
        return []
    if not isinstance(linaje, dict):
        return ["linaje no es un objeto"]
    p = []
    for clave, atributos in (("lee", ("fuente", "tipo")), ("escribe", ("tabla", "destino"))):
        items = linaje.get(clave)
        if not isinstance(items, list):
            p.append(f"linaje.{clave} no es una lista")
            continue
        for i, it in enumerate(items):
            for atr in atributos:
                if not isinstance(it, dict) or _vacio(it.get(atr)):
                    p.append(f"linaje.{clave}[{i}] sin {atr}")
    internas = linaje.get("internas")
    if not isinstance(internas, dict) or not all(
        isinstance(internas.get(k), int) and not isinstance(internas.get(k), bool)
        for k in ("resident", "inline")
    ):
        p.append("linaje.internas debe traer resident e inline enteros")
    origen = linaje.get("origen")
    if not isinstance(origen, dict) or not all(
        isinstance(origen.get(k), str) for k in ("lee", "escribe")
    ):
        p.append("linaje.origen debe traer lee y escribe")
    return p


def _problemas_conexiones(conexiones):
    if conexiones is None:
        return []
    if not isinstance(conexiones, list):
        return ["conexiones no es una lista"]
    p = []
    for i, c in enumerate(conexiones):
        if not isinstance(c, dict) or _vacio(c.get("nombre")):
            p.append(f"conexiones[{i}] sin nombre")
            continue
        for clave in ("tipo", "ruta_real"):
            if clave not in c:
                p.append(f"conexiones[{i}] sin {clave}")
    return p


def _problemas_variables(variables):
    """Desde la versión 3 cada variable dice de dónde salió su definición, y solo una
    `sin dato` va sin definición."""
    if not isinstance(variables, list):
        return ["variables no es una lista"]
    p = []
    for i, v in enumerate(variables):
        origen = v.get("origen_definicion") if isinstance(v, dict) else None
        if origen not in ORIGENES_DEFINICION:
            p.append(f"variables[{i}].origen_definicion inválido: {origen!r}. "
                     f"Válidos: {', '.join(ORIGENES_DEFINICION)}")
            continue
        if (v.get("qDefinition") is None) != (origen == "sin dato"):
            p.append(f"variables[{i}].qDefinition debe ser null si y solo si el origen es sin dato")
    return p


def _problemas_administracion(adm):
    if adm is None:
        return []
    if not isinstance(adm, dict):
        return ["administracion no es un objeto"]
    p = []
    for clave in CLAVES_ADMINISTRACION:
        if clave not in adm:
            p.append(f"administracion sin la clave {clave}")
    for clave in adm:
        if clave not in CLAVES_ADMINISTRACION:
            p.append(f"administracion trae la clave desconocida {clave}")
    return p


def exigir_version(inv):
    version = inv.get("version_esquema")
    if version not in VERSIONES_SOPORTADAS:
        raise EsquemaDesconocido(
            f"Versión de esquema {version!r} no soportada; esta herramienta "
            f"entiende las versiones {', '.join(str(v) for v in VERSIONES_SOPORTADAS)}."
        )
