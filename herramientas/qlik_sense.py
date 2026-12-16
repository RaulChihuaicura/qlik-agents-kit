"""Conexión de solo lectura a Qlik Sense Enterprise (motor por websocket y QRS por GET).

Solo lectura por construcción: `Motor.llamar` rechaza cualquier método que no esté en
METODOS_LECTURA antes de armar el mensaje, y `qrs_get` solo emite GET. Las apps se abren
SIN DATOS (qNoData), así que no se traen filas.

La contraseña sale de keyring (Administrador de credenciales de Windows) o se pide con
getpass. No se muestra, no se imprime y no se escribe en ningún archivo.
"""

import getpass
import json
import secrets
import ssl
import string
import uuid
from urllib.parse import quote

import keyring
import requests
import websocket

METODOS_LECTURA = frozenset({
    "OpenDoc", "GetScript", "GetAllInfos", "GetObject", "GetMeasure", "GetDimension",
    "GetVariableById", "GetProperties", "GetLayout", "GetAppProperties", "GetAppLayout",
    "CreateSessionObject", "DestroySessionObject", "GetLineage", "GetTablesAndKeys",
    "GetDocList",
})

# La sesión del modelo de datos abre con datos y solo puede llamar estos dos métodos.
METODOS_MODELO = frozenset({"OpenDoc", "GetTablesAndKeys"})

PARAMS_TABLAS = {
    "qWindowSize": {"qcx": 1000, "qcy": 1000},
    "qNullSize": {"qcx": 0, "qcy": 0},
    "qCellHeight": 0,
    "qSyntheticMode": False,
    "qIncludeSysVars": False,
}


class ErrorMotor(Exception):
    pass


class ErrorSesion(Exception):
    """Falla al iniciar sesión en Qlik Sense (red, redirección inesperada o login rechazado)."""


def obtener_clave(servidor: str, usuario: str, guardar: bool = False,
                  pedir=getpass.getpass, kr=keyring) -> str:
    """Devuelve la contraseña: del keyring si está, o pedida sin mostrarla."""
    servicio = f"kit-qlik:{servidor}"
    try:
        clave = kr.get_password(servicio, usuario)
    except Exception:
        clave = None
    if clave:
        return clave
    clave = pedir("Contraseña (no se muestra): ")
    if guardar:
        try:
            kr.set_password(servicio, usuario, clave)
        except Exception:
            print("No se pudo guardar la contraseña en el Administrador de credenciales.")
    return clave


def iniciar_sesion(servidor: str, usuario: str, clave: str) -> requests.Session:
    """Inicia sesión por el formulario interno. Levanta ErrorSesion ante cualquier falla;
    los mensajes nunca incluyen la contraseña."""
    sesion = requests.Session()
    try:
        inicio = sesion.get(f"https://{servidor}/hub/", allow_redirects=False, timeout=30)
        login = inicio.headers.get("Location", "")
        if "internal_forms_authentication" not in login:
            raise ErrorSesion(f"El servidor no redirigió al formulario de login (HTTP {inicio.status_code}).")
        if not login.startswith(f"https://{servidor}/"):
            raise ErrorSesion("El formulario de login apunta a otro servidor; no se envía la contraseña.")
        sesion.post(login, data={"username": usuario, "pwd": clave}, timeout=30)  # escaner: permitir
    except requests.RequestException as e:
        raise ErrorSesion(f"No se pudo contactar al servidor ({type(e).__name__}).") from None
    if not any(c.name.startswith("X-Qlik-Session") for c in sesion.cookies):
        raise ErrorSesion("Login rechazado: revise usuario (dominio\\usuario) y contraseña.")
    return sesion


class Motor:
    """Cliente JSON-RPC mínimo del motor de Qlik sobre websocket, de solo lectura."""

    PERMITIDOS = METODOS_LECTURA
    CON_DATOS = False

    def __init__(self, servidor: str, ruta: str, sesion: requests.Session):
        cookies = "; ".join(f"{c.name}={c.value}" for c in sesion.cookies)
        self.ws = websocket.create_connection(
            f"wss://{servidor}/app/{quote(ruta)}",
            header=[f"Origin: https://{servidor}"],
            cookie=cookies,
            timeout=120,
            sslopt={"cert_reqs": ssl.CERT_REQUIRED},
        )
        self.siguiente = 0

    def llamar(self, handle: int, metodo: str, params=None):
        if metodo not in self.PERMITIDOS:
            raise ErrorMotor(f"{metodo}: método no permitido, el kit es de solo lectura.")
        params = dict(params) if params is not None else {}
        if metodo == "OpenDoc" and not self.CON_DATOS:
            params["qNoData"] = True  # salvo la sesión del modelo, el kit nunca abre datos
        self.siguiente += 1
        mensaje = {"jsonrpc": "2.0", "id": self.siguiente, "handle": handle,
                   "method": metodo, "params": params}
        self.ws.send(json.dumps(mensaje))
        while True:
            respuesta = json.loads(self.ws.recv())
            if respuesta.get("id") != self.siguiente:
                continue  # notificaciones del motor (OnConnected, cambios de sesión)
            if "error" in respuesta:
                raise ErrorMotor(f"{metodo}: {respuesta['error'].get('message')} "
                                 f"{respuesta['error'].get('parameter', '')}")
            if "result" not in respuesta:
                raise ErrorMotor(f"{metodo}: respuesta sin result ni error.")
            return respuesta["result"]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.cerrar()

    def cerrar(self):
        self.ws.close()


class MotorModelo(Motor):
    """Sesión aparte que abre la app CON datos para leer el modelo; solo OpenDoc y GetTablesAndKeys."""

    PERMITIDOS = METODOS_MODELO
    CON_DATOS = True


def ruta_identidad(app_id: str, rol: str = "extractor") -> str:
    """Sesión de motor propia: evita 'App already open in different mode' si la app
    está abierta con datos en el navegador."""
    return f"{app_id}/identity/{rol}-{uuid.uuid4().hex[:8]}"


def abrir_app(motor: Motor, app_id: str) -> int:
    """Abre la app sin datos y devuelve el handle del documento."""
    return motor.llamar(-1, "OpenDoc", {"qDocName": app_id, "qNoData": True})["qReturn"]["qHandle"]


def propiedades(motor: Motor, doc: int, info: dict) -> dict:
    tipo, ident = info["qType"], info["qId"]
    obtener = {"measure": "GetMeasure", "dimension": "GetDimension", "variable": "GetVariableById"}.get(tipo, "GetObject")
    handle = motor.llamar(doc, obtener, {"qId": ident})["qReturn"]["qHandle"]
    return motor.llamar(handle, "GetProperties")["qProp"]


def variables(motor: Motor, doc: int) -> list:
    """Lista de variables vía un objeto de sesión: no se guarda en la app."""
    definicion = {"qInfo": {"qType": "VariableList"},
                  "qVariableListDef": {"qType": "variable", "qShowReserved": False, "qShowConfig": False,
                                       "qData": {"tags": "/tags"}}}
    handle = motor.llamar(doc, "CreateSessionObject", {"qProp": definicion})["qReturn"]["qHandle"]
    return motor.llamar(handle, "GetLayout")["qLayout"]["qVariableList"]["qItems"]


def qrs_get(servidor: str, sesion: requests.Session, ruta: str, params=None):
    """Consulta a la QRS. Siempre GET, con xrfkey en la query y en el header."""
    xrfkey = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(16))
    consulta = dict(params or {})
    consulta["xrfkey"] = xrfkey
    respuesta = sesion.get(
        f"https://{servidor}/qrs/{ruta.lstrip('/')}",
        params=consulta,
        headers={"X-Qlik-Xrfkey": xrfkey},
        timeout=60,
    )
    respuesta.raise_for_status()
    return respuesta.json()


def leer_tablas(servidor: str, sesion: requests.Session, app_id: str) -> dict:
    """Modelo de datos (tablas y llaves) por una sesión con datos; devuelve solo la proyección."""
    from herramientas.modelo import proyectar_tablas

    motor = MotorModelo(servidor, ruta_identidad(app_id, "modelo"), sesion)
    try:
        doc = motor.llamar(-1, "OpenDoc", {"qDocName": app_id})["qReturn"]["qHandle"]
        respuesta = motor.llamar(doc, "GetTablesAndKeys", PARAMS_TABLAS)
    finally:
        motor.cerrar()
    return proyectar_tablas(respuesta)
