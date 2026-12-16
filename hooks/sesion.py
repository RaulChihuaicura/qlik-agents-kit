#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Hook SessionStart del plugin qlik-agents-kit.

Un plugin no tiene hook de instalación, así que en cada sesión este hook:
1. Prepara el entorno Python de las herramientas en ${CLAUDE_PLUGIN_DATA}/venv, que
   sobrevive a las actualizaciones del plugin. Instala requirements.txt solo cuando
   cambia su hash, y reescribe siempre el .pth que apunta a la raíz del plugin (esa raíz
   cambia con cada versión instalada).
2. Dentro de una carpeta de trabajo (la que tiene .qlik-agents-kit/config.json), escribe en
   .qlik-agents-kit/ las copias lider.md y reglas.md (el plugin está fuera de esa carpeta y leerlo
   pide permiso) e imprime
   el contexto: señal, modo de aprobación, rutas y las reglas del kit. Su salida estándar
   entra a la sesión como contexto. Si el marcador trae "lider": "a_pedido", el contexto no
   trae el lider ni las reglas: dice que se activan con /qlik-agents-kit:lider, que lee las
   copias. Las copias se escriben igual en los dos modos.

Siempre sale con 0: un fallo se informa en la salida, nunca bloquea la sesión.
"""
from __future__ import annotations

import hashlib
import json
import locale
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

RAIZ_PLUGIN = Path(os.path.abspath(__file__)).parent.parent
sys.path.insert(0, str(RAIZ_PLUGIN))

SENAL = "qlik-agents-kit: hooks activos"
PYTHON_MINIMO = (3, 12)

# La versión se comprueba antes de importar: con un Python viejo, config_kit ni compila.
ERROR_IMPORT = None
buscar_raiz = leer_config = None
if tuple(sys.version_info[:2]) >= PYTHON_MINIMO:
    try:
        from herramientas.config_kit import buscar_raiz, leer_config  # noqa: E402
    except Exception as _e:  # el hook nunca debe tumbar la sesión
        ERROR_IMPORT = f"{type(_e).__name__}: {_e}"


def _escribir_pth(ruta: Path, raiz_plugin: Path) -> None:
    """Escribe el .pth con la codificación que `site` usa al leerlo (la del sistema)."""
    texto = str(Path(raiz_plugin).resolve()) + "\n"
    try:
        ruta.write_bytes(texto.encode(locale.getpreferredencoding(False)))
    except (UnicodeEncodeError, LookupError):
        ruta.write_bytes(texto.encode("utf-8"))


def _cola(proceso) -> str:
    salida = (getattr(proceso, "stderr", "") or getattr(proceso, "stdout", "") or "").strip()
    return salida[-400:]


ENC = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace"}


def _mensaje_python_viejo() -> str:
    actual = ".".join(str(n) for n in sys.version_info[:3])
    return (
        f"El kit necesita Python 3.12 o superior y el hook corre con {actual}. "
        "No se creó el entorno de las herramientas."
    )


def _python_base_ausente(venv: Path) -> bool:
    """Si el `home` de pyvenv.cfg (la carpeta del Python base) ya no existe: Python desinstalado."""
    try:
        for linea in (venv / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace").splitlines():
            clave, _, valor = linea.partition("=")
            if clave.strip().lower() == "home" and valor.strip():
                return not Path(valor.strip()).is_dir()
    except OSError:
        pass
    return False


def asegurar_entorno(datos: Path, raiz_plugin: Path, correr=None) -> tuple[bool, str]:
    """Deja `datos/venv` listo para las herramientas. Devuelve (ok, mensaje)."""
    correr = correr or subprocess.run
    datos, raiz_plugin = Path(datos), Path(raiz_plugin)
    if tuple(sys.version_info[:2]) < PYTHON_MINIMO:
        return False, _mensaje_python_viejo()
    venv = datos / "venv"
    python_venv = venv / "Scripts" / "python.exe"

    def crear(limpiar: bool) -> str:
        datos.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, "-m", "venv"] + (["--clear"] if limpiar else []) + [str(venv)]
        r = correr(cmd, **ENC)
        return "" if r.returncode == 0 else f"No se pudo crear el venv de las herramientas: {_cola(r)}"

    def pth() -> None:
        sitio = venv / "Lib" / "site-packages"
        if sitio.is_dir():
            _escribir_pth(sitio / "qlik_agents_kit.pth", raiz_plugin)

    def con_venv(*args):
        # Un python.exe del venv que no arranca (OSError) cuenta como un pip roto.
        try:
            return correr([str(python_venv), "-m", "pip", *args], **ENC)
        except OSError as e:
            return SimpleNamespace(returncode=1, stdout="", stderr=f"{type(e).__name__}: {e}")

    def instalar():
        # Sin internet, pip reintenta 5 veces con 15 s cada una: una sola vez basta para saberlo.
        return con_venv("install", "--disable-pip-version-check", "--retries", "1", "--timeout", "15",
                        "-r", str(requisitos))

    archivo_hash = datos / "requirements.sha256"
    if not python_venv.is_file():
        error = crear(False)
        if error:
            return False, error
    elif _python_base_ausente(venv):
        # El Python base se desinstaló: el venv no arranca. Se recrea y se reinstala todo.
        error = crear(True)
        if error:
            return False, f"{error} Borra la carpeta {venv} y abre otra sesión."
        archivo_hash.unlink(missing_ok=True)
    pth()
    requisitos = raiz_plugin / "requirements.txt"
    if requisitos.is_file():
        hash_actual = hashlib.sha256(requisitos.read_bytes()).hexdigest()
        previo = archivo_hash.read_text(encoding="utf-8").strip() if archivo_hash.is_file() else ""
        if previo != hash_actual:
            r = instalar()
            if r.returncode != 0:
                # Si el propio pip está roto (venv a medias, Python base cambiado), se recrea una vez.
                sano = con_venv("--version")
                if sano.returncode != 0:
                    error = crear(True)
                    if error:
                        return False, f"{error} Borra la carpeta {venv} y abre otra sesión."
                    pth()
                    r = instalar()
            if r.returncode != 0:
                return False, (f"pip no pudo instalar requirements.txt: {_cola(r)} "
                               f"Si persiste, borra la carpeta {venv} y abre otra sesión.")
            archivo_hash.write_text(hash_actual + "\n", encoding="utf-8")
    return True, ""


def _version(raiz_plugin: Path) -> str:
    try:
        ruta = Path(raiz_plugin) / ".claude-plugin" / "plugin.json"
        return str(json.loads(ruta.read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError):
        return "desconocida"


def _mostrar(ruta) -> str:
    """La ruta que se muestra en el contexto y en las copias: absoluta y con barras normales,
    sin resolve(). En una unidad mapeada, resolve() cambia la letra por la ruta UNC y Claude
    Code pide permiso para leer fuera de la carpeta en cada sesión. resolve() queda para
    comparar y buscar."""
    return os.path.abspath(ruta).replace("\\", "/")


def _rutas(raiz_plugin: Path, datos: Path) -> tuple[str, str]:
    return _mostrar(raiz_plugin), _mostrar(datos)


def _raiz_visible(cwd, raiz: Path) -> Path:
    """La carpeta de trabajo tal como la ve la sesión (con su letra de unidad): se sube desde
    el cwd sin resolve(). Si así no aparece, queda la que encontró buscar_raiz."""
    try:
        carpeta = Path(os.path.abspath(cwd))
        if carpeta.is_file():
            carpeta = carpeta.parent
        for c in (carpeta, *carpeta.parents):
            if (c / ".qlik-agents-kit" / "config.json").is_file():
                return c
    except (OSError, ValueError):
        pass
    return raiz


def _sustituir(texto: str, raiz_plugin: Path, datos: Path) -> str:
    plugin, data = _rutas(raiz_plugin, datos)
    return texto.replace("${CLAUDE_PLUGIN_ROOT}", plugin).replace("${CLAUDE_PLUGIN_DATA}", data)


def _cuerpo(texto: str) -> str:
    """El agente sin su frontmatter."""
    if texto.startswith("---"):
        partes = texto.split("---", 2)
        if len(partes) == 3:
            return partes[2].lstrip("\r\n")
    return texto


COPIAS = ("lider.md", "reglas.md")


def escribir_copias(raiz_trabajo: Path, raiz_plugin: Path, datos: Path) -> str | None:
    """Deja en `.qlik-agents-kit/` las copias generadas del lider y de las reglas, con las
    variables del plugin ya reemplazadas, porque `Read` fuera de la carpeta de trabajo pide
    permiso. Solo escribe si el contenido cambió. Devuelve None, o el motivo si falló."""
    try:
        destino = Path(raiz_trabajo) / ".qlik-agents-kit"
        origenes = {
            "lider.md": _cuerpo((Path(raiz_plugin) / "agents" / "lider.md").read_text(encoding="utf-8")),
            "reglas.md": (Path(raiz_plugin) / "reglas.md").read_text(encoding="utf-8"),
        }
        for nombre, texto in origenes.items():
            nuevo = (f"<!-- Copia generada por qlik-agents-kit en cada sesión. No se edita: se reescribe. -->\n\n"
                     + _sustituir(texto, raiz_plugin, datos))
            ruta = destino / nombre
            if ruta.is_file() and ruta.read_bytes() == nuevo.encode("utf-8"):
                continue
            ruta.write_text(nuevo, encoding="utf-8", newline="\n")
    except Exception as e:  # la sesión no falla por una copia
        return f"{type(e).__name__}: {e}"
    _ignorar_copias(destino)
    return None


def _ignorar_copias(destino: Path) -> None:
    """Deja en `.qlik-agents-kit/.gitignore` las dos copias, para que la carpeta se pueda
    commitear sin ellas aunque la raíz no traiga el .gitignore del kit. Agrega al final solo
    las líneas que faltan, sin tocar lo demás. config.json no se ignora."""
    try:
        ruta = destino / ".gitignore"
        previo = ruta.read_bytes() if ruta.is_file() else b""
        presentes = {l.strip() for l in previo.decode("utf-8", "replace").splitlines()}
        faltan = [n for n in COPIAS if n not in presentes]
        if not faltan:
            return
        agregado = "".join(f"{n}\n" for n in faltan).encode("utf-8")
        if previo and not previo.endswith(b"\n"):
            agregado = b"\n" + agregado
        with open(ruta, "ab") as f:
            f.write(agregado)
    except Exception:  # un .gitignore que no se pudo escribir no detiene la sesión
        pass


A_PEDIDO = ("El lider del kit se activa a pedido: solo cuando la persona escriba `/qlik-agents-kit:lider`. "
            "Hasta entonces esta sesión no actúa como el lider ni lee sus archivos; "
            "los hooks de solo lectura siguen activos igual.")


def contexto(raiz_trabajo: Path, raiz_plugin: Path, datos: Path, copias: bool = False) -> str:
    """Con `"lider": "a_pedido"` en el marcador, un texto corto sin el lider ni las reglas: los
    carga el comando /qlik-agents-kit:lider. Sin el campo, o con el marcador inválido, el completo."""
    trabajo = _mostrar(raiz_trabajo)
    plugin, data = _rutas(raiz_plugin, datos)
    a_pedido = False
    try:
        config = leer_config(raiz_trabajo)
        modo = f"Modo de aprobación: {config['modo_aprobacion']}."
        a_pedido = config.get("lider", "siempre") == "a_pedido"
    except ValueError as e:
        modo = (f"El marcador de la carpeta no es válido ({e}). "
                "Díselo a la persona y pídele que lo corrija antes de seguir.")
    cabecera = [
        f"{SENAL} (versión {_version(raiz_plugin)}).",
        f"Carpeta de trabajo: {trabajo}. {modo}",
    ]
    rutas = [
        f"Donde un agente o documento del kit diga ${{CLAUDE_PLUGIN_ROOT}}, es {plugin}; "
        f"${{CLAUDE_PLUGIN_DATA}}, es {data}.",
        f'Las herramientas se invocan así: "{data}/venv/Scripts/python.exe" -m herramientas.<modulo>',
    ]
    if a_pedido:
        return "\n".join([*cabecera, A_PEDIDO, *rutas, ""])
    lider = f"{trabajo}/.qlik-agents-kit/lider.md" if copias else f"{plugin}/agents/lider.md"
    reglas = (Path(raiz_plugin) / "reglas.md").read_text(encoding="utf-8").strip()
    return "\n".join([
        *cabecera,
        f"Actúas como el `lider`: antes de responder, lee {lider}.",
        *rutas,
        reglas,
        "",
    ])


def _leer_evento() -> dict:
    try:
        crudo = sys.stdin.buffer.read() if hasattr(sys.stdin, "buffer") else sys.stdin.read().encode("utf-8")
        evento = json.loads(crudo.decode("utf-8-sig"))
        return evento if isinstance(evento, dict) else {}
    except Exception:
        return {}


def _imprimir(texto: str) -> None:
    datos = (texto if texto.endswith("\n") else texto + "\n").encode("utf-8")
    try:
        sys.stdout.buffer.write(datos)
        sys.stdout.buffer.flush()
    except AttributeError:
        sys.stdout.write(datos.decode("utf-8"))


def _salir(salida) -> int:
    try:
        if salida:
            _imprimir("\n".join(salida))
    except Exception:
        pass
    return 0


def main() -> int:
    avisos = []
    salida = []
    if tuple(sys.version_info[:2]) < PYTHON_MINIMO:
        return _salir([f"qlik-agents-kit: {_mensaje_python_viejo()}"])
    if ERROR_IMPORT:
        return _salir([f"qlik-agents-kit: no se pudo cargar herramientas.config_kit ({ERROR_IMPORT})."])
    try:
        cwd = _leer_evento().get("cwd") or os.getcwd()
        data = os.environ.get("CLAUDE_PLUGIN_DATA")
        if not data:
            avisos.append("qlik-agents-kit: falta CLAUDE_PLUGIN_DATA en el entorno del hook; "
                          "no se preparó el entorno de las herramientas.")
        else:
            try:
                ok, mensaje = asegurar_entorno(Path(data), RAIZ_PLUGIN)
                if not ok:
                    avisos.append(f"qlik-agents-kit: entorno sin preparar. {mensaje}")
            except Exception as e:  # el hook nunca debe tumbar la sesión
                avisos.append(f"qlik-agents-kit: entorno sin preparar. {type(e).__name__}: {e}")
        raiz = buscar_raiz(cwd)
        if raiz is not None and data:
            raiz = _raiz_visible(cwd, raiz)
            error_copias = escribir_copias(raiz, RAIZ_PLUGIN, Path(data))
            salida.append(contexto(raiz, RAIZ_PLUGIN, Path(data), copias=error_copias is None))
            if error_copias:
                avisos.append("qlik-agents-kit: no pude escribir las copias del lider y las reglas en "
                              f".qlik-agents-kit/ ({error_copias}). Leer el lider pedirá permiso.")
        salida.extend(avisos)
    except Exception as e:
        salida = [f"qlik-agents-kit: el hook de sesión falló. {type(e).__name__}: {e}"]
    return _salir(salida)


if __name__ == "__main__":
    sys.exit(main())
