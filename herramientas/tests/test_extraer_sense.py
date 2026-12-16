import json

import pytest
import requests
import websocket

from herramientas.esquema import TIPOS_MODELO, validar
from herramientas.extraer_sense import proyectar_tarea
from herramientas.extraer_sense import CredencialDetectada, armar_inventario, escribir, main
from herramientas.qlik_sense import ErrorMotor, ErrorSesion

GUID = "22222222-2222-4222-8222-222222222222"


@pytest.fixture(autouse=True)
def _servidor_ficticio(monkeypatch):
    """El repo no trae servidor propio: las pruebas de `main` usan uno inventado."""
    monkeypatch.setattr("herramientas.extraer_sense.servidor_sense", lambda raiz=None: "qs.ejemplo.test")


def test_armar_redacta_script_y_variables(app_minima):
    app_minima["script"] = "a\r\nCONNECT TO 'Pass" + "word=Q1;';\r\n"
    # Una variable de la interfaz conserva su definición, así que esa es la que se redacta.
    app_minima["variables"][0]["qDefinition"] = "p" + "wd=Q2;"
    app_minima["variables"][0]["qIsScriptCreated"] = False
    inv = armar_inventario("g", {}, app_minima["script"],
                           app_minima["variables"], app_minima["objetos"], [])
    assert "\r" not in inv["script"] and "Q1" not in inv["script"]
    assert "Q2" not in inv["variables"][0]["qDefinition"]
    assert inv["redacciones"]["total"] == 2 and validar(inv) == []


def test_cobertura(app_minima):
    inv = armar_inventario("g", {}, "", [], app_minima["objetos"], [{"id": "x", "error": "e"}])
    assert inv["cobertura"]["objetos_huerfanos"] == 1 and inv["cobertura"]["objetos_con_error"] == 1
    assert inv["cobertura"]["hojas"] == 1 and inv["cobertura"]["ids_ambiguos"] == 2


def test_administracion_desde_qrs():
    props = {"published": True, "publishTime": "2026-01-01T00:00:00Z",
             "stream": {"name": "Ventas"}, "lastReloadTime": "2026-02-02T00:00:00Z"}
    inv = armar_inventario("g", props, "", [], [], [])
    assert inv["administracion"] == {
        "stream": "Ventas", "publicada": True, "publicada_el": "2026-01-01T00:00:00Z",
        "ultima_recarga": "2026-02-02T00:00:00Z", "dueno": None, "tarea_recarga": None}
    assert inv["sin_dato"]["administracion.dueno"] == "QRS no respondió"
    assert inv["sin_dato"]["administracion.tarea_recarga"] == "no se leyó"
    assert validar(inv) == []


@pytest.mark.parametrize("props,app", [
    ({"qTitle": "App Prueba"}, "App Prueba"),
    ({}, "g"),
    ({"qTitle": ""}, "g"),
    ({"qTitle": None}, "g"),
])
def test_app_es_el_nombre_y_origen_el_guid(props, app):
    inv = armar_inventario("g", props, "", [], [], [])
    assert inv["app"] == app and inv["origen"] == "g"
    assert validar(inv) == []


def test_main_error_inesperado_da_el_tipo_y_no_el_texto(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("herramientas.extraer_sense.obtener_clave", lambda *a, **k: "x")

    def falla(*a, **k):
        raise KeyError("dato-que-no-debe-salir")
    monkeypatch.setattr("herramientas.extraer_sense.iniciar_sesion", falla)
    assert main([GUID, "--salida", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "KeyError" in err and "dato-que-no-debe-salir" not in err


def test_escribir_se_niega_si_queda_credencial(tmp_path):
    inv = armar_inventario("g", {}, "", [], [], [])
    inv["propiedades_app"]["description"] = "p" + "wd=Q3;"
    with pytest.raises(CredencialDetectada) as e:
        escribir(inv, tmp_path)
    assert "Q3" not in str(e.value)
    assert not (tmp_path / "extraccion.json").exists()


def test_escribir_crea_la_carpeta(tmp_path):
    inv = armar_inventario("g", {}, "a\n", [], [], [])
    destino = escribir(inv, tmp_path / "nueva" / "sub")
    assert destino == tmp_path / "nueva" / "sub" / "extraccion.json"
    assert json.loads(destino.read_text(encoding="utf-8"))["script"] == "a\n"


def test_main_servidor_caido_no_deja_archivo(tmp_path, monkeypatch):
    monkeypatch.setattr("herramientas.extraer_sense.obtener_clave", lambda *a, **k: "x")

    def falla(*a, **k):
        raise requests.ConnectionError("sin red")
    monkeypatch.setattr("herramientas.extraer_sense.iniciar_sesion", falla)
    assert main([GUID, "--salida", str(tmp_path)]) == 1
    assert list(tmp_path.iterdir()) == []


def test_main_error_de_sesion_no_deja_archivo(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("herramientas.extraer_sense.obtener_clave", lambda *a, **k: "x")

    def falla(*a, **k):
        raise ErrorSesion("Login rechazado")
    monkeypatch.setattr("herramientas.extraer_sense.iniciar_sesion", falla)
    assert main([GUID, "--salida", str(tmp_path)]) == 1
    assert "Login rechazado" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_main_error_del_motor_da_la_clase_y_no_el_mensaje(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("herramientas.extraer_sense.obtener_clave", lambda *a, **k: "x")

    def falla(*a, **k):
        raise ErrorMotor("mensaje-del-servidor")
    monkeypatch.setattr("herramientas.extraer_sense.iniciar_sesion", falla)
    assert main([GUID, "--salida", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "ErrorMotor" in err and "mensaje-del-servidor" not in err
    assert list(tmp_path.iterdir()) == []


def test_main_rechaza_qvw(tmp_path, monkeypatch, capsys):
    def no_debe_pedirse(*a, **k):
        raise AssertionError("no debe pedir la contraseña")
    monkeypatch.setattr("herramientas.extraer_sense.obtener_clave", no_debe_pedirse)
    assert main([r"E:\a.qvw", "--salida", str(tmp_path)]) == 1
    assert "extraer_qlikview" in capsys.readouterr().err


def test_main_rechaza_qvf(tmp_path, capsys):
    assert main([r"E:\a.qvf", "--salida", str(tmp_path)]) == 1
    assert "plan 2" in capsys.readouterr().err


# --- redacción en todas las hojas y escritura atómica ---

def test_script_con_comillas_dobles_se_escribe_redactado(tmp_path):
    script = "CONNECT TO 'x' (Pass" + 'word="Q1");\n'
    inv = armar_inventario("g", {}, script, [], [], [])
    destino = escribir(inv, tmp_path)
    texto = destino.read_text(encoding="utf-8")
    assert "Q1" not in texto and "[REDACTADO]" in texto


def _obj_set_analysis():
    expr = "Count({<User" + "Id={'*'}>} x)"
    return [{"id": "kpi-1", "tipo": "kpi", "propiedades": {
        "qHyperCubeDef": {"qMeasures": [{"qDef": {"qDef": expr}}]}}}]


def test_objeto_con_set_analysis_se_escribe_y_registra_ruta(tmp_path):
    inv = armar_inventario("g", {}, "", [], _obj_set_analysis(), [])
    ruta = "objetos[0].propiedades.qHyperCubeDef.qMeasures[0].qDef.qDef"
    assert ruta in inv["redacciones"]["rutas"]
    assert "'*'" not in inv["objetos"][0]["propiedades"]["qHyperCubeDef"]["qMeasures"][0]["qDef"]["qDef"]
    escribir(inv, tmp_path)
    assert (tmp_path / "extraccion.json").exists()


def test_clave_hide_password_pasa_intacta(tmp_path):
    clave = "hide" + "Pass" + "word"
    objetos = [{"id": "o", "tipo": "kpi", "propiedades": {clave: False}}]
    inv = armar_inventario("g", {}, "", [], objetos, [])
    assert inv["objetos"][0]["propiedades"] == {clave: False}
    assert inv["redacciones"]["total"] == 0
    escribir(inv, tmp_path)


def test_clave_pwd_con_valor_se_redacta():
    objetos = [{"id": "o", "tipo": "kpi", "propiedades": {"p" + "wd": "Q4"}}]
    inv = armar_inventario("g", {}, "", [], objetos, [])
    assert inv["objetos"][0]["propiedades"]["p" + "wd"] == "[REDACTADO]"
    assert inv["redacciones"]["rutas"] == ["objetos[0].propiedades.pwd"]


def test_escribir_nombra_la_ruta_si_queda_credencial(tmp_path, monkeypatch):
    monkeypatch.setattr("herramientas.inventario.redactar", lambda t: (t, []))
    objetos = [{"id": "obj-7", "tipo": "kpi", "propiedades": {"d": "Pass" + "word=Q5;"}}]
    inv = armar_inventario("g", {}, "", [], objetos, [])
    with pytest.raises(CredencialDetectada) as e:
        escribir(inv, tmp_path)
    mensaje = str(e.value)
    assert "objetos[0].propiedades.d" in mensaje and "obj-7" in mensaje and "Q5" not in mensaje
    assert not (tmp_path / "extraccion.json").exists()


def test_rechazo_avisa_del_archivo_previo(tmp_path, monkeypatch):
    (tmp_path / "extraccion.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr("herramientas.inventario.redactar", lambda t: (t, []))
    inv = armar_inventario("g", {"d": "p" + "wd=Q6;"}, "", [], [], [])
    with pytest.raises(CredencialDetectada) as e:
        escribir(inv, tmp_path)
    assert "extracción anterior" in str(e.value)
    assert (tmp_path / "extraccion.json").read_text(encoding="utf-8") == "{}"


def test_salida_de_escribir_pasa_el_escaner_de_la_cli(tmp_path):
    from herramientas.escanear_credenciales import main as escanear_main
    script = "CONNECT TO 'x' (Pass" + 'word="Q1");\n'
    destino = escribir(armar_inventario("g", {}, script, [], [], []), tmp_path)
    assert "Q1" not in destino.read_text(encoding="utf-8")
    assert escanear_main([str(destino)]) == 0
    crudo = tmp_path / "crudo.json"
    crudo.write_text(json.dumps({"script": "CONNECT TO 'x' (Pass" + 'word="Q1");'}), encoding="utf-8")
    assert escanear_main([str(crudo)]) == 1


def test_archivo_sin_retorno_de_carro(tmp_path):
    inv = armar_inventario("g", {}, "a\r\nb\r\n", [], [], [])
    assert b"\r" not in escribir(inv, tmp_path).read_bytes()


def test_sustituto_suelto_no_pisa_el_archivo_previo(tmp_path, monkeypatch, capsys):
    previo = tmp_path / "extraccion.json"
    previo.write_text('{"previo": true}', encoding="utf-8")
    _preparar(monkeypatch, lambda *a, **k: {})
    monkeypatch.setattr("herramientas.extraer_sense.propiedades",
                        lambda motor, doc, info: {"title": "\ud800"})
    assert main([GUID, "--salida", str(tmp_path)]) == 1
    assert previo.read_text(encoding="utf-8") == '{"previo": true}'
    assert [p.name for p in tmp_path.iterdir()] == ["extraccion.json"]
    assert capsys.readouterr().err != ""


def test_main_websocket_cae_a_mitad_cierra_y_devuelve_1(tmp_path, monkeypatch):
    _preparar(monkeypatch, lambda *a, **k: {})
    llamar = MotorFalso.llamar

    def llamar_roto(self, handle, metodo, params=None):
        if metodo == "GetAllInfos":
            raise websocket.WebSocketException("conexión cortada")
        return llamar(self, handle, metodo, params)
    monkeypatch.setattr(MotorFalso, "llamar", llamar_roto)
    assert main([GUID, "--salida", str(tmp_path)]) == 1
    assert MotorFalso.cerrado
    assert list(tmp_path.iterdir()) == []


MODELO_FALSO = {"tablas": [{"nombre": "Hechos", "campos": ["a", "b"], "n_filas": 3,
                            "sintetica": False}], "llaves": [], "origen": "motor"}
CONEXIONES_FALSAS = []
TAREAS_FALSAS = []


class MotorFalso:
    cerrado = False

    def __init__(self, *a, **k):
        pass

    def llamar(self, handle, metodo, params=None):
        if metodo == "GetAppProperties":
            return {"qProp": {"qTitle": "App de prueba"}}
        if metodo == "GetScript":
            return {"qScript": "LET vUno = 1;\r\n"}
        if metodo == "GetAllInfos":
            return {"qInfos": [{"qType": "kpi", "qId": "ok"}, {"qType": "kpi", "qId": "malo"}]}
        if metodo == "GetLineage":
            return {"qLineage": []}
        raise AssertionError(metodo)

    def cerrar(self):
        MotorFalso.cerrado = True


def _preparar(monkeypatch, qrs):
    MotorFalso.cerrado = False
    base = "herramientas.extraer_sense."
    monkeypatch.setattr(base + "obtener_clave", lambda *a, **k: "x")
    monkeypatch.setattr(base + "iniciar_sesion", lambda *a, **k: object())
    monkeypatch.setattr(base + "Motor", MotorFalso)
    monkeypatch.setattr(base + "abrir_app", lambda motor, app_id: 7)
    monkeypatch.setattr(base + "variables",
                        lambda motor, doc: [{"qName": "vUno", "qDefinition": "1"}])

    def props(motor, doc, info):
        if info["qId"] == "malo":
            raise ErrorMotor("GetObject: falla")
        return {"qMetaDef": {}}
    monkeypatch.setattr(base + "propiedades", props)
    monkeypatch.setattr(base + "leer_tablas", lambda *a, **k: MODELO_FALSO)

    def qrs_por_ruta(servidor, sesion, ruta, params=None):
        if ruta.startswith("app/"):
            return qrs(servidor, sesion, ruta, params)
        if ruta == "dataconnection":
            return CONEXIONES_FALSAS
        return TAREAS_FALSAS
    monkeypatch.setattr(base + "qrs_get", qrs_por_ruta)


def test_main_camino_feliz(tmp_path, monkeypatch, capsys):
    _preparar(monkeypatch, lambda *a, **k: {
        "published": True, "publishTime": "2026-01-01", "stream": None,
        "lastReloadTime": "2026-02-02", "owner": {"name": "no debe copiarse"}})
    assert main([GUID, "--salida", str(tmp_path)]) == 0
    archivo = tmp_path / "extraccion.json"
    inv = json.loads(archivo.read_text(encoding="utf-8"))
    assert validar(inv) == []
    assert MotorFalso.cerrado
    assert inv["administracion"]["publicada"] is True
    assert "owner" not in inv["propiedades_app"]
    # Los campos de la QRS viven en administracion; no se copian a propiedades_app.
    assert not set(inv["propiedades_app"]) & {"published", "publishTime", "stream", "lastReloadTime"}
    assert inv["administracion"]["ultima_recarga"] == "2026-02-02"
    assert inv["app"] == "App de prueba" and inv["origen"] == GUID
    assert inv["cobertura"]["objetos_leidos"] == 1 and inv["cobertura"]["objetos_con_error"] == 1
    assert inv["errores"][0] == {"tipo": "kpi", "id": "malo", "error": "ErrorMotor"}
    salida = capsys.readouterr().out
    assert str(archivo) in salida and "LET vUno" not in salida


# --- exclusión de toda variante de instantánea ---

@pytest.mark.parametrize("tipo", ["bookmark", "snapshot", "embeddedsnapshot", "EmbeddedSnapshot"])
def test_es_tipo_excluido_verdadero(tipo):
    from herramientas.extraer_sense import es_tipo_excluido
    assert es_tipo_excluido(tipo) is True


@pytest.mark.parametrize("tipo", ["sheet", "kpi", "story"])
def test_es_tipo_excluido_falso(tipo):
    from herramientas.extraer_sense import es_tipo_excluido
    assert es_tipo_excluido(tipo) is False


def test_embeddedsnapshot_nunca_llega_a_propiedades(tmp_path, monkeypatch):
    _preparar(monkeypatch, lambda *a, **k: {})
    pedidos = []

    def props(motor, doc, info):
        pedidos.append(info["qType"])
        return {"qMetaDef": {}}
    monkeypatch.setattr("herramientas.extraer_sense.propiedades", props)
    llamar = MotorFalso.llamar

    def llamar_con_snapshot(self, handle, metodo, params=None):
        if metodo == "GetAllInfos":
            return {"qInfos": [{"qType": "kpi", "qId": "ok"},
                               {"qType": "embeddedsnapshot", "qId": "s1"},
                               {"qType": "embeddedsnapshot", "qId": "s2"}]}
        return llamar(self, handle, metodo, params)
    monkeypatch.setattr(MotorFalso, "llamar", llamar_con_snapshot)
    assert main([GUID, "--salida", str(tmp_path)]) == 0
    assert pedidos == ["kpi"]
    inv = json.loads((tmp_path / "extraccion.json").read_text(encoding="utf-8"))
    assert inv["cobertura"]["objetos_excluidos"]["embeddedsnapshot"] == 2
    assert [o["id"] for o in inv["objetos"]] == ["ok"]


def test_armar_inventario_descarta_embeddedsnapshot_que_llega():
    objetos = [{"id": "k", "tipo": "kpi", "propiedades": {}},
               {"id": "s", "tipo": "embeddedsnapshot", "propiedades": {"datos": 1}}]
    inv = armar_inventario("g", {}, "", [], objetos, [])
    assert [o["id"] for o in inv["objetos"]] == ["k"]
    assert inv["cobertura"]["objetos_excluidos"] == {"embeddedsnapshot": 1}


def test_marcadores_e_instantaneas_no_se_leen(tmp_path, monkeypatch, capsys):
    _preparar(monkeypatch, lambda *a, **k: {})
    llamar = MotorFalso.llamar

    def llamar_con_marcadores(self, handle, metodo, params=None):
        if metodo == "GetAllInfos":
            return {"qInfos": [{"qType": "kpi", "qId": "ok"}, {"qType": "bookmark", "qId": "bm"},
                               {"qType": "snapshot", "qId": "sn"}, {"qType": "kpi", "qId": "ok2"}]}
        return llamar(self, handle, metodo, params)
    monkeypatch.setattr(MotorFalso, "llamar", llamar_con_marcadores)
    pedidos = []

    def props(motor, doc, info):
        pedidos.append(info["qType"])
        return {"qMetaDef": {}}
    monkeypatch.setattr("herramientas.extraer_sense.propiedades", props)
    assert main([GUID, "--salida", str(tmp_path)]) == 0
    assert pedidos == ["kpi", "kpi"]
    inv = json.loads((tmp_path / "extraccion.json").read_text(encoding="utf-8"))
    assert {o["tipo"] for o in inv["objetos"]} == {"kpi"}
    assert inv["cobertura"]["objetos_excluidos"] == {"bookmark": 1, "snapshot": 1}
    salida = capsys.readouterr().out
    assert "kpi: 2" in salida and "bookmark: 1" in salida and "snapshot: 1" in salida


def test_armar_descarta_marcadores_que_lleguen_en_objetos():
    objetos = [{"id": "bm", "tipo": "bookmark", "propiedades": {"qBookmark": {"qStateData": []}}},
               {"id": "k", "tipo": "kpi", "propiedades": {}}]
    inv = armar_inventario("g", {}, "", [], objetos, [])
    assert [o["id"] for o in inv["objetos"]] == ["k"]
    assert inv["cobertura"]["objetos_excluidos"] == {"bookmark": 1}
    assert inv["cobertura"]["objetos_leidos"] == 1


def test_paginas_de_datos_se_eliminan_a_cualquier_profundidad():
    hc = {"qMeasures": [{"qDef": {"qDef": "Sum(x)"}}],
          "qDataPages": [{"qMatrix": [[{"qText": "valor"}]]}],
          "qLayoutExclude": {"qHyperCubeDef": {"qDataPages": [1], "qMode": "S"}}}
    objetos = [{"id": "k", "tipo": "table", "propiedades": {
        "qHyperCubeDef": hc, "extra": [{"qMatrix": [[1]], "ok": 1}]}}]
    inv = armar_inventario("g", {"qDataPages": [2]}, "", [], objetos, [])
    p = inv["objetos"][0]["propiedades"]
    assert "qDataPages" not in p["qHyperCubeDef"]
    assert p["qHyperCubeDef"]["qLayoutExclude"]["qHyperCubeDef"] == {"qMode": "S"}
    assert p["extra"] == [{"ok": 1}]
    assert "qDataPages" not in inv["propiedades_app"]
    assert "valor" not in json.dumps(inv)
    assert objetos[0]["propiedades"]["qHyperCubeDef"]["qDataPages"]  # no muta la entrada


def test_main_qrs_caida_escribe_con_campos_nulos(tmp_path, monkeypatch, capsys):
    def qrs(*a, **k):
        raise requests.ConnectionError("QRS caída")
    _preparar(monkeypatch, qrs)
    assert main([GUID, "--salida", str(tmp_path)]) == 0
    inv = json.loads((tmp_path / "extraccion.json").read_text(encoding="utf-8"))
    assert inv["administracion"]["publicada"] is None
    assert inv["sin_dato"]["administracion.publicada"] == "QRS no respondió"
    assert validar(inv) == []
    assert capsys.readouterr().err != ""


def test_error_de_objeto_solo_tipo(monkeypatch):
    from herramientas import extraer_sense

    class MotorFalso:
        def __init__(self, *a, **k):
            pass

        def llamar(self, doc, metodo, *a, **k):
            if metodo == "GetAppProperties":
                return {"qProp": {}}
            if metodo == "GetScript":
                return {"qScript": ""}
            if metodo == "GetAllInfos":
                return {"qInfos": [{"qType": "barchart", "qId": "o1"}]}
            if metodo == "GetLineage":
                return {"qLineage": []}
            raise AssertionError(metodo)

        def cerrar(self):
            pass

    def propiedades_falla(motor, doc, info):
        raise ErrorMotor("algo con valor")

    monkeypatch.setattr(extraer_sense, "Motor", MotorFalso)
    monkeypatch.setattr(extraer_sense, "abrir_app", lambda motor, app_id: 1)
    monkeypatch.setattr(extraer_sense, "variables", lambda motor, doc: [])
    monkeypatch.setattr(extraer_sense, "propiedades", propiedades_falla)
    monkeypatch.setattr(extraer_sense, "ruta_identidad", lambda app_id: "x")
    resultado = extraer_sense._leer_motor("srv", None, "g")
    errores = resultado[4]
    assert resultado[6] == []
    assert errores[0]["error"] == "ErrorMotor"
    assert "algo con valor" not in str(errores)


# --- v2: modelo, linaje, conexiones y administración ---

ODBC = "Driver={SQL};Server=srv;" + "U" + "id=u;" + "P" + "wd=Q9;"
USER_ID = "user" + "Id"
UNC = "\\\\srv\\datos"


def _v2():
    script = ("LIB CONNECT TO 'ERP';\n"
              "A: LOAD * FROM [lib://Datos/a.qvd] (qvd);\n"
              "STORE A INTO [lib://Datos/salida.qvd] (qvd);\n")
    modelo = {"tablas": [
        {"nombre": "Hechos", "campos": ["k", "m"], "n_filas": 10, "sintetica": False},
        {"nombre": "Dim", "campos": ["k", "d"], "n_filas": 3, "sintetica": False}],
        "llaves": [{"campos": ["k"], "tablas": ["Hechos", "Dim"]}], "origen": "motor"}
    lineage = [{"qDiscriminator": "lib://Datos/a.qvd"}, {"qDiscriminator": "RESIDENT A"},
               {"qDiscriminator": "https://docs.google.com/spreadsheets/d/XYZ/pub"},
               {"qDiscriminator": ODBC}]
    conexiones = [
        {"name": "Datos", "type": "folder", "connectionstring": UNC},
        {"name": "ERP", "type": "ODBC", "connectionstring": ODBC}]
    tareas = [proyectar_tarea({"name": "Recarga", "enabled": True, "extra": "no",
                               "operational": {"lastExecutionResult": {"status": 7}}})]
    qrs = {"owner": {"userDirectory": "DOM", USER_ID: "ana"}}
    return armar_inventario("g", {}, script, [], [], [], qrs=qrs, modelo=modelo, lineage=lineage,
                            conexiones_qrs=conexiones, tareas=tareas)


def test_armar_v2_completo():
    inv = _v2()
    assert validar(inv) == []
    assert inv["modelo_datos"]["tipo_inferido"] in TIPOS_MODELO
    assert inv["modelo_datos"]["tipo_inferido"] == "estrella"
    assert len(inv["linaje"]["lee"]) == 3 and inv["linaje"]["internas"]["resident"] == 1
    assert inv["linaje"]["escribe"][0]["destino"] == UNC + "\\salida.qvd"
    assert {c["nombre"] for c in inv["conexiones"]} == {"Datos"}
    assert inv["administracion"]["dueno"] == "DOM\\ana"
    assert inv["administracion"]["tarea_recarga"] == [
        {"nombre": "Recarga", "habilitada": True, "ultimo_estado": "FinishedSuccess"}]
    assert not {"modelo_datos", "linaje", "conexiones"} & set(inv["sin_dato"])


def test_odbc_no_llega_al_inventario():
    texto = json.dumps(_v2())
    assert "Q9" not in texto and "Server=srv" not in texto and "Driver=" not in texto


def test_conexion_sin_resolver_va_a_sin_dato():
    inv = armar_inventario("g", {}, "LOAD * FROM [lib://Otra/x.qvd];", [], [], [],
                           lineage=[], conexiones_qrs=[])
    assert inv["conexiones"] == [{"nombre": "Otra", "tipo": "desconocido", "ruta_real": None}]
    assert "1" in inv["sin_dato"]["conexiones.sin_resolver"]


def test_none_queda_none_con_razon():
    inv = armar_inventario("g", {}, "", [], [], [],
                           razones={"modelo_datos": "no se pudo leer (ErrorMotor)"})
    assert inv["modelo_datos"] is None and inv["linaje"] is None and inv["conexiones"] is None
    assert inv["sin_dato"]["modelo_datos"] == "no se pudo leer (ErrorMotor)"
    assert inv["sin_dato"]["linaje"] == "no se leyó"
    assert validar(inv) == []


def test_tareas_vacias_dan_razon_de_permiso():
    inv = armar_inventario("g", {}, "", [], [], [], tareas=[])
    assert inv["administracion"]["tarea_recarga"] is None
    assert "permiso" in inv["sin_dato"]["administracion.tarea_recarga"]
    assert "spike 0.3" in inv["sin_dato"]["administracion.tarea_recarga"]


def test_administracion_pasa_por_la_redaccion():
    inv = armar_inventario("g", {}, "", [], [], [], tareas=[{"nombre": "p" + "wd=Q8;", "habilitada": True, "ultimo_estado": None}])
    assert "Q8" not in json.dumps(inv)
    assert inv["redacciones"]["total"] >= 1


def test_aviso_sin_filas(tmp_path, monkeypatch, capsys):
    sin_filas = {"tablas": [{"nombre": "A", "campos": ["k"], "n_filas": None, "sintetica": False},
                            {"nombre": "B", "campos": ["k"], "n_filas": None, "sintetica": False}],
                 "llaves": [], "origen": "motor"}
    inv = armar_inventario("g", {}, "", [], [], [], modelo=sin_filas)
    assert inv["sin_dato"]["modelo_datos.n_filas"] == "ninguna tabla trae número de filas"
    assert validar(inv) == []
    con_filas = {**sin_filas, "tablas": [{**sin_filas["tablas"][0], "n_filas": 5}, sin_filas["tablas"][1]]}
    assert "modelo_datos.n_filas" not in armar_inventario(
        "g", {}, "", [], [], [], modelo=con_filas)["sin_dato"]
    assert "modelo_datos.n_filas" not in armar_inventario(
        "g", {}, "", [], [], [], modelo={"tablas": [], "llaves": [], "origen": "motor"})["sin_dato"]
    assert "modelo_datos.n_filas" not in armar_inventario("g", {}, "", [], [], [])["sin_dato"]
    _preparar(monkeypatch, lambda *a, **k: {})
    monkeypatch.setattr("herramientas.extraer_sense.leer_tablas", lambda *a, **k: sin_filas)
    assert main([GUID, "--salida", str(tmp_path)]) == 0
    captura = capsys.readouterr()
    assert "Aviso: ninguna tabla trae número de filas" in captura.err + captura.out


def test_main_modelo_falla_no_aborta(tmp_path, monkeypatch, capsys):
    _preparar(monkeypatch, lambda *a, **k: {})

    def falla(*a, **k):
        raise ErrorMotor("mensaje-del-servidor")
    monkeypatch.setattr("herramientas.extraer_sense.leer_tablas", falla)
    assert main([GUID, "--salida", str(tmp_path)]) == 0
    inv = json.loads((tmp_path / "extraccion.json").read_text(encoding="utf-8"))
    assert inv["modelo_datos"] is None and "ErrorMotor" in inv["sin_dato"]["modelo_datos"]
    assert "mensaje-del-servidor" not in json.dumps(inv)
    captura = capsys.readouterr()
    assert "mensaje-del-servidor" not in captura.err + captura.out
    assert validar(inv) == []


def test_main_sin_modelo_no_abre_sesion_con_datos(tmp_path, monkeypatch):
    _preparar(monkeypatch, lambda *a, **k: {})

    def no_debe_llamarse(*a, **k):
        raise AssertionError("abrió la sesión con datos")
    monkeypatch.setattr("herramientas.extraer_sense.leer_tablas", no_debe_llamarse)
    assert main([GUID, "--salida", str(tmp_path), "--sin-modelo"]) == 0
    inv = json.loads((tmp_path / "extraccion.json").read_text(encoding="utf-8"))
    assert inv["modelo_datos"] is None and "--sin-modelo" in inv["sin_dato"]["modelo_datos"]


def test_main_proyecta_qrs_y_no_filtra_el_crudo(tmp_path, monkeypatch, capsys):
    global CONEXIONES_FALSAS, TAREAS_FALSAS
    CONEXIONES_FALSAS = [
        {"name": "ERP", "type": "ODBC", "connectionstring": ODBC, "extra": "crudo-qrs"},
        {"name": "Datos", "type": "Folder", "connectionstring": UNC}]
    TAREAS_FALSAS = [{"name": "Recarga", "enabled": False, "id": "crudo-qrs",
                      "operational": {"lastExecutionResult": {"status": 8}}}]
    try:
        _preparar(monkeypatch, lambda *a, **k: {"owner": {"userDirectory": "D", USER_ID: "u",
                                                           "name": "crudo-qrs"}})
        assert main([GUID, "--salida", str(tmp_path)]) == 0
    finally:
        CONEXIONES_FALSAS, TAREAS_FALSAS = [], []
    texto = (tmp_path / "extraccion.json").read_text(encoding="utf-8")
    assert "crudo-qrs" not in texto and "Q9" not in texto
    inv = json.loads(texto)
    assert inv["administracion"]["dueno"] == "D\\u"
    assert inv["administracion"]["tarea_recarga"][0]["ultimo_estado"] == "FinishedFail"
    captura = capsys.readouterr()
    todo = captura.out + captura.err
    assert "Q9" not in todo and "crudo-qrs" not in todo
    assert "Modelo:" in captura.out and "Sin dato:" in captura.out


def test_main_tareas_y_conexiones_fallan_sin_abortar(tmp_path, monkeypatch, capsys):
    _preparar(monkeypatch, lambda *a, **k: {})

    def falla(servidor, sesion, ruta, params=None):
        if ruta.startswith("app/"):
            return {}
        raise requests.HTTPError("cuerpo-del-servidor")
    monkeypatch.setattr("herramientas.extraer_sense.qrs_get", falla)
    assert main([GUID, "--salida", str(tmp_path)]) == 0
    inv = json.loads((tmp_path / "extraccion.json").read_text(encoding="utf-8"))
    assert inv["conexiones"] is None and "HTTPError" in inv["sin_dato"]["conexiones"]
    assert "HTTPError" in inv["sin_dato"]["administracion.tarea_recarga"]
    captura = capsys.readouterr()
    assert "cuerpo-del-servidor" not in captura.err + captura.out + json.dumps(inv)


# --- variables: definición del script, nunca el valor de la recarga ---

def test_extraccion_sense_no_guarda_resultado_let():
    variables = [{"qName": "vHoy", "qDefinition": "98765", "qIsScriptCreated": True},
                 {"qName": "vColor", "qDefinition": "RGB(1,2,3)"},
                 {"qName": "vSuelta", "qDefinition": "4321", "qIsScriptCreated": True}]
    inv = armar_inventario("g", {}, "LET vHoy = Today();\r\n", variables, [], [])
    assert "98765" not in json.dumps(inv) and "4321" not in json.dumps(inv)
    por_nombre = {v["qName"]: v for v in inv["variables"]}
    assert por_nombre["vHoy"]["qDefinition"] == "Today()"
    assert por_nombre["vColor"]["origen_definicion"] == "interfaz"
    assert por_nombre["vSuelta"]["qDefinition"] is None
    assert inv["cobertura"]["variables"] == {"script": 1, "interfaz": 1, "sin_dato": 1,
                                             "asignaciones_multiples": 0}
    assert inv["version_extractor"] == "2.1.0"
    assert validar(inv) == []
