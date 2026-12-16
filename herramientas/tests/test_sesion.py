"""Hook SessionStart: entorno en CLAUDE_PLUGIN_DATA y contexto con las reglas del kit."""
import hashlib
import importlib.util
import io
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

RAIZ = Path(__file__).resolve().parents[2]
HOOK = RAIZ / "hooks" / "sesion.py"
MARCADOR = Path(".qlik-agents-kit") / "config.json"

_spec = importlib.util.spec_from_file_location("sesion_hook", HOOK)
sesion = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sesion)


def _falso(pip_rc=0, venv_rc=0, version_rc=0, pip_rc_tras_clear=None):
    """`correr` falso: registra las llamadas y, para `-m venv`, deja la estructura del venv."""
    llamadas = []

    def correr(cmd, **kw):
        llamadas.append([str(c) for c in cmd])
        if "venv" in cmd[:3] and cmd[1:3] == ["-m", "venv"]:
            if venv_rc == 0:
                destino = Path(cmd[-1])
                (destino / "Lib" / "site-packages").mkdir(parents=True, exist_ok=True)
                (destino / "Scripts").mkdir(parents=True, exist_ok=True)
                (destino / "Scripts" / "python.exe").write_text("", encoding="utf-8")
            return SimpleNamespace(returncode=venv_rc, stdout="", stderr="venv roto" if venv_rc else "")
        if "pip" in cmd and "--version" in cmd:
            return SimpleNamespace(returncode=version_rc, stdout="", stderr="No module named pip" if version_rc else "")
        if "pip" in cmd:
            rc = pip_rc
            if pip_rc_tras_clear is not None and any("--clear" in c for c in llamadas):
                rc = pip_rc_tras_clear
            return SimpleNamespace(returncode=rc, stdout="", stderr="no hay red" if rc else "")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    correr.llamadas = llamadas
    return correr


def _plugin(tmp_path, nombre="plugin"):
    p = tmp_path / nombre
    p.mkdir()
    (p / "requirements.txt").write_text("pytest==9.2.0\n", encoding="utf-8")
    (p / "reglas.md").write_text((RAIZ / "reglas.md").read_text(encoding="utf-8"), encoding="utf-8")
    return p


def _usa(llamadas, palabra):
    return [c for c in llamadas if palabra in c]


@pytest.fixture
def trabajo(tmp_path):
    t = tmp_path / "trabajo"
    (t / MARCADOR).parent.mkdir(parents=True)
    (t / MARCADOR).write_text('{"version": 1, "modo_aprobacion": "pr"}', encoding="utf-8")
    return t


def test_primera_vez_crea_venv_instala_y_guarda_hash(tmp_path):
    datos, plugin = tmp_path / "datos", _plugin(tmp_path)
    correr = _falso()
    ok, msg = sesion.asegurar_entorno(datos, plugin, correr=correr)
    assert ok, msg
    assert len(_usa(correr.llamadas, "venv")) == 1
    assert len(_usa(correr.llamadas, "pip")) == 1
    esperado = hashlib.sha256((plugin / "requirements.txt").read_bytes()).hexdigest()
    assert (datos / "requirements.sha256").read_text(encoding="utf-8").strip() == esperado


def test_mismo_hash_no_reinstala(tmp_path):
    datos, plugin = tmp_path / "datos", _plugin(tmp_path)
    sesion.asegurar_entorno(datos, plugin, correr=_falso())
    correr = _falso()
    ok, _ = sesion.asegurar_entorno(datos, plugin, correr=correr)
    assert ok
    assert not _usa(correr.llamadas, "pip")
    assert not _usa(correr.llamadas, "venv")


def test_cambio_de_requirements_reinstala(tmp_path):
    datos, plugin = tmp_path / "datos", _plugin(tmp_path)
    sesion.asegurar_entorno(datos, plugin, correr=_falso())
    (plugin / "requirements.txt").write_text("pytest==9.2.1\n", encoding="utf-8")
    correr = _falso()
    sesion.asegurar_entorno(datos, plugin, correr=correr)
    assert len(_usa(correr.llamadas, "pip")) == 1


def test_pip_falla_no_guarda_hash_y_lo_dice(tmp_path):
    datos, plugin = tmp_path / "datos", _plugin(tmp_path)
    ok, msg = sesion.asegurar_entorno(datos, plugin, correr=_falso(pip_rc=1))
    assert not ok and "pip" in msg and not (datos / "requirements.sha256").exists()


def test_venv_falla_lo_dice_y_no_sigue(tmp_path):
    datos, plugin = tmp_path / "datos", _plugin(tmp_path)
    correr = _falso(venv_rc=1)
    ok, msg = sesion.asegurar_entorno(datos, plugin, correr=correr)
    assert not ok and "venv" in msg
    assert not _usa(correr.llamadas, "pip")


def test_python_viejo_no_crea_nada(tmp_path, monkeypatch):
    datos, plugin = tmp_path / "datos", _plugin(tmp_path)
    monkeypatch.setattr(sesion.sys, "version_info", (3, 11, 9, "final", 0))
    correr = _falso()
    ok, msg = sesion.asegurar_entorno(datos, plugin, correr=correr)
    assert not ok and "3.12" in msg
    assert correr.llamadas == [] and not datos.exists()


def test_pth_apunta_a_la_raiz_nueva_tras_actualizar(tmp_path):
    datos = tmp_path / "datos"
    v1, v2 = _plugin(tmp_path, "v1"), _plugin(tmp_path, "v2")
    sesion.asegurar_entorno(datos, v1, correr=_falso())
    pth = datos / "venv" / "Lib" / "site-packages" / "qlik_agents_kit.pth"
    assert pth.read_text(encoding="utf-8").strip() == str(v1.resolve())
    sesion.asegurar_entorno(datos, v2, correr=_falso())
    assert pth.read_text(encoding="utf-8").strip() == str(v2.resolve())


def test_contexto_trae_senal_modo_y_rutas_absolutas(trabajo, tmp_path):
    plugin, datos = _plugin(tmp_path), tmp_path / "datos"
    texto = sesion.contexto(trabajo, plugin, datos)
    assert texto.splitlines()[0].startswith(sesion.SENAL)
    assert "Modo de aprobación: pr" in texto
    assert plugin.resolve().as_posix() + "/agents/lider.md" in texto
    assert datos.resolve().as_posix() + "/venv/Scripts/python.exe" in texto
    assert trabajo.resolve().as_posix() in texto
    assert "Nada llega a main" not in texto and "## Reglas que no se negocian" in texto


def test_contexto_corto(trabajo, tmp_path):
    assert len(sesion.contexto(trabajo, RAIZ, tmp_path / "datos")) < 8000


def test_contexto_con_marcador_invalido_lo_dice(tmp_path):
    t = tmp_path / "t"
    (t / MARCADOR).parent.mkdir(parents=True)
    (t / MARCADOR).write_text("{no es json", encoding="utf-8")
    texto = sesion.contexto(t, RAIZ, tmp_path / "datos")
    assert "no es un JSON válido" in texto and "## Reglas que no se negocian" in texto


def test_reglas_sin_variables_sin_resolver():
    reglas = (RAIZ / "reglas.md").read_text(encoding="utf-8")
    assert "${" not in reglas and ".venv" not in reglas


def test_ruta_con_espacio_y_tilde(tmp_path, trabajo):
    datos = tmp_path / "Raíz con espacio" / "datos"
    texto = sesion.contexto(trabajo, RAIZ, datos)
    comando = datos.resolve().as_posix() + "/venv/Scripts/python.exe"
    assert f'"{comando}" -m herramientas.' in texto


def _ejecutar(monkeypatch, capsys, cwd, datos, entorno=(True, "")):
    evento = json.dumps({"cwd": str(cwd), "session_id": "x", "source": "startup"}).encode("utf-8")
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(evento), encoding="utf-8"))
    if datos is None:
        monkeypatch.delenv("CLAUDE_PLUGIN_DATA", raising=False)
    else:
        monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(datos))
    if isinstance(entorno, Exception):
        def falso(*a, **k):
            raise entorno
    else:
        def falso(*a, **k):
            return entorno
    monkeypatch.setattr(sesion, "asegurar_entorno", falso)
    rc = sesion.main()
    return rc, capsys.readouterr().out


def test_main_fuera_de_trabajo_no_imprime_contexto(tmp_path, monkeypatch, capsys):
    rc, out = _ejecutar(monkeypatch, capsys, tmp_path, tmp_path / "datos")
    assert rc == 0 and sesion.SENAL not in out and out.strip() == ""


def test_main_fuera_de_trabajo_informa_fallo_del_entorno(tmp_path, monkeypatch, capsys):
    rc, out = _ejecutar(monkeypatch, capsys, tmp_path, tmp_path / "datos", entorno=(False, "pip falló"))
    assert rc == 0 and "pip falló" in out and sesion.SENAL not in out


def test_main_dentro_de_trabajo_imprime_contexto(trabajo, tmp_path, monkeypatch, capsys):
    rc, out = _ejecutar(monkeypatch, capsys, trabajo / "sub", tmp_path / "datos")
    assert rc == 0 and out.startswith(sesion.SENAL)


def test_main_siempre_sale_con_0_aunque_falle_el_entorno(trabajo, tmp_path, monkeypatch, capsys):
    rc, out = _ejecutar(monkeypatch, capsys, trabajo, tmp_path / "datos", entorno=RuntimeError("boom"))
    assert rc == 0 and "boom" in out and sesion.SENAL in out


def test_main_sin_plugin_data_lo_dice_y_sale_con_0(trabajo, monkeypatch, capsys):
    rc, out = _ejecutar(monkeypatch, capsys, trabajo, None)
    assert rc == 0 and "CLAUDE_PLUGIN_DATA" in out


def test_hooks_json_registra_sessionstart():
    hooks = json.loads((RAIZ / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    assert "PreToolUse" in hooks
    h = hooks["SessionStart"][0]["hooks"][0]
    assert h["command"] == 'python "${CLAUDE_PLUGIN_ROOT}/hooks/sesion.py"' and h["timeout"] == 600


def test_pip_roto_recrea_el_venv_una_vez_y_se_recupera(tmp_path):
    datos, plugin = tmp_path / "datos", _plugin(tmp_path)
    correr = _falso(pip_rc=1, version_rc=1, pip_rc_tras_clear=0)
    ok, msg = sesion.asegurar_entorno(datos, plugin, correr=correr)
    assert ok, msg
    assert len([c for c in correr.llamadas if "--clear" in c]) == 1
    assert (datos / "requirements.sha256").exists()


def test_pip_sigue_roto_tras_recrear_nombra_la_carpeta_a_borrar(tmp_path):
    datos, plugin = tmp_path / "datos", _plugin(tmp_path)
    correr = _falso(pip_rc=1, version_rc=1)
    ok, msg = sesion.asegurar_entorno(datos, plugin, correr=correr)
    assert not ok and str(datos / "venv") in msg and "borra" in msg.lower()
    assert len([c for c in correr.llamadas if "--clear" in c]) == 1
    assert not (datos / "requirements.sha256").exists()


def test_pip_falla_con_pip_sano_no_recrea(tmp_path):
    datos, plugin = tmp_path / "datos", _plugin(tmp_path)
    correr = _falso(pip_rc=1)
    sesion.asegurar_entorno(datos, plugin, correr=correr)
    assert not [c for c in correr.llamadas if "--clear" in c]


def test_subprocesos_se_decodifican_en_utf8_tolerante(tmp_path):
    datos, plugin = tmp_path / "datos", _plugin(tmp_path)
    vistos = []
    base = _falso()

    def correr(cmd, **kw):
        vistos.append(kw)
        return base(cmd, **kw)

    sesion.asegurar_entorno(datos, plugin, correr=correr)
    assert vistos and all(k.get("encoding") == "utf-8" and k.get("errors") == "replace" for k in vistos)


def _correr_script(script, entorno_extra=None, cwd=None, stdin=b"{}"):
    import os
    import subprocess
    env = dict(os.environ, **(entorno_extra or {}))
    return subprocess.run([sys.executable, *script], input=stdin, capture_output=True, env=env, cwd=cwd)


def test_python_viejo_sale_con_0_y_lo_dice():
    codigo = (
        "import sys, runpy; sys.version_info = (3, 8, 0, 'final', 0); "
        "runpy.run_path(sys.argv[1], run_name='__main__')"
    )
    r = _correr_script(["-c", codigo, str(HOOK)])
    assert r.returncode == 0, r.stderr
    assert b"3.12" in r.stdout and b"3.8.0" in r.stdout
    assert r.stdout.startswith(b"qlik-agents-kit: ")


def test_import_roto_sale_con_0_y_lo_dice(tmp_path):
    copia = tmp_path / "plugin" / "hooks"
    copia.mkdir(parents=True)
    (copia / "sesion.py").write_text(HOOK.read_text(encoding="utf-8"), encoding="utf-8")
    r = _correr_script([str(copia / "sesion.py")])
    assert r.returncode == 0, r.stderr
    assert "config_kit".encode() in r.stdout


# --- Copias del lider y las reglas dentro de la carpeta de trabajo ---------------------
# El plugin vive fuera de la carpeta de trabajo y `Read` fuera de ella pide permiso, asi que
# el hook deja dos copias generadas en .qlik-agents-kit/. No se meten en el contexto: medido en
# Claude Code 2.1.331, el stdout del hook entra completo con 9.132 caracteres y con 9.984
# queda en un archivo con una vista previa de 2 KB.
COPIAS = ("lider.md", "reglas.md")


def _copia(trabajo, nombre):
    return trabajo / ".qlik-agents-kit" / nombre


def test_main_dentro_de_trabajo_escribe_las_copias(trabajo, tmp_path, monkeypatch, capsys):
    datos = tmp_path / "datos"
    rc, _ = _ejecutar(monkeypatch, capsys, trabajo, datos)
    assert rc == 0
    for nombre in COPIAS:
        texto = _copia(trabajo, nombre).read_text(encoding="utf-8")
        assert "${CLAUDE_PLUGIN_ROOT}" not in texto and "${CLAUDE_PLUGIN_DATA}" not in texto
        assert "generada por qlik-agents-kit" in texto.splitlines()[0]
    lider = _copia(trabajo, "lider.md").read_text(encoding="utf-8")
    assert "name: lider" not in lider and "tools: Read" not in lider
    assert "# Líder" in lider
    assert datos.resolve().as_posix() + "/venv/Scripts/python.exe" in lider
    reglas = _copia(trabajo, "reglas.md").read_text(encoding="utf-8")
    assert "## Reglas que no se negocian" in reglas


def test_copia_reemplaza_las_dos_variables_por_las_rutas(trabajo, tmp_path):
    plugin, datos = _plugin(tmp_path, "p2"), tmp_path / "datos"
    (plugin / "agents").mkdir()
    (plugin / "agents" / "lider.md").write_text(
        "---\nname: lider\n---\n\nRaiz ${CLAUDE_PLUGIN_ROOT}/x y datos ${CLAUDE_PLUGIN_DATA}/y\n", encoding="utf-8")
    assert sesion.escribir_copias(trabajo, plugin, datos) is None
    lider = _copia(trabajo, "lider.md").read_text(encoding="utf-8")
    assert f"Raiz {plugin.resolve().as_posix()}/x y datos {datos.resolve().as_posix()}/y" in lider


def test_contexto_nombra_la_copia_del_lider_en_la_carpeta_de_trabajo(trabajo, tmp_path, monkeypatch, capsys):
    _, out = _ejecutar(monkeypatch, capsys, trabajo, tmp_path / "datos")
    esperado = trabajo.resolve().as_posix() + "/.qlik-agents-kit/lider.md"
    assert f"lee {esperado}." in out
    assert "/agents/lider.md" not in out


def test_copia_identica_no_se_reescribe(trabajo, tmp_path, monkeypatch):
    plugin, datos = _plugin(tmp_path, "p3"), tmp_path / "datos"
    (plugin / "agents").mkdir()
    (plugin / "agents" / "lider.md").write_text("---\nname: lider\n---\n\ncuerpo\n", encoding="utf-8")
    assert sesion.escribir_copias(trabajo, plugin, datos) is None
    escrituras = []
    original = Path.write_text
    monkeypatch.setattr(Path, "write_text", lambda self, *a, **k: (escrituras.append(self), original(self, *a, **k))[1])
    assert sesion.escribir_copias(trabajo, plugin, datos) is None
    assert escrituras == []
    (plugin / "agents" / "lider.md").write_text("---\nname: lider\n---\n\notro cuerpo\n", encoding="utf-8")
    assert sesion.escribir_copias(trabajo, plugin, datos) is None
    copias = [e for e in escrituras if e.parent.name == ".qlik-agents-kit"]
    assert [c.name for c in copias] == ["lider.md"]
    assert "otro cuerpo" in _copia(trabajo, "lider.md").read_text(encoding="utf-8")


def test_fuera_de_trabajo_no_se_crea_nada(tmp_path, monkeypatch, capsys):
    _ejecutar(monkeypatch, capsys, tmp_path, tmp_path / "datos")
    assert not (tmp_path / ".qlik-agents-kit").exists()


def test_si_escribir_falla_la_sesion_sigue_y_apunta_al_plugin(trabajo, tmp_path, monkeypatch, capsys):
    def falla(*a, **k):
        raise PermissionError("sin permiso")
    monkeypatch.setattr(Path, "write_text", falla)
    monkeypatch.setattr(Path, "write_bytes", falla)
    rc, out = _ejecutar(monkeypatch, capsys, trabajo, tmp_path / "datos")
    assert rc == 0 and out.startswith(sesion.SENAL)
    assert RAIZ.resolve().as_posix() + "/agents/lider.md" in out
    avisos = [l for l in out.splitlines() if l.startswith("qlik-agents-kit:") and "copias" in l]
    assert len(avisos) == 1 and "permiso" in avisos[0]


def test_contexto_completo_de_main_cabe_bajo_el_tope(trabajo, tmp_path, monkeypatch, capsys):
    # Tope medido en Claude Code 2.1.331: 9.132 caracteres entran completos, 9.984 se guardan
    # en un archivo con vista previa. 8.000 deja holgura para rutas largas.
    _, out = _ejecutar(monkeypatch, capsys, trabajo, tmp_path / "datos")
    assert len(out) < 8000


def test_documentador_lee_las_reglas_de_la_copia():
    texto = (RAIZ / "agents" / "documentador.md").read_text(encoding="utf-8")
    assert "${CLAUDE_PLUGIN_ROOT}/reglas.md" not in texto
    assert ".qlik-agents-kit/reglas.md" in texto


def test_gitignore_ignora_las_copias_y_no_el_config():
    lineas = (RAIZ / "plantillas" / "gitignore").read_text(encoding="utf-8").splitlines()
    assert ".qlik-agents-kit/lider.md" in lineas and ".qlik-agents-kit/reglas.md" in lineas
    assert not any("config.json" in l for l in lineas)


# --- .gitignore propio de .qlik-agents-kit/ -------------------------------------------------
def _copias_de_prueba(trabajo, tmp_path, nombre="pg"):
    plugin, datos = _plugin(tmp_path, nombre), tmp_path / "datos"
    (plugin / "agents").mkdir()
    (plugin / "agents" / "lider.md").write_text("---\nname: lider\n---\n\ncuerpo\n", encoding="utf-8")
    return plugin, datos


def test_copias_dejan_un_gitignore_propio(trabajo, tmp_path):
    plugin, datos = _copias_de_prueba(trabajo, tmp_path)
    assert sesion.escribir_copias(trabajo, plugin, datos) is None
    assert _copia(trabajo, ".gitignore").read_bytes() == b"lider.md\nreglas.md\n"


def test_gitignore_existente_conserva_lo_suyo_y_agrega_lo_que_falta(trabajo, tmp_path):
    plugin, datos = _copias_de_prueba(trabajo, tmp_path)
    _copia(trabajo, ".gitignore").write_bytes(b"# mio\r\nnotas.txt\r\nreglas.md")
    assert sesion.escribir_copias(trabajo, plugin, datos) is None
    assert _copia(trabajo, ".gitignore").read_bytes() == b"# mio\r\nnotas.txt\r\nreglas.md\nlider.md\n"
    antes = _copia(trabajo, ".gitignore").read_bytes()
    assert sesion.escribir_copias(trabajo, plugin, datos) is None
    assert _copia(trabajo, ".gitignore").read_bytes() == antes


def test_git_ignora_las_copias_y_no_el_config(trabajo, tmp_path):
    import shutil
    import subprocess
    if shutil.which("git") is None:
        pytest.skip("git no está instalado")
    plugin, datos = _copias_de_prueba(trabajo, tmp_path)
    subprocess.run(["git", "init", "-q", str(trabajo)], check=True)
    assert sesion.escribir_copias(trabajo, plugin, datos) is None

    def ignorado(rel):
        return subprocess.run(["git", "check-ignore", "-q", rel], cwd=trabajo).returncode == 0

    assert ignorado(".qlik-agents-kit/lider.md") and ignorado(".qlik-agents-kit/reglas.md")
    assert not ignorado(".qlik-agents-kit/config.json") and not ignorado(".qlik-agents-kit/.gitignore")


# --- venv roto de otras formas -----------------------------------------------------------
def _venv_listo(datos, plugin, home):
    """Un venv que ya instaló el requirements.txt actual, con `home` en su pyvenv.cfg."""
    venv = datos / "venv"
    (venv / "Scripts").mkdir(parents=True)
    (venv / "Lib" / "site-packages").mkdir(parents=True)
    (venv / "Scripts" / "python.exe").write_text("", encoding="utf-8")
    (venv / "pyvenv.cfg").write_text(f"home = {home}\nversion = 3.12.10\n", encoding="utf-8")
    hash_actual = hashlib.sha256((plugin / "requirements.txt").read_bytes()).hexdigest()
    (datos / "requirements.sha256").write_text(hash_actual + "\n", encoding="utf-8")


def test_venv_con_python_base_desinstalado_se_recrea(tmp_path):
    datos, plugin = tmp_path / "datos", _plugin(tmp_path)
    _venv_listo(datos, plugin, tmp_path / "Python312-desinstalado")
    correr = _falso()
    ok, msg = sesion.asegurar_entorno(datos, plugin, correr=correr)
    assert ok, msg
    assert len([c for c in correr.llamadas if "--clear" in c]) == 1
    assert len([c for c in correr.llamadas if "install" in c]) == 1


def test_venv_con_python_base_presente_no_se_toca(tmp_path):
    datos, plugin = tmp_path / "datos", _plugin(tmp_path)
    _venv_listo(datos, plugin, Path(sys.base_prefix))
    correr = _falso()
    ok, _ = sesion.asegurar_entorno(datos, plugin, correr=correr)
    assert ok and correr.llamadas == []


def test_oserror_al_correr_el_python_del_venv_lo_repara(tmp_path, monkeypatch):
    datos, plugin = tmp_path / "datos", _plugin(tmp_path)
    sesion.asegurar_entorno(datos, plugin, correr=_falso())
    (plugin / "requirements.txt").write_text("pytest==9.2.1\n", encoding="utf-8")
    base = _falso()
    python_venv = str(datos / "venv" / "Scripts" / "python.exe")

    def run(cmd, **kw):
        if str(cmd[0]) == python_venv and not any("--clear" in c for c in base.llamadas):
            base.llamadas.append([str(c) for c in cmd])
            raise OSError("[WinError 193] %1 no es una aplicación Win32 válida")
        return base(cmd, **kw)

    monkeypatch.setattr(sesion.subprocess, "run", run)
    ok, msg = sesion.asegurar_entorno(datos, plugin)
    assert ok, msg
    assert len([c for c in base.llamadas if "--clear" in c]) == 1


def test_pip_install_reintenta_poco(tmp_path):
    datos, plugin = tmp_path / "datos", _plugin(tmp_path)
    correr = _falso()
    sesion.asegurar_entorno(datos, plugin, correr=correr)
    install = [c for c in correr.llamadas if "install" in c][0]
    assert install[install.index("--retries") + 1] == "1"
    assert install[install.index("--timeout") + 1] == "15"


# --- unidad mapeada: las rutas que se muestran conservan la letra ------------------------
def _resolve_a_unc(monkeypatch):
    def resolve(self, strict=False):
        absoluta = Path(os.path.abspath(self))
        return Path("//servidor/compartido") / absoluta.relative_to(absoluta.anchor)
    monkeypatch.setattr(Path, "resolve", resolve)


def _con_letra(p):
    return os.path.abspath(p).replace("\\", "/")


def test_contexto_nombra_las_rutas_con_letra_aunque_resolve_de_unc(trabajo, tmp_path, monkeypatch):
    plugin, datos = _plugin(tmp_path), tmp_path / "datos"
    _resolve_a_unc(monkeypatch)
    texto = sesion.contexto(trabajo, plugin, datos)
    assert "//servidor/compartido" not in texto
    assert f"Carpeta de trabajo: {_con_letra(trabajo)}." in texto
    assert _con_letra(datos) + "/venv/Scripts/python.exe" in texto


def test_main_y_copias_con_letra_aunque_resolve_de_unc(trabajo, tmp_path, monkeypatch, capsys):
    datos = tmp_path / "datos"
    unc = Path("//servidor/compartido/trabajo")
    monkeypatch.setattr(sesion, "buscar_raiz", lambda desde: unc)
    _resolve_a_unc(monkeypatch)
    rc, out = _ejecutar(monkeypatch, capsys, trabajo / "sub", datos)
    assert rc == 0 and out.startswith(sesion.SENAL)
    assert "//servidor/compartido" not in out
    assert f"lee {_con_letra(trabajo)}/.qlik-agents-kit/lider.md." in out
    lider = _copia(trabajo, "lider.md").read_text(encoding="utf-8")
    assert "//servidor/compartido" not in lider and _con_letra(datos) + "/venv/" in lider


# --- lider a pedido ----------------------------------------------------------------------
def _marcar(t, **extra):
    (t / MARCADOR).write_text(json.dumps({"version": 1, "modo_aprobacion": "local", **extra}), encoding="utf-8")


def test_contexto_a_pedido_no_trae_lider_ni_reglas(trabajo, tmp_path):
    _marcar(trabajo, lider="a_pedido")
    datos = tmp_path / "datos"
    texto = sesion.contexto(trabajo, RAIZ, datos, copias=True)
    assert texto.splitlines()[0] == f"{sesion.SENAL} (versión {sesion._version(RAIZ)})."
    assert "Modo de aprobación: local." in texto
    assert "/qlik-agents-kit:lider" in texto
    assert "Actúas como el `lider`" not in texto
    reglas = (RAIZ / "reglas.md").read_text(encoding="utf-8").strip()
    assert reglas not in texto and "## Reglas que no se negocian" not in texto
    assert f"es {RAIZ.resolve().as_posix()}; ${{CLAUDE_PLUGIN_DATA}}, es {datos.resolve().as_posix()}." in texto
    assert f'"{datos.resolve().as_posix()}/venv/Scripts/python.exe" -m herramientas.<modulo>' in texto
    assert "solo lectura" in texto
    assert len(texto) < 2000


def test_contexto_sin_campo_es_el_de_siempre(trabajo, tmp_path):
    datos = tmp_path / "datos"
    _marcar(trabajo)
    sin_campo = sesion.contexto(trabajo, RAIZ, datos, copias=True)
    _marcar(trabajo, lider="siempre")
    assert sesion.contexto(trabajo, RAIZ, datos, copias=True) == sin_campo
    reglas = (RAIZ / "reglas.md").read_text(encoding="utf-8").strip()
    assert "Actúas como el `lider`" in sin_campo and reglas in sin_campo
    assert "/qlik-agents-kit:lider" not in sin_campo


def test_contexto_sin_campo_igual_al_de_0_1_1(trabajo, tmp_path):
    # El texto de la versión 0.1.1, armado a mano: sin el campo no cambia un byte.
    datos = tmp_path / "datos"
    _marcar(trabajo)
    t, p, d = (sesion._mostrar(x) for x in (trabajo, RAIZ, datos))
    reglas = (RAIZ / "reglas.md").read_text(encoding="utf-8").strip()
    esperado = "\n".join([
        f"{sesion.SENAL} (versión {sesion._version(RAIZ)}).",
        f"Carpeta de trabajo: {t}. Modo de aprobación: local.",
        f"Actúas como el `lider`: antes de responder, lee {t}/.qlik-agents-kit/lider.md.",
        f"Donde un agente o documento del kit diga ${{CLAUDE_PLUGIN_ROOT}}, es {p}; ${{CLAUDE_PLUGIN_DATA}}, es {d}.",
        f'Las herramientas se invocan así: "{d}/venv/Scripts/python.exe" -m herramientas.<modulo>',
        reglas,
        "",
    ])
    assert sesion.contexto(trabajo, RAIZ, datos, copias=True) == esperado


def test_contexto_lider_invalido_da_el_texto_completo_con_el_aviso(trabajo, tmp_path):
    _marcar(trabajo, lider="otro")
    texto = sesion.contexto(trabajo, RAIZ, tmp_path / "datos")
    assert "El marcador de la carpeta no es válido" in texto and "lider" in texto
    assert "Actúas como el `lider`" in texto and "## Reglas que no se negocian" in texto


def test_main_a_pedido_escribe_las_copias_y_no_actua_como_lider(trabajo, tmp_path, monkeypatch, capsys):
    _marcar(trabajo, lider="a_pedido")
    rc, out = _ejecutar(monkeypatch, capsys, trabajo / "sub", tmp_path / "datos")
    assert rc == 0 and out.startswith(sesion.SENAL)
    assert "Actúas como el `lider`" not in out and "/qlik-agents-kit:lider" in out
    for nombre in COPIAS:
        assert "generada por qlik-agents-kit" in _copia(trabajo, nombre).read_text(encoding="utf-8")
    assert "# Líder" in _copia(trabajo, "lider.md").read_text(encoding="utf-8")
    assert "## Reglas que no se negocian" in _copia(trabajo, "reglas.md").read_text(encoding="utf-8")


# --- comando /qlik-agents-kit:lider ---------------------------------------------------------
def test_comando_lider():
    texto = (RAIZ / "commands" / "lider.md").read_text(encoding="utf-8")
    assert texto.startswith("---\n")
    frontmatter, cuerpo = texto[4:].split("\n---\n", 1)
    assert "description: Activa el lider del kit Qlik en esta sesión" in frontmatter
    assert "argument-hint:" in frontmatter
    assert sesion.SENAL in cuerpo
    assert ".qlik-agents-kit/reglas.md" in cuerpo and ".qlik-agents-kit/lider.md" in cuerpo
    assert "$ARGUMENTS" in cuerpo
    assert "—" not in texto
