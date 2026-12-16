import re

import pytest

from herramientas import qlik_sense
from herramientas.qlik_sense import (
    ErrorMotor,
    ErrorSesion,
    Motor,
    abrir_app,
    obtener_clave,
    qrs_get,
    ruta_identidad,
)


class WsFalso:
    def __init__(self, respuestas=None):
        self.enviados = []
        self.respuestas = list(respuestas or [])

    def send(self, texto):
        self.enviados.append(texto)

    def recv(self):
        return self.respuestas.pop(0)

    def close(self):
        pass


def motor_falso(respuestas=None):
    motor = Motor.__new__(Motor)
    motor.ws = WsFalso(respuestas)
    motor.siguiente = 0
    return motor


class KrFalso:
    def __init__(self, valor=None, falla=False, falla_guardar=False):
        self.valor = valor
        self.falla = falla
        self.falla_guardar = falla_guardar
        self.guardados = []

    def get_password(self, servicio, usuario):
        if self.falla:
            raise Exception("sin backend")
        return self.valor

    def set_password(self, servicio, usuario, clave):
        if self.falla_guardar:
            raise Exception("no se pudo")
        self.guardados.append((servicio, usuario, clave))


def pedir_falso(llamadas, valor):
    def pedir(texto):
        llamadas.append(texto)
        return valor

    return pedir


def test_metodo_de_escritura_no_se_envia():
    motor = motor_falso()
    with pytest.raises(ErrorMotor) as exc:
        motor.llamar(1, "Set" + "Script")
    assert "Set" + "Script" in str(exc.value)
    assert "solo lectura" in str(exc.value)
    assert motor.ws.enviados == []


def test_metodo_de_lectura_se_envia_y_devuelve_resultado():
    motor = motor_falso(['{"id": 1, "result": {"qScript": "x"}}'])
    assert motor.llamar(5, "GetScript") == {"qScript": "x"}
    assert len(motor.ws.enviados) == 1


def test_error_del_motor_levanta_error_motor():
    motor = motor_falso(['{"id": 1, "error": {"message": "falla"}}'])
    with pytest.raises(ErrorMotor):
        motor.llamar(5, "GetScript")


def test_obtener_clave_usa_keyring():
    llamadas = []
    kr = KrFalso(valor="k")
    clave = obtener_clave("srv", "u", pedir=pedir_falso(llamadas, "otra"), kr=kr)
    assert clave == "k"
    assert llamadas == []


def test_obtener_clave_cae_a_getpass_si_keyring_falla():
    llamadas = []
    kr = KrFalso(falla=True)
    clave = obtener_clave("srv", "u", pedir=pedir_falso(llamadas, "pedida"), kr=kr)
    assert clave == "pedida"
    assert len(llamadas) == 1


def test_obtener_clave_cae_a_getpass_si_no_hay_valor():
    llamadas = []
    kr = KrFalso(valor=None)
    assert obtener_clave("srv", "u", pedir=pedir_falso(llamadas, "p"), kr=kr) == "p"
    assert len(llamadas) == 1


def test_guardar_clave_llama_set_password():
    kr = KrFalso(valor=None)
    obtener_clave("srv", "u", guardar=True, pedir=pedir_falso([], "nueva"), kr=kr)
    assert kr.guardados == [("kit-qlik:srv", "u", "nueva")]


def test_no_guarda_si_la_clave_vino_del_keyring():
    kr = KrFalso(valor="k")
    obtener_clave("srv", "u", guardar=True, pedir=pedir_falso([], "x"), kr=kr)
    assert kr.guardados == []


def test_guardar_ignora_error_y_avisa_sin_mostrar_la_clave(capsys):
    kr = KrFalso(valor=None, falla_guardar=True)
    clave = obtener_clave("srv", "u", guardar=True, pedir=pedir_falso([], "secreto-z"), kr=kr)
    assert clave == "secreto-z"
    salida = capsys.readouterr()
    assert "secreto-z" not in salida.out + salida.err
    assert "no se pudo guardar" in (salida.out + salida.err).lower()


class SesionFalsa:
    def __init__(self):
        self.llamadas = []

    def get(self, url, **kwargs):
        self.llamadas.append(("GET", url, kwargs))
        return RespuestaFalsa()

    def post(self, *a, **k):
        raise AssertionError("qrs_get no debe usar POST")


class RespuestaFalsa:
    def raise_for_status(self):
        pass

    def json(self):
        return [{"id": "a"}]


def test_qrs_get_es_get_con_xrfkey():
    sesion = SesionFalsa()
    datos = qrs_get("srv", sesion, "/app/full", params={"filter": "name eq 'x'"})
    assert datos == [{"id": "a"}]
    metodo, url, kwargs = sesion.llamadas[0]
    assert metodo == "GET"
    assert url == "https://srv/qrs/app/full"
    clave = kwargs["params"]["xrfkey"]
    assert re.fullmatch(r"[A-Za-z0-9]{16}", clave)
    assert kwargs["headers"]["X-Qlik-Xrfkey"] == clave
    assert kwargs["params"]["filter"] == "name eq 'x'"


def test_abrir_app_usa_qnodata_y_devuelve_handle():
    motor = motor_falso(['{"id": 1, "result": {"qReturn": {"qHandle": 7}}}'])
    assert abrir_app(motor, "abc") == 7
    import json

    enviado = json.loads(motor.ws.enviados[0])
    assert enviado["method"] == "OpenDoc"
    assert enviado["params"] == {"qDocName": "abc", "qNoData": True}


LOGIN_OK = "https://srv/internal_forms_authentication/?targetId=abc"
_CLAVE = "Zz" + "9x"


class CookieFalsa:
    def __init__(self, name):
        self.name = name
        self.value = "v"


class SesionLogin:
    def __init__(self, location=LOGIN_OK, cookies=(), falla=None):
        self.location = location
        self.cookies = list(cookies)
        self.falla = falla
        self.posts = []

    def get(self, url, **kwargs):
        if self.falla:
            raise self.falla
        return type("R", (), {"headers": {"Location": self.location}, "status_code": 302})()

    def post(self, url, **kwargs):
        if self.falla:
            raise self.falla
        self.posts.append((url, kwargs))


def sesion_con(monkeypatch, falsa):
    monkeypatch.setattr(qlik_sense.requests, "Session", lambda: falsa)
    return falsa


def test_login_ok_devuelve_la_sesion(monkeypatch):
    falsa = sesion_con(monkeypatch, SesionLogin(cookies=[CookieFalsa("X-Qlik-Session-x")]))
    assert qlik_sense.iniciar_sesion("srv", "d\\u", _CLAVE) is falsa
    assert len(falsa.posts) == 1


def test_sin_redireccion_al_formulario_levanta_error_sesion(monkeypatch):
    falsa = sesion_con(monkeypatch, SesionLogin(location="https://srv/hub/"))
    with pytest.raises(ErrorSesion) as exc:
        qlik_sense.iniciar_sesion("srv", "u", _CLAVE)
    assert _CLAVE not in str(exc.value)
    assert falsa.posts == []


def test_login_sin_cookie_de_sesion_levanta_error_sesion(monkeypatch):
    sesion_con(monkeypatch, SesionLogin())
    with pytest.raises(ErrorSesion) as exc:
        qlik_sense.iniciar_sesion("srv", "u", _CLAVE)
    assert _CLAVE not in str(exc.value)


def test_error_de_red_se_envuelve_en_error_sesion(monkeypatch):
    sesion_con(monkeypatch, SesionLogin(falla=qlik_sense.requests.ConnectionError("boom " + _CLAVE)))
    with pytest.raises(ErrorSesion) as exc:
        qlik_sense.iniciar_sesion("srv", "u", _CLAVE)
    assert _CLAVE not in str(exc.value)


@pytest.mark.parametrize("destino", [
    "https://otro.host/internal_forms_authentication/?x=1",
    "http://srv/internal_forms_authentication/?x=1",
])
def test_no_envia_la_clave_a_otro_host_ni_por_http(monkeypatch, destino):
    falsa = sesion_con(monkeypatch, SesionLogin(location=destino, cookies=[CookieFalsa("X-Qlik-Session-x")]))
    with pytest.raises(ErrorSesion) as exc:
        qlik_sense.iniciar_sesion("srv", "u", _CLAVE)
    assert _CLAVE not in str(exc.value)
    assert falsa.posts == []


def test_opendoc_fuerza_qnodata_aunque_se_pida_otra_cosa():
    import json

    motor = motor_falso(['{"id": 1, "result": {}}', '{"id": 2, "result": {}}'])
    motor.llamar(-1, "OpenDoc", {"qDocName": "x"})
    motor.llamar(-1, "OpenDoc", {"qDocName": "x", "qNoData": False})
    for texto in motor.ws.enviados:
        assert json.loads(texto)["params"]["qNoData"] is True


def test_motor_con_with_cierra_al_salir():
    cierres = []
    motor = motor_falso()
    motor.ws.close = lambda: cierres.append(1)
    with motor as m:
        assert m is motor
    assert cierres == [1]


def test_respuesta_sin_result_ni_error_levanta_error_motor():
    motor = motor_falso(['{"id": 1}'])
    with pytest.raises(ErrorMotor):
        motor.llamar(5, "GetScript")


def test_ruta_identidad():
    ruta = ruta_identidad("abc")
    assert re.fullmatch(r"abc/identity/extractor-[0-9a-f]{8}", ruta)


# --- Sesión del modelo de datos (con datos, lista blanca de dos métodos) ---

def motor_modelo_falso(respuestas=None):
    motor = qlik_sense.MotorModelo.__new__(qlik_sense.MotorModelo)
    motor.ws = WsFalso(respuestas)
    motor.siguiente = 0
    return motor


def test_motor_modelo_no_llama_get_layout():
    motor = motor_modelo_falso()
    for metodo in ("GetLayout", "GetProperties"):
        with pytest.raises(ErrorMotor):
            motor.llamar(1, metodo)
    assert motor.ws.enviados == []


def test_motor_modelo_abre_con_datos():
    import json
    motor = motor_modelo_falso([json.dumps({"id": 1, "result": {"qReturn": {"qHandle": 1}}})])
    motor.llamar(-1, "OpenDoc", {"qDocName": "x"})
    enviado = json.loads(motor.ws.enviados[0])
    assert "qNoData" not in enviado["params"]


def test_motor_base_sigue_sin_datos():
    import json
    motor = motor_falso([json.dumps({"id": 1, "result": {"qReturn": {"qHandle": 1}}})])
    motor.llamar(-1, "OpenDoc", {"qDocName": "x"})
    assert json.loads(motor.ws.enviados[0])["params"]["qNoData"] is True


def test_ruta_identidad_con_rol():
    assert "/identity/modelo-" in ruta_identidad("app1", "modelo")
    assert "/identity/extractor-" in ruta_identidad("app1")


class MotorModeloRegistro:
    instancias = []
    falla_tablas = False

    def __init__(self, servidor, ruta, sesion):
        self.ruta = ruta
        self.llamadas = []
        self.cerrado = False
        MotorModeloRegistro.instancias.append(self)

    def llamar(self, handle, metodo, params=None):
        self.llamadas.append((metodo, params))
        if metodo == "OpenDoc":
            return {"qReturn": {"qHandle": 7}}
        if self.falla_tablas:
            raise ErrorMotor("GetTablesAndKeys: boom")
        return {"qtr": [{"qName": "T", "qNoOfRows": 3, "qFields": [{"qName": "a"}]}], "qk": []}

    def cerrar(self):
        self.cerrado = True


def test_leer_tablas_llama_solo_dos_metodos_y_cierra(monkeypatch):
    MotorModeloRegistro.instancias = []
    MotorModeloRegistro.falla_tablas = False
    monkeypatch.setattr(qlik_sense, "MotorModelo", MotorModeloRegistro)
    modelo = qlik_sense.leer_tablas("srv", object(), "app1")
    m = MotorModeloRegistro.instancias[0]
    assert [c[0] for c in m.llamadas] == ["OpenDoc", "GetTablesAndKeys"]
    assert "qNoData" not in (m.llamadas[0][1] or {})
    assert m.llamadas[1][1] == qlik_sense.PARAMS_TABLAS
    assert "/identity/modelo-" in m.ruta
    assert m.cerrado
    assert modelo["tablas"][0]["nombre"] == "T"


def test_leer_tablas_cierra_aunque_falle(monkeypatch):
    MotorModeloRegistro.instancias = []
    MotorModeloRegistro.falla_tablas = True
    monkeypatch.setattr(qlik_sense, "MotorModelo", MotorModeloRegistro)
    with pytest.raises(ErrorMotor):
        qlik_sense.leer_tablas("srv", object(), "app1")
    assert MotorModeloRegistro.instancias[0].cerrado
    MotorModeloRegistro.falla_tablas = False
