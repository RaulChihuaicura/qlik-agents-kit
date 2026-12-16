"""Extractor de QlikView: vuelca un `.qvw` y su `.qvw.log` a `extraccion.json` en el esquema común.

Solo lectura: el `.qvw` y el log se abren con `open(ruta, "rb")` y no se escribe, renombra ni toca
nada en su carpeta; la salida va únicamente a `--salida`. Antes de escribir, el contenido se
redacta y se escanea, igual que en el extractor de Sense.
"""
import argparse
import ntpath
import os
import sys
from pathlib import Path

from herramientas.consola import preparar_salida
from herramientas.esquema import nuevo_inventario
from herramientas.inventario import CredencialDetectada, escribir, redactar_secciones  # noqa: F401
from herramientas.linaje import (clasificar, es_escritura_o_generada, fuente_publicable,
                                 reducir_web)
from herramientas.plataforma import EntradaAmbigua, a_unc, detectar, mapa_unidades
from herramientas.qlikview import (extraer_script, hojas_y_objetos, leer_log, linaje_plano,
                                   resumenes, tarea, variables)
from herramientas.variables import definir_variables, describir_variables

VERSION_EXTRACTOR = "1.1.0"
RAZON_SIN_LOG = ("no hay .qvw.log junto al archivo: activar 'Generar archivo de registro' "
                 "en el documento")
RAZON_SIN_TAREA = "sin dato en el archivo; el Publisher no se consulta"
RAZON_NO_APLICA = "no aplica en QlikView"


def _huerfanos(hojas, objetos):
    """Objetos que ninguna hoja lista entre sus hijos."""
    colgados = {h for hoja in hojas for h in hoja["propiedades"]["hijos"]}
    return [o for o in objetos if o["id"] not in colgados]


def _es_grafico(tipo):
    t = tipo.replace(" ", "").lower()
    return ("chart" in t or "table" in t) and t != "tablebox"


def _resolver(ruta, carpeta_unc):
    """Ruta de una lectura o escritura del linaje o del log.

    Una relativa se resuelve contra `carpeta_unc`, la carpeta del `.qvw` ya en forma UNC, que es
    contra lo que QlikView la resuelve. Se une a la forma UNC y no a la letra de unidad porque la
    letra del analista suele estar mapeada a la carpeta del documento, y `normpath` descarta en
    silencio los `..` que suben por encima de la raíz de una unidad.

    Una ruta absoluta con letra de unidad se guarda tal cual: es una ruta local del servidor que
    recargó el documento, no del equipo del analista, y traducirla con el mapa de unidades del
    analista la manda a otra carpeta. Traducirla exige el mapa de unidades del servidor (plan 3).

    Límite conocido: un script con `DIRECTORY` cambia la base de las relativas y aquí no se
    contempla. Lo que no es una ruta de archivo (lib://, URL, conexión) queda igual."""
    ya_absoluta = (ruta.startswith(("\\\\", "/")) or "://" in ruta or ";" in ruta
                   or (len(ruta) > 1 and ruta[1] == ":"))
    if not ya_absoluta and ruta and not ruta.startswith("["):
        ruta = ntpath.normpath(ntpath.join(carpeta_unc, ruta))
    return ruta


def _linaje(resumen, log, carpeta_unc):
    lee, resident, inline = [], 0, 0
    for disc in linaje_plano(resumen):
        disc = disc.rstrip(";").strip()
        if not disc:
            continue
        if es_escritura_o_generada(disc):
            continue
        mayus = disc.upper()
        if mayus.startswith("RESIDENT"):
            resident += 1
            continue
        if mayus.startswith("INLINE"):
            inline += 1
            continue
        if clasificar(disc) in ("qvd", "excel", "texto", "archivo"):
            disc = _resolver(disc, carpeta_unc)
        item = {"fuente": fuente_publicable(disc), "tipo": clasificar(disc)}
        if item not in lee:
            lee.append(item)
    # Un destino web pasa por la misma reducción que una lectura: esquema y host.
    escribe = [{"tabla": s["tabla"],
                "destino": reducir_web(_resolver(s["destino"], carpeta_unc))}
               for s in (log or {}).get("stores", [])]
    return {"lee": lee, "escribe": escribe,
            "internas": {"resident": resident, "inline": inline},
            "origen": {"lee": "LineageInfo", "escribe": "log"}}


def armar_inventario(origen, raw, log, mapa):
    """`raw` son los bytes del `.qvw`; `log` los bytes de su `.qvw.log` o None si no existe;
    `mapa` las letras de unidad a UNC."""
    nombre = os.path.splitext(origen.replace("\\", "/").rsplit("/", 1)[-1])[0]
    # El origen es una ruta de red: va en UNC, sin letra de unidad.
    inv = nuevo_inventario("qlikview", a_unc(origen, mapa), nombre, VERSION_EXTRACTOR)
    lista = resumenes(raw)
    resumen = lista[-1] if lista else b""
    hojas, objetos = hojas_y_objetos(resumen)
    todos = hojas + objetos
    datos_log = leer_log(log) if log is not None else None

    modelo = None
    if datos_log is not None:
        modelo = {"tablas": [{"nombre": s["tabla"], "campos": None, "n_filas": None,
                              "sintetica": False} for s in datos_log["stores"]],
                  "llaves": None, "origen": "store-log", "tipo_inferido": "sin dato"}
    nombre_tarea = tarea(resumen)
    script = (extraer_script(raw) or "").replace("\r\n", "\n")
    # El RawValue de una variable de LET es el resultado de la recarga: se reemplaza por la
    # definición del script antes de redactar.
    vars_definidas, resumen_variables = definir_variables(variables(resumen), script, "qlikview")
    crudo = {
        "script": script,
        "variables": [{**v, "qDefinition": v["qDefinition"].replace("\r\n", "\n")}
                      if isinstance(v["qDefinition"], str) else v for v in vars_definidas],
        "objetos": todos,
        "propiedades_app": {},
        "errores": [],
        "administracion": {
            "dueno": None, "stream": None, "publicada": None, "publicada_el": None,
            "tarea_recarga": None if nombre_tarea is None else [
                {"nombre": nombre_tarea, "habilitada": None, "ultimo_estado": None}],
            "ultima_recarga": datos_log["ultima_fecha"] if datos_log else None,
        },
        "modelo_datos": modelo,
        # La carpeta pasa a UNC antes de unirle una relativa (ver `_resolver`).
        "linaje": _linaje(resumen, datos_log, a_unc(ntpath.dirname(origen), mapa)),
        "conexiones": None,
    }
    redactar_secciones(inv, crudo)

    inv["sin_dato"].pop("administracion", None)
    inv["sin_dato"].pop("linaje", None)
    if modelo is not None:
        inv["sin_dato"].pop("modelo_datos", None)
    else:
        inv["sin_dato"]["modelo_datos"] = RAZON_SIN_LOG
    inv["sin_dato"]["conexiones"] = "no aplica en QlikView: las rutas están en el script"
    adm = inv["administracion"]
    razones = {"dueno": "QlikView no guarda el dueño en el archivo",
               "stream": RAZON_NO_APLICA, "publicada": RAZON_NO_APLICA,
               "publicada_el": RAZON_NO_APLICA}
    if adm["tarea_recarga"] is None:
        razones["tarea_recarga"] = RAZON_SIN_TAREA
    if adm["ultima_recarga"] is None:
        razones["ultima_recarga"] = RAZON_SIN_LOG
    for campo, razon in razones.items():
        inv["sin_dato"][f"administracion.{campo}"] = razon

    inv["cobertura"] = {
        "hojas": len(hojas),
        "objetos_leidos": len(todos),
        "objetos_con_error": 0,
        "objetos_huerfanos": len(_huerfanos(hojas, objetos)),
        "ids_ambiguos": 0,
        "objetos_excluidos": {},
        "resumenes": len(lista),
        "graficos_sin_expresiones": sum(
            1 for o in objetos
            if _es_grafico(o["tipo"]) and not o["propiedades"]["expresiones"]),
        "variables": resumen_variables,
    }
    return inv


def _dentro_de(salida, carpeta):
    """True si `salida` es `carpeta` o queda en cualquier nivel por debajo de ella."""
    s = Path(os.path.normcase(str(salida.resolve())))
    c = Path(os.path.normcase(str(carpeta.resolve())))
    return s == c or s.is_relative_to(c)


def _imprimir(inv):
    linaje = inv["linaje"]
    print(f"Linaje: lee {len(linaje['lee'])} fuentes, escribe {len(linaje['escribe'])} "
          f"(resident {linaje['internas']['resident']}, inline {linaje['internas']['inline']}).")
    for f in linaje["lee"]:
        print(f"  lee [{f['tipo']}] {f['fuente']}")
    for e in linaje["escribe"]:
        print(f"  escribe {e['tabla']} -> {e['destino']}")
    modelo = inv["modelo_datos"]
    if modelo:
        print(f"Tablas guardadas (STORE del log): {len(modelo['tablas'])}.")
    tareas = inv["administracion"]["tarea_recarga"]
    if tareas:
        print(f"Tarea de recarga: {', '.join(t['nombre'] for t in tareas)}")
    if inv["sin_dato"]:
        print("Sin dato:")
        for campo, razon in sorted(inv["sin_dato"].items()):
            print(f"  {campo}: {razon}")


def main(argv=None) -> int:
    preparar_salida()
    parser = argparse.ArgumentParser(description="Extrae un .qvw de QlikView a extraccion.json")
    parser.add_argument("entrada", help="Ruta del .qvw")
    parser.add_argument("--salida", type=Path, required=True,
                        help="Carpeta donde se escribe extraccion.json")
    args = parser.parse_args(argv)

    try:
        destino = detectar(args.entrada)
    except EntradaAmbigua as error:
        print(f"Entrada no reconocida: {error}", file=sys.stderr)
        return 1
    if destino["plataforma"] != "qlikview":
        print(f"Este extractor es solo para un .qvw; el de {destino['plataforma']} usa "
              "python -m herramientas.extraer_sense (servidor) o llega en el plan 2 (.qvf).",
              file=sys.stderr)
        return 1
    ruta = os.path.abspath(destino["ruta"])
    if _dentro_de(Path(args.salida), Path(ruta).parent):
        print("--salida no puede ser la carpeta del .qvw ni una carpeta dentro de ella: el "
              "extractor no escribe junto al archivo de origen. Indica otra carpeta.",
              file=sys.stderr)
        return 1

    try:
        with open(ruta, "rb") as f:
            raw = f.read()
        log = None
        if os.path.isfile(ruta + ".log"):
            with open(ruta + ".log", "rb") as f:
                log = f.read()
        inv = armar_inventario(ruta, raw, log, mapa_unidades())
        archivo = escribir(inv, args.salida)
    except CredencialDetectada as error:
        print(f"Extracción detenida: {error}", file=sys.stderr)
        return 1
    except (ValueError, KeyError) as error:
        print(f"Dato que no se puede escribir ({type(error).__name__}); "
              "no se reemplazó ningún archivo.", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"Error de sistema ({type(error).__name__}): {error.strerror or 'sin detalle'}",
              file=sys.stderr)
        return 1

    cob = inv["cobertura"]
    print(f"Listo: {archivo}")
    print(f"Cobertura: {cob['hojas']} hojas, {cob['objetos_leidos']} objetos leídos, "
          f"{cob['objetos_con_error']} con error, {cob['objetos_huerfanos']} huérfanos, "
          f"{cob['ids_ambiguos']} ids ambiguos; {cob['resumenes']} resúmenes en el archivo, "
          f"{cob['graficos_sin_expresiones']} gráficos sin expresiones.")
    _imprimir(inv)
    print(describir_variables(inv))
    print(f"Redacciones: {inv['redacciones']['total']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
