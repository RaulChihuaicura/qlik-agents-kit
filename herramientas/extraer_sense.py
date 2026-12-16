"""Extractor de Qlik Sense: vuelca una app viva a `extraccion.json` en el esquema común.

Solo lectura. Antes de escribir, el contenido se redacta y se escanea: si queda algo que
parezca una credencial, no se escribe el archivo. La contraseña sale de keyring o de getpass
y nunca se imprime.
"""
import argparse
import os
import sys
from collections import Counter
from pathlib import Path

import requests
import websocket

from herramientas.config_kit import servidor_sense
from herramientas.consola import preparar_salida
from herramientas.escanear_credenciales import _hojas  # noqa: F401  (reexportado)
from herramientas.esquema import nuevo_inventario
from herramientas.inventario import CredencialDetectada, escribir, redactar_secciones, sin_datos  # noqa: F401
from herramientas.linaje import armar_conexiones, armar_linaje
from herramientas.modelo import inferir_tipo
from herramientas.objetos import es_tipo_excluido, huerfanos, ids_ambiguos
from herramientas.plataforma import EntradaAmbigua, detectar
from herramientas.qlik_sense import (ErrorMotor, ErrorSesion, Motor, abrir_app,
                                     iniciar_sesion, leer_tablas, obtener_clave,
                                     propiedades, qrs_get, ruta_identidad, variables)
from herramientas.variables import definir_variables, describir_variables

VERSION_EXTRACTOR = "2.1.0"
CAMPOS_QRS = ("published", "publishTime", "stream", "lastReloadTime", "owner")
RAZON_SIN_TAREAS = ("la QRS devolvió 0 tareas para esta app: la cuenta puede no tener permiso "
                    "para verlas (spike 0.3)")
# Estados de una ejecución de tarea según la QRS (ExecutionResult.status).
ESTADOS_TAREA = {0: "NeverStarted", 1: "Triggered", 2: "Started", 3: "Queued", 4: "AbortInitiated",
                 5: "Aborting", 6: "Aborted", 7: "FinishedSuccess", 8: "FinishedFail",
                 9: "Skipped", 10: "Retry", 11: "Error", 12: "Reset"}
SIN_DATO_QRS = {
    "administracion.publicada": "published",
    "administracion.publicada_el": "publishTime",
    "administracion.stream": "stream",
    "administracion.ultima_recarga": "lastReloadTime",
}


def proyectar_conexion(c):
    """Una conexión de la QRS reducida a name, type y connectionstring; este último solo si el
    tipo es folder (es una ruta). El de ODBC, conector o internet nunca se conserva."""
    if not isinstance(c, dict):
        return None
    tipo = c.get("type")
    cadena = c.get("connectionstring")
    es_folder = isinstance(tipo, str) and tipo.lower() == "folder"
    return {"name": c.get("name") if isinstance(c.get("name"), str) else None,
            "type": tipo if isinstance(tipo, str) else None,
            "connectionstring": cadena if es_folder and isinstance(cadena, str) else None}


def proyectar_tarea(t):
    """Una tarea de recarga de la QRS reducida a lo que `tarea_recarga` necesita."""
    if not isinstance(t, dict):
        return None
    ejecucion = ((t.get("operational") or {}).get("lastExecutionResult") or {})
    estado = ejecucion.get("status") if isinstance(ejecucion, dict) else None
    if isinstance(estado, int) and not isinstance(estado, bool):
        estado = ESTADOS_TAREA.get(estado, str(estado))
    elif not isinstance(estado, str):
        estado = None
    habilitada = t.get("enabled")
    return {"nombre": t.get("name") if isinstance(t.get("name"), str) else None,
            "habilitada": habilitada if isinstance(habilitada, bool) else None,
            "ultimo_estado": estado}


def _tarea_final(t):
    """Revalida una tarea ya proyectada por `proyectar_tarea`: solo esas tres claves, con tipo."""
    if not isinstance(t, dict):
        return None
    return {"nombre": t.get("nombre") if isinstance(t.get("nombre"), str) else None,
            "habilitada": t.get("habilitada") if isinstance(t.get("habilitada"), bool) else None,
            "ultimo_estado": t.get("ultimo_estado") if isinstance(t.get("ultimo_estado"), str) else None}


def _dueno(owner):
    if isinstance(owner, dict):
        dominio, usuario = owner.get("userDirectory"), owner.get("userId")
        if isinstance(dominio, str) and isinstance(usuario, str) and dominio and usuario:
            return dominio + "\\" + usuario
    return None


RAZON_SIN_FILAS = "ninguna tabla trae número de filas"


def armar_inventario(app_id, propiedades_app, script, variables_app, objetos, errores, qrs=None,
                     excluidos=None, modelo=None, lineage=None, conexiones_qrs=None, tareas=None,
                     razones=None):
    """`qrs` son los datos de administración tal como respondió la QRS. Si no se pasa, se leen
    de `propiedades_app` por compatibilidad. `excluidos` es {tipo: cantidad} de los objetos que
    el extractor no leyó por su tipo; si en `objetos` llega uno de esos tipos, se descarta y se
    suma ahí. `modelo`, `lineage`, `conexiones_qrs` y `tareas` (ya proyectadas con `proyectar_tarea`) en None quedan en None en el
    inventario, con la razón de `razones[campo]` en `sin_dato`."""
    razones = dict(razones or {})
    # Spec 7.3: `app` es el nombre de la app; el GUID queda en `origen`.
    titulo = (propiedades_app or {}).get("qTitle")
    nombre = titulo.strip() if isinstance(titulo, str) and titulo.strip() else app_id
    inv = nuevo_inventario("qlik-sense", app_id, nombre, VERSION_EXTRACTOR)
    qrs = dict(qrs) if qrs is not None else {
        k: propiedades_app[k] for k in CAMPOS_QRS if k in (propiedades_app or {})}
    excluidos = dict(excluidos or {})
    for o in objetos:
        if es_tipo_excluido(o["tipo"]):
            excluidos[o["tipo"]] = excluidos.get(o["tipo"], 0) + 1
    objetos = [{**o, "propiedades": sin_datos(o["propiedades"])}
               for o in objetos if not es_tipo_excluido(o["tipo"])]
    conexiones_qrs = None if conexiones_qrs is None else [
        c for c in map(proyectar_conexion, conexiones_qrs) if c is not None]
    stream = qrs.get("stream")
    tarea_recarga = None
    if tareas:
        tarea_recarga = [t for t in map(_tarea_final, tareas) if t is not None]
    elif tareas is not None:
        razones.setdefault("administracion.tarea_recarga", RAZON_SIN_TAREAS)
    modelo_datos = None if modelo is None else {**modelo, "tipo_inferido": inferir_tipo(modelo)}
    linaje = None if lineage is None else armar_linaje(lineage, script or "", conexiones_qrs)
    conexiones, sin_resolver = (None, []) if conexiones_qrs is None else armar_conexiones(
        script or "", conexiones_qrs)
    script = (script or "").replace("\r\n", "\n")
    # El qDefinition de una variable de LET es el resultado de la recarga: se reemplaza por la
    # definición del script antes de redactar.
    vars_definidas, resumen_variables = definir_variables(variables_app or [], script, "qlik-sense")
    crudo = {
        "script": script,
        "variables": [
            {**v, "qDefinition": v["qDefinition"].replace("\r\n", "\n")}
            if isinstance(v.get("qDefinition"), str) else dict(v)
            for v in vars_definidas],
        "objetos": objetos,
        "propiedades_app": sin_datos(dict(propiedades_app or {})),
        "errores": errores,
        "administracion": {
            "stream": stream.get("name") if isinstance(stream, dict) else stream,
            "publicada": qrs.get("published"),
            "publicada_el": qrs.get("publishTime"),
            "dueno": _dueno(qrs.get("owner")),
            "tarea_recarga": tarea_recarga,
            "ultima_recarga": qrs.get("lastReloadTime"),
        },
        "modelo_datos": modelo_datos,
        "linaje": linaje,
        "conexiones": conexiones,
    }
    redactar_secciones(inv, crudo)

    for campo in ("modelo_datos", "linaje", "conexiones"):
        if inv[campo] is not None:
            inv["sin_dato"].pop(campo, None)
        else:
            inv["sin_dato"][campo] = razones.get(campo, "no se leyó")
    tablas = (inv["modelo_datos"] or {}).get("tablas") or []
    if tablas and all(t.get("n_filas") is None for t in tablas):
        inv["sin_dato"]["modelo_datos.n_filas"] = RAZON_SIN_FILAS
    inv["sin_dato"].pop("administracion", None)
    if inv["administracion"]["dueno"] is None:
        inv["sin_dato"]["administracion.dueno"] = "QRS no respondió"
    if inv["administracion"]["tarea_recarga"] is None:
        inv["sin_dato"]["administracion.tarea_recarga"] = razones.get(
            "administracion.tarea_recarga", "no se leyó")
    for campo, clave in SIN_DATO_QRS.items():
        if clave not in qrs:
            inv["sin_dato"][campo] = "QRS no respondió"
    if sin_resolver:
        inv["sin_dato"]["conexiones.sin_resolver"] = (
            f"{len(sin_resolver)} conexiones que el script usa no están en la QRS")

    inv["cobertura"] = {
        "hojas": sum(1 for o in objetos if o["tipo"] == "sheet"),
        "objetos_leidos": len(objetos),
        "objetos_con_error": len(errores),
        "objetos_huerfanos": len(huerfanos(objetos)),
        "ids_ambiguos": len(ids_ambiguos(objetos)),
        "objetos_excluidos": dict(sorted(excluidos.items())),
        "variables": resumen_variables,
    }
    return inv


def _razon(error) -> str:
    """Razón de un fallo para `sin_dato`: solo la clase del error, nunca su mensaje, que puede
    repetir lo que respondió el servidor."""
    return f"no se pudo leer ({type(error).__name__})"


def _proyectar_app_qrs(datos) -> dict:
    """De la respuesta de `app/{id}` solo CAMPOS_QRS; stream y owner reducidos a lo que se usa."""
    salida = {k: datos[k] for k in CAMPOS_QRS if k in datos}
    if isinstance(salida.get("stream"), dict):
        salida["stream"] = {"name": salida["stream"].get("name")}
    if isinstance(salida.get("owner"), dict):
        salida["owner"] = {k: salida["owner"].get(k) for k in ("userDirectory", "userId")}
    return salida


def _leer_motor(servidor, sesion, app_id):
    """Lee propiedades, script, variables y objetos. Solo métodos de la lista de lectura.
    Devuelve además el conteo de todos los qType que listó el motor, leídos o no, y el
    `qLineage` de GetLineage (None si el motor no lo entregó), en la misma sesión sin datos."""
    motor = Motor(servidor, ruta_identidad(app_id), sesion)
    try:
        doc = abrir_app(motor, app_id)
        props = motor.llamar(doc, "GetAppProperties")["qProp"]
        script = motor.llamar(doc, "GetScript")["qScript"]
        vars_app = variables(motor, doc)
        try:
            lineage = motor.llamar(doc, "GetLineage")["qLineage"]
        except (ErrorMotor, KeyError, TypeError):
            lineage = None
        objetos, errores, tipos = [], [], Counter()
        for info in motor.llamar(doc, "GetAllInfos")["qInfos"]:
            tipos[info["qType"]] += 1
            if es_tipo_excluido(info["qType"]):
                continue
            try:
                objetos.append({"tipo": info["qType"], "id": info["qId"],
                                "propiedades": propiedades(motor, doc, info)})
            except ErrorMotor as error:
                errores.append({"tipo": info["qType"], "id": info["qId"], "error": type(error).__name__})
    finally:
        motor.cerrar()
    return props, script, vars_app, objetos, errores, tipos, lineage


def _imprimir_v2(inv):
    """Resumen de lo que el extractor v2 agregó, tomado del inventario ya redactado."""
    modelo = inv["modelo_datos"]
    if modelo:
        tablas = modelo["tablas"]
        print(f"Modelo: {len(tablas)} tablas, {sum(len(t['campos'] or []) for t in tablas)} campos, "
              f"{len(modelo['llaves'])} llaves; tipo inferido: {modelo['tipo_inferido']}.")
    linaje = inv["linaje"]
    if linaje:
        print(f"Linaje: lee {len(linaje['lee'])} fuentes, escribe {len(linaje['escribe'])} "
              f"(resident {linaje['internas']['resident']}, inline {linaje['internas']['inline']}).")
        for f in linaje["lee"]:
            print(f"  lee [{f['tipo']}] {f['fuente']}")
        for e in linaje["escribe"]:
            print(f"  escribe {e['tabla']} -> {e['destino']}")
    if inv["conexiones"] is not None:
        print(f"Conexiones en uso: {len(inv['conexiones'])}")
        for c in inv["conexiones"]:
            print(f"  {c['nombre']} ({c['tipo']})")
    tareas = inv["administracion"]["tarea_recarga"]
    if tareas is not None:
        print(f"Tareas de recarga: {len(tareas)}")
        for t in tareas:
            print(f"  {t['nombre']}: habilitada={t['habilitada']}, último estado={t['ultimo_estado']}")
    if inv["sin_dato"]:
        print("Sin dato:")
        for campo, razon in sorted(inv["sin_dato"].items()):
            print(f"  {campo}: {razon}")


def main(argv=None) -> int:
    preparar_salida()
    parser = argparse.ArgumentParser(description="Extrae una app de Qlik Sense a extraccion.json")
    parser.add_argument("entrada", help="GUID de la app o URL del hub")
    parser.add_argument("--salida", type=Path, required=True, help="Carpeta donde se escribe extraccion.json")
    parser.add_argument("--usuario", default=None, help="dominio\\usuario (por defecto, el de Windows)")
    parser.add_argument("--servidor", default=None,
                        help="Servidor de Qlik Sense (por defecto, el de config/kit.json)")
    parser.add_argument("--sin-modelo", action="store_true",
                        help="No abre la sesión con datos que lee el modelo de datos")
    parser.add_argument("--guardar-clave", action="store_true",
                        help="Guarda la contraseña en el Administrador de credenciales")
    args = parser.parse_args(argv)

    try:
        destino = detectar(args.entrada)
    except EntradaAmbigua as error:
        print(f"Entrada no reconocida: {error}", file=sys.stderr)
        return 1
    if destino["plataforma"] == "qlikview":
        print("Este extractor es solo para Qlik Sense en servidor; para un .qvw usa "
              "python -m herramientas.extraer_qlikview.", file=sys.stderr)
        return 1
    if destino["plataforma"] != "qlik-sense":
        print(f"Este extractor es solo para Qlik Sense en servidor; el de {destino['plataforma']} "
              "llega en el plan 2.", file=sys.stderr)
        return 1
    app_id = destino["id"]
    if args.servidor is None:
        try:
            args.servidor = servidor_sense(Path.cwd())
        except ValueError as error:
            print(f"Sin servidor: {error}", file=sys.stderr)
            return 1

    usuario = args.usuario or f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}"
    try:
        clave = obtener_clave(args.servidor, usuario, guardar=args.guardar_clave)
        sesion = iniciar_sesion(args.servidor, usuario, clave)
        del clave

        razones = {}
        propiedades_qrs = {}
        try:
            datos = qrs_get(args.servidor, sesion, f"app/{app_id}")
            propiedades_qrs = _proyectar_app_qrs(datos)
        except (requests.RequestException, ValueError) as error:
            print(f"Aviso: la QRS no respondió ({type(error).__name__}); "
                  "los datos de administración quedan sin dato.", file=sys.stderr)

        conexiones_qrs = None
        try:
            crudas = qrs_get(args.servidor, sesion, "dataconnection")
            conexiones_qrs = [c for c in map(proyectar_conexion, crudas) if c is not None]
            del crudas
        except Exception as error:
            razones["conexiones"] = _razon(error)
            print(f"Aviso: no se leyeron las conexiones de la QRS ({type(error).__name__}).",
                  file=sys.stderr)

        tareas = None
        try:
            crudas = qrs_get(args.servidor, sesion, "reloadtask/full",
                             {"filter": f"app.id eq {app_id}"})
            tareas = [t for t in map(proyectar_tarea, crudas) if t is not None]
            del crudas
        except Exception as error:
            razones["administracion.tarea_recarga"] = _razon(error)
            print(f"Aviso: no se leyeron las tareas de recarga ({type(error).__name__}).",
                  file=sys.stderr)

        props, script, vars_app, objetos, errores, tipos, lineage = _leer_motor(
            args.servidor, sesion, app_id)
        if lineage is None:
            razones["linaje"] = "GetLineage no devolvió datos"

        modelo = None
        if args.sin_modelo:
            razones["modelo_datos"] = "omitido con --sin-modelo"
        else:
            try:
                modelo = leer_tablas(args.servidor, sesion, app_id)
            except Exception as error:
                razones["modelo_datos"] = _razon(error)
                print(f"Aviso: no se leyó el modelo de datos ({type(error).__name__}).",
                      file=sys.stderr)

        excluidos = {t: n for t, n in tipos.items() if es_tipo_excluido(t)}
        inv = armar_inventario(app_id, props, script, vars_app, objetos, errores,
                               qrs=propiedades_qrs, excluidos=excluidos, modelo=modelo,
                               lineage=lineage, conexiones_qrs=conexiones_qrs, tareas=tareas,
                               razones=razones)
        if "modelo_datos.n_filas" in inv["sin_dato"]:
            print(f"Aviso: {RAZON_SIN_FILAS}", file=sys.stderr)
        archivo = escribir(inv, args.salida)
    except ErrorSesion as error:
        print(f"Error de sesión: {error}", file=sys.stderr)
        return 1
    except ErrorMotor as error:
        # Solo la clase: el mensaje del motor puede repetir lo que respondió el servidor.
        print(f"Error del motor de Qlik ({type(error).__name__}); no se escribió ningún archivo.",
              file=sys.stderr)
        return 1
    except (requests.RequestException, websocket.WebSocketException) as error:
        print(f"Error de red ({type(error).__name__}); no se escribió ningún archivo.", file=sys.stderr)
        return 1
    except CredencialDetectada as error:
        print(f"Extracción detenida: {error}", file=sys.stderr)
        return 1
    except (ValueError, KeyError) as error:
        print(f"Respuesta inesperada del servidor o dato que no se puede escribir "
              f"({type(error).__name__}); no se reemplazó ningún archivo.", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"Error de sistema ({type(error).__name__}): {error.strerror or 'sin detalle'}",
              file=sys.stderr)
        return 1

    cob = inv["cobertura"]
    print(f"Listo: {archivo}")
    print(f"Cobertura: {cob['hojas']} hojas, {cob['objetos_leidos']} objetos leídos, "
          f"{cob['objetos_con_error']} con error, {cob['objetos_huerfanos']} huérfanos, "
          f"{cob['ids_ambiguos']} ids ambiguos.")
    if cob["objetos_excluidos"]:
        print("Excluidos sin leer (traen valores de datos): "
              + ", ".join(f"{t}: {n}" for t, n in cob["objetos_excluidos"].items()))
    print("Tipos de objeto (qType):")
    for tipo, n in sorted(tipos.items(), key=lambda par: (-par[1], par[0])):
        print(f"  {tipo}: {n}")
    _imprimir_v2(inv)
    print(describir_variables(inv))
    print(f"Redacciones: {inv['redacciones']['total']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
