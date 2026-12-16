import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
HOOK = RAIZ / "hooks" / "block-qlik-write.py"
HOOKS_JSON = RAIZ / "hooks" / "hooks.json"
PLANTILLA_PR = RAIZ / "plantillas" / "settings-modo-pr.json"
METODO = "Set" + "Script"
MARCADOR = Path(".qlik-agents-kit") / "config.json"
COMANDO_ESPERADO = (
    'python "${CLAUDE_PLUGIN_ROOT}/hooks/block-qlik-write.py" || { c=$?; [ "$c" -eq 2 ] && exit 2; '
    'd="$CLAUDE_PROJECT_DIR"; [ -n "$d" ] || exit 0; d=${d//"\\\\"//}; '
    'while [ ! -f "$d/.qlik-agents-kit/config.json" ]; do p=$(dirname "$d"); [ "$p" = "$d" ] && exit 0; d=$p; done; '
    'echo "BLOQUEADO: no se pudo ejecutar el hook de solo lectura de qlik-agents-kit (¿falta python?)" >&2; exit 2; }'
)
AVISO_SIN_PYTHON = "BLOQUEADO: no se pudo ejecutar el hook de solo lectura de qlik-agents-kit"


def _marcar(carpeta: Path) -> Path:
    """Convierte `carpeta` en carpeta de trabajo: escribe el marcador."""
    (carpeta / MARCADOR).parent.mkdir(parents=True, exist_ok=True)
    (carpeta / MARCADOR).write_text('{"version": 1, "modo_aprobacion": "local"}', encoding="utf-8")
    return carpeta


@pytest.fixture
def trabajo(tmp_path):
    return _marcar(tmp_path / "trabajo")


def _entorno(proyecto=None, path=None):
    """El entorno del proceso sin el CLAUDE_PROJECT_DIR de la sesión que corre los tests."""
    env = {k: v for k, v in os.environ.items() if k.upper() != "CLAUDE_PROJECT_DIR"}
    if proyecto is not None:
        env["CLAUDE_PROJECT_DIR"] = str(proyecto)
    if path is not None:
        env["PATH"] = path
    return env


def correr_hook(evento: dict, proyecto=None) -> subprocess.CompletedProcess:
    """Corre el hook como Claude Code: el evento en UTF-8 por stdin."""
    return subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps(evento, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_entorno(proyecto),
        cwd=str(RAIZ),
    )


def _evento(carpeta, herramienta, **tool_input):
    return {"tool_name": herramienta, "cwd": str(carpeta), "tool_input": tool_input}


def _bash(carpeta, comando: str) -> subprocess.CompletedProcess:
    return correr_hook(_evento(carpeta, "Bash", command=comando))


def _hook():
    spec = importlib.util.spec_from_file_location("hook", HOOK)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


# --- escritura sobre apps y metodos en contenido, dentro de una carpeta de trabajo ---
def test_bloquea_write_qvw(trabajo):
    r = correr_hook(_evento(trabajo, "Write", file_path="C:/q/app.qvw", content="x"))
    assert r.returncode == 2
    assert "BLOQUEADO" in r.stderr


def test_bloquea_metodo_de_escritura_en_contenido(trabajo):
    r = correr_hook(_evento(trabajo, "Write", file_path="x.py", content=f"api.{METODO}(app)"))
    assert r.returncode == 2
    assert "BLOQUEADO" in r.stderr


def test_bloquea_metodo_en_edit_y_multiedit(trabajo):
    r = correr_hook(_evento(trabajo, "Edit", file_path="x.py", new_string=METODO))
    assert r.returncode == 2
    assert "BLOQUEADO" in r.stderr
    r = correr_hook(_evento(trabajo, "MultiEdit", file_path="x.py",
                            edits=[{"new_string": "ok"}, {"new_string": METODO}]))
    assert r.returncode == 2
    assert "BLOQUEADO" in r.stderr


def test_bloquea_metodo_en_notebookedit(trabajo, tmp_path):
    r = correr_hook(_evento(trabajo, "NotebookEdit", notebook_path="n.ipynb", new_source=f"app.{METODO}()"))
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr
    r = correr_hook(_evento(tmp_path, "NotebookEdit", notebook_path=str(tmp_path / "n.ipynb"),
                            new_source=f"app.{METODO}()"))
    assert r.returncode == 0 and r.stderr == ""


def test_verbo_entre_comillas_fuera_pasa_y_dentro_bloquea(trabajo, tmp_path):
    cmd = 'git commit -m "Auditoria del modelo ventas.qvw"'
    r = _bash(tmp_path, cmd)
    assert r.returncode == 0 and r.stderr == "", cmd
    r = _bash(trabajo, cmd)
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr, cmd
    for cmd in (r'Remove-Item "E:\a.qvw"', "rm a.qvw", "rm 'a b.qvw'", 'ls "x.qvw" | xargs rm'):
        r = _bash(tmp_path, cmd)
        assert r.returncode == 2 and "BLOQUEADO" in r.stderr, cmd


# Dentro de una carpeta de trabajo, un Python que corre una herramienta del kit (-m herramientas.)
# recibe el mismo trato de comillas que fuera: "del" o "copy" en el nombre de una app no es un verbo.
EXTRACCIONES_CON_PALABRA_VERBO = (
    r'python -m herramientas.extraer_qlikview "\\srv\Qlik\Tablero del Comercial.qvw" --salida modelos/x',
    r'python -m herramientas.extraer_qlikview "E:\Qlik\Tablero del Comercial.qvw" --salida x',
    r'python.exe -m herramientas.extraer_qlikview "E:\Qlik\Ventas copy.qvw" --salida x',
    r'python3 -m herramientas.extraer_qlikview "E:\Qlik\Plan move ren.qvw" --salida x',
    r'"C:/Users/ana/.claude/plugins/data/qlik-agents-kit/venv/Scripts/python.exe" -m herramientas.extraer_qlikview '
    r'"E:\Qlik\Tablero tee del.qvw" --salida x',
    r'& "C:/Program Files/Python312/python.exe" -m herramientas.extraer_qlikview "E:\Qlik\Tablero del Comercial.qvw"',
    r"'C:/venv/Scripts/Python.exe' -m herramientas.ficha 'E:\Qlik\Tablero del Comercial.qvw'",
)


def test_extraccion_con_del_en_la_ruta_pasa_dentro_y_fuera(trabajo, tmp_path):
    for cmd in EXTRACCIONES_CON_PALABRA_VERBO:
        for carpeta in (tmp_path, trabajo):
            r = _bash(carpeta, cmd)
            assert r.returncode == 0 and r.stderr == "", (carpeta, cmd)
    r = correr_hook(_evento(trabajo, "PowerShell", command=EXTRACCIONES_CON_PALABRA_VERBO[5]))
    assert r.returncode == 0 and r.stderr == ""


def test_lista_blanca_de_herramientas_es_estrecha_dentro(trabajo):
    for cmd in ('python -m herramientas.x "del a.qvw"',  # verbo al inicio de las comillas
                'python -m herramientas.x " copy a.qvw b.qvw"',
                'cmd /c "del a.qvw"',  # lanzador
                'python -m herramientas.x "a.qvw" & cmd /c "del a.qvw"',
                'echo "del a.qvw"',  # sin -m herramientas.
                'echo python -m herramientas.x "Tablero del Comercial.qvw"',  # python no es el comando
                'mypython -m herramientas.x "Tablero del Comercial.qvw"',
                'python -c "import herramientas" "Tablero del Comercial.qvw"',
                'python -m otra.cosa "Tablero del Comercial.qvw"',
                'python -m herramientas.x "Tablero.qvw"; del a.qvw',
                r'python -m herramientas.x "Tablero del Comercial.qvw" > E:\b.qvw'):
        r = _bash(trabajo, cmd)
        assert r.returncode == 2 and "BLOQUEADO" in r.stderr, cmd


# Medidos en la re-revisión: con $(, un & simple o un backtick después del prefijo, el resto del
# segmento puede ejecutar otro comando, así que la lista blanca no aplica y dentro sigue estricto.
EJECUCION_ESCONDIDA = (
    'python -m herramientas.x "$(rm a.qvw)"',
    'python -m herramientas.x "a" & Invoke-Expression "Write-Output x & Remove-Item a.qvw"',
    'python -m herramientas.x "`rm a.qvw`"',
    'python -m herramientas.x "Tablero del Comercial.qvw" `; Remove-Item b.qvw',
    'python -m herramientas.x "Tablero del Comercial.qvw" & echo listo',
    'python -m herramientas.x "Tablero del $(echo x) Comercial.qvw"',
    # tampoco en la ruta del Python del prefijo
    '"$(rm a.qvw)/python.exe" -m herramientas.x "Tablero del Comercial.qvw"',
)


def test_lista_blanca_no_cubre_sustitucion_ampersand_ni_backtick(trabajo):
    for cmd in EJECUCION_ESCONDIDA:
        for herramienta in ("Bash", "PowerShell"):
            r = correr_hook(_evento(trabajo, herramienta, command=cmd))
            assert r.returncode == 2 and "BLOQUEADO" in r.stderr, (herramienta, cmd)
    r = _bash(trabajo, r'python -m herramientas.extraer_qlikview "\\srv\Qlik\Tablero del Comercial.qvw" --salida modelos/x')
    assert r.returncode == 0 and r.stderr == ""


def test_lanzador_de_shell_o_verbo_entre_comillas_fuera_se_bloquea(tmp_path):
    for cmd in ('bash -c "rm a.qvw"', "sh -c 'mv a.qvw b.qvw'", r'powershell -Command "Remove-Item E:\a.qvw"',
                'cmd /c "del a.qvw"', 'Invoke-Expression "Remove-Item a.qvw"', 'xargs "rm a.qvw"',
                'bash -lc "echo x; rm a.qvw"', 'pwsh -c "Copy-Item x E:\\b.qvf"',
                # solo el lanzador cubre estos: el texto entre comillas no empieza con el verbo
                'cmd /c "cd E:\\ & del a.qvw"', "eval 'echo x & rm a.qvw'"):
        r = _bash(tmp_path, cmd)
        assert r.returncode == 2 and "BLOQUEADO" in r.stderr, cmd
    r = correr_hook(_evento(tmp_path, "PowerShell", command='Invoke-Expression "Remove-Item a.qvw"'))
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr


def test_bloquea_notebookedit_qvf(trabajo):
    r = correr_hook(_evento(trabajo, "NotebookEdit", notebook_path="C:/q/app.qvf", new_source="x"))
    assert r.returncode == 2
    assert "BLOQUEADO" in r.stderr


def test_extension_gana_sobre_excepcion(trabajo):
    r = correr_hook(_evento(trabajo, "Write", file_path="herramientas/tests/test_hooks.py.qvw", content="x"))
    assert r.returncode == 2
    assert "BLOQUEADO" in r.stderr


def test_nombre_parcial_no_bloquea(trabajo):
    r = correr_hook(_evento(trabajo, "Write", file_path="x.py", content="Republished = 1"))
    assert r.returncode == 0
    assert r.stderr == ""


def test_permite_metodo_en_el_propio_hook_y_en_tests(trabajo):
    for ruta in ("hooks/block-qlik-write.py", r"hooks\block-qlik-write.py",
                 str(trabajo / "hooks" / "block-qlik-write.py"), r"herramientas\tests\test_hooks.py"):
        r = correr_hook(_evento(trabajo, "Write", file_path=ruta, content=METODO))
        assert r.returncode == 0, ruta
        assert r.stderr == ""


def test_rutas_de_excepcion_del_plugin():
    assert _hook().RUTAS_EXCEPCION == ("hooks/block-qlik-write.py", "herramientas/tests/test_hooks.py")


def test_permite_escritura_normal(trabajo):
    r = correr_hook(_evento(trabajo, "Edit", file_path="a.md", new_string="hola"))
    assert r.returncode == 0
    assert r.stderr == ""


# --- donde actua: apps siempre; metodos y aprobaciones solo en una carpeta de trabajo ---
def test_fuera_de_trabajo_nota_con_metodo_pasa(tmp_path):
    r = correr_hook(_evento(tmp_path, "Write", file_path=str(tmp_path / "nota.md"), content="usa " + METODO))
    assert r.returncode == 0
    assert r.stderr == ""
    r = correr_hook(_evento(tmp_path, "Edit", file_path=str(tmp_path / "nota.md"), new_string=METODO))
    assert r.returncode == 0


def test_fuera_de_trabajo_qvw_se_bloquea(tmp_path):
    for evento in (_evento(tmp_path, "Write", file_path=str(tmp_path / "app.qvw"), content="x"),
                   _evento(tmp_path, "Edit", file_path=str(tmp_path / "APP.QVF"), new_string="x"),
                   _evento(tmp_path, "NotebookEdit", notebook_path=str(tmp_path / "a.qvf"), new_source="x")):
        r = correr_hook(evento)
        assert r.returncode == 2 and "BLOQUEADO" in r.stderr, evento


def test_fuera_de_trabajo_bash_rm_qvf_se_bloquea(tmp_path):
    for cmd in ("rm a.qvf", r'Remove-Item "E:\Qlik Apps\a.qvw"', "echo x > b.qvw", "ls *.qvw | xargs rm"):
        r = _bash(tmp_path, cmd)
        assert r.returncode == 2 and "BLOQUEADO" in r.stderr, cmd
    r = correr_hook(_evento(tmp_path, "PowerShell", command="Remove-Item prueba.qvw"))
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr


def test_fuera_de_trabajo_gh_aprobado_pasa(tmp_path):
    for cmd in ('gh pr comment 5 --body "Aprobado abc1234"', "gh pr review 5 --approve",
                "gh api repos/x/y/pulls/5/reviews -f event=COMMENT"):
        r = _bash(tmp_path, cmd)
        assert r.returncode == 0 and r.stderr == "", cmd
    r = correr_hook(_evento(tmp_path, "PowerShell", command="gh pr review 5 --approve"))
    assert r.returncode == 0 and r.stderr == ""


def test_fuera_de_trabajo_metodo_en_bash_pasa(tmp_path):
    r = _bash(tmp_path, 'python -c "x.' + METODO + '()"')
    assert r.returncode == 0 and r.stderr == ""


def test_dentro_de_trabajo_metodo_en_bash_se_bloquea(trabajo):
    r = _bash(trabajo, 'python -c "x.' + METODO + '()"')
    assert r.returncode == 2 and "metodo de escritura" in r.stderr
    r = correr_hook(_evento(trabajo, "PowerShell", command="gh pr review 5 --approve"))
    assert r.returncode == 2 and "a mano" in r.stderr


def test_dentro_desde_subcarpeta_se_bloquea(trabajo):
    sub = trabajo / "cambios" / "001"
    sub.mkdir(parents=True)
    r = _bash(sub, 'python -c "x.' + METODO + '()"')
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr
    r = correr_hook(_evento(sub, "Write", file_path=str(sub / "nota.md"), content=METODO))
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr


def test_file_path_relativo_hacia_trabajo_se_bloquea(trabajo, tmp_path):
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    for relativa in (r"..\trabajo\x.py", "../trabajo/sub/x.py"):
        r = correr_hook(_evento(fuera, "Write", file_path=relativa, content=METODO))
        assert r.returncode == 2 and "BLOQUEADO" in r.stderr, relativa
    r = correr_hook(_evento(fuera, "Write", file_path=r"..\fuera\x.py", content=METODO))
    assert r.returncode == 0 and r.stderr == ""


def test_file_path_dentro_y_cwd_fuera_se_bloquea(trabajo, tmp_path):
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    for destino in (trabajo / "nota.md", trabajo / "nueva" / "sin" / "crear.py"):
        r = correr_hook(_evento(fuera, "Write", file_path=str(destino), content=METODO))
        assert r.returncode == 2 and "BLOQUEADO" in r.stderr, destino
    r = correr_hook(_evento(fuera, "Write", file_path=str(fuera / "nota.md"), content=METODO))
    assert r.returncode == 0 and r.stderr == ""


def test_claude_project_dir_dentro_y_cwd_fuera_se_bloquea(trabajo, tmp_path):
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    evento = _evento(fuera, "Bash", command="gh pr review 5 --approve")
    assert correr_hook(evento).returncode == 0
    r = correr_hook(evento, proyecto=trabajo.as_posix())   # Claude Code lo entrega con barras normales
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr


def test_ruta_con_espacio_y_tilde(tmp_path):
    persona = tmp_path / "José Pérez"
    carpeta = _marcar(persona / "trabajo")
    r = _bash(carpeta, 'python -c "x.' + METODO + '()"')
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr
    r = correr_hook(_evento(persona, "Write", file_path=str(carpeta / "año.md"), content=METODO))
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr
    r = _bash(persona, 'python -c "x.' + METODO + '()"')
    assert r.returncode == 0 and r.stderr == ""


@pytest.mark.skipif(os.name != "nt", reason="los nombres cortos 8.3 son de Windows")
def test_nombre_corto_8_3(trabajo, tmp_path):
    import ctypes

    buf = ctypes.create_unicode_buffer(1024)
    if not ctypes.windll.kernel32.GetShortPathNameW(str(trabajo), buf, 1024) or buf.value == str(trabajo):
        pytest.skip("este volumen no genera nombres cortos 8.3")
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    corto = buf.value.replace("\\", "/")
    r = correr_hook(_evento(fuera, "Bash", command='python -c "x.' + METODO + '()"'), proyecto=corto)
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr


def test_marcador_que_no_es_archivo_no_cuenta(tmp_path):
    (tmp_path / MARCADOR).mkdir(parents=True)
    r = _bash(tmp_path, 'python -c "x.' + METODO + '()"')
    assert r.returncode == 0 and r.stderr == ""


def test_app_con_nombre_no_ascii_fuera_se_bloquea(tmp_path):
    r = correr_hook(_evento(tmp_path, "Write", file_path=str(tmp_path / "日本 año.qvw"), content="x"))
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr and "日本 año.qvw" in r.stderr
    r = _bash(tmp_path, 'rm "Ñandú 日本.qvf"')
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr
    # "Á" en UTF-8 lleva el byte 0x81, que cp1252 no decodifica: el evento se lee como UTF-8
    r = correr_hook(_evento(tmp_path, "Write", file_path=str(tmp_path / "Árbol.qvw"), content="x"))
    assert r.returncode == 2 and "Árbol.qvw" in r.stderr


def test_dentro_de_trabajo_directo(trabajo, tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    dentro = _hook().dentro_de_trabajo
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    assert dentro({"cwd": str(trabajo), "tool_name": "Bash", "tool_input": {}})
    assert not dentro({"cwd": str(fuera), "tool_name": "Bash", "tool_input": {}})
    assert not dentro({"tool_name": "Bash", "tool_input": {"command": f"cd {trabajo}"}})
    assert dentro({"cwd": str(fuera), "tool_name": "Edit", "tool_input": {"file_path": str(trabajo / "a.md")}})
    assert dentro({"cwd": str(trabajo), "tool_name": "Write", "tool_input": {"file_path": "rel/a.md"}})
    # file_path solo cuenta en herramientas de escritura
    assert not dentro({"cwd": str(fuera), "tool_name": "Bash", "tool_input": {"file_path": str(trabajo / "a.md")}})
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(trabajo))
    assert dentro({"cwd": str(fuera), "tool_name": "Bash", "tool_input": {}})


# --- el comando que Claude Code ejecuta, tal como esta en hooks/hooks.json ---
EVENTO_QVW = {"tool_name": "Write", "tool_input": {"file_path": "x.qvw", "content": "x"}}
EVENTO_TXT = {"tool_name": "Write", "tool_input": {"file_path": "x.txt", "content": "x"}}
EVENTO_METODO = {"tool_name": "Write", "tool_input": {"file_path": "x.py", "content": METODO}}


def _entrada_pretooluse():
    entradas = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
    assert len(entradas) == 1 and len(entradas[0]["hooks"]) == 1
    return entradas[0]


def _git_bash():
    """El bash de Git for Windows (el que usa Claude Code para los hooks), no el de WSL."""
    git = shutil.which("git")
    if os.name == "nt" and git:
        for carpeta in Path(git).resolve().parents:
            if (carpeta / "bin" / "bash.exe").exists():
                return str(carpeta / "bin" / "bash.exe")
        return None
    return shutil.which("bash")


def _correr_comando(evento, proyecto, con_python=True):
    """Corre el comando de hooks.json con Git Bash. Sin python: el PATH solo trae usr/bin de Git."""
    bash = _git_bash()
    if bash is None:
        pytest.skip("no hay Git Bash en esta máquina")
    usr_bin = Path(bash).parents[1] / "usr" / "bin" if os.name == "nt" else Path(bash).parent
    path = str(usr_bin)
    if con_python:
        path = str(Path(sys.executable).parent) + os.pathsep + path
    else:
        sonda = subprocess.run([bash, "-c", "command -v python"], capture_output=True, text=True,
                               env=_entorno(path=path))
        if sonda.returncode == 0:
            pytest.skip(f"el PATH mínimo de bash trae python: {sonda.stdout.strip()}")
    env = {**_entorno(proyecto, path), "CLAUDE_PLUGIN_ROOT": RAIZ.as_posix()}
    evento = {**evento, "cwd": str(proyecto if proyecto is not None else RAIZ)}
    comando = _entrada_pretooluse()["hooks"][0]["command"]
    return subprocess.run([bash, "-c", comando], input=json.dumps(evento, ensure_ascii=False),
                          capture_output=True, text=True, encoding="utf-8", env=env)


def test_hooks_json_conserva_el_matcher_y_el_comando():
    entrada = _entrada_pretooluse()
    assert entrada["matcher"] == "Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell"
    assert entrada["hooks"][0]["type"] == "command"
    assert entrada["hooks"][0]["command"] == COMANDO_ESPERADO


def test_comando_de_hooks_json_bloquea_qvw_y_permite_txt(trabajo):
    r = _correr_comando(EVENTO_QVW, trabajo)
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr
    assert AVISO_SIN_PYTHON not in r.stderr   # un bloqueo legitimo no dice que falta python
    r = _correr_comando(EVENTO_METODO, trabajo)
    assert r.returncode == 2 and "metodo de escritura" in r.stderr
    r = _correr_comando(EVENTO_TXT, trabajo)
    assert r.returncode == 0 and r.stderr == ""


def test_comando_de_hooks_json_fuera_bloquea_qvw_y_permite_metodo(tmp_path):
    r = _correr_comando(EVENTO_QVW, tmp_path)
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr
    r = _correr_comando(EVENTO_METODO, tmp_path)
    assert r.returncode == 0 and r.stderr == ""


def test_comando_de_hooks_json_falla_cerrado_dentro(trabajo):
    for evento in (EVENTO_QVW, EVENTO_TXT):
        r = _correr_comando(evento, trabajo, con_python=False)
        assert r.returncode == 2
        assert AVISO_SIN_PYTHON in r.stderr
        assert "falta python" in r.stderr


def test_comando_de_hooks_json_sin_python_fuera_pasa(tmp_path):
    for evento in (EVENTO_QVW, EVENTO_TXT):
        r = _correr_comando(evento, tmp_path, con_python=False)
        assert r.returncode == 0
        assert AVISO_SIN_PYTHON not in r.stderr


def test_comando_de_hooks_json_falla_cerrado_en_subcarpeta(trabajo):
    sub = trabajo / "cambios" / "001"
    sub.mkdir(parents=True)
    # Claude Code entrega CLAUDE_PROJECT_DIR con barras normales
    r = _correr_comando(EVENTO_METODO, sub.as_posix(), con_python=False)
    assert r.returncode == 2 and AVISO_SIN_PYTHON in r.stderr
    # y con barras invertidas tambien: el respaldo las normaliza antes de subir
    con_invertidas = str(sub).replace("/", "\\")
    assert "\\" in con_invertidas
    r = _correr_comando(EVENTO_METODO, con_invertidas, con_python=False)
    assert r.returncode == 2 and AVISO_SIN_PYTHON in r.stderr


def test_comando_de_hooks_json_sin_python_y_sin_proyecto_pasa():
    for proyecto in (None, ""):   # variable ausente o vacia: no hay donde buscar, sale con 0
        r = _correr_comando(EVENTO_METODO, proyecto, con_python=False)
        assert r.returncode == 0, repr(proyecto)
        assert AVISO_SIN_PYTHON not in r.stderr


# --- permisos del modo PR: push y aprobaciones pasan por la persona ---
def _plantilla_pr():
    return json.loads(PLANTILLA_PR.read_text(encoding="utf-8"))


def _reglas(tipo, herramienta):
    reglas = _plantilla_pr()["permissions"][tipo]
    prefijo = herramienta + "("
    return [r[len(prefijo):-1] for r in reglas if r.startswith(prefijo) and r.endswith(")")]


def _calza(comando, reglas):
    """Como Claude Code: el `*` es cualquier texto y la regla cubre el comando entero."""
    return any(re.fullmatch(".*".join(map(re.escape, r.split("*"))), comando) for r in reglas)


def test_plantilla_modo_pr_solo_trae_permisos():
    datos = _plantilla_pr()
    assert set(datos) == {"permissions"}
    assert set(datos["permissions"]) == {"deny", "ask"}


def test_permisos_iguales_en_bash_y_powershell():
    for tipo in ("deny", "ask"):
        assert _reglas(tipo, "Bash") and _reglas(tipo, "Bash") == _reglas(tipo, "PowerShell")


@pytest.mark.parametrize("comando", ["git push origin main", "git push -u origin main",
                                     "git push origin HEAD:main", "git push origin plan-3:main",
                                     "git push --force origin main", "git push origin main --force"])
def test_push_a_main_se_niega(comando):
    assert _calza(comando, _reglas("deny", "Bash"))


@pytest.mark.parametrize("comando", ["git push origin plan-3", "git push -u origin cambio/001-x",
                                     "git push origin maintenance"])
def test_push_de_otra_rama_no_se_niega_pero_se_pregunta(comando):
    assert not _calza(comando, _reglas("deny", "Bash"))
    assert _calza(comando, _reglas("ask", "Bash"))


@pytest.mark.parametrize("comando", ["git push", "gh pr merge 5", "gh pr merge 5 --squash",
                                     "gh pr review 5 --approve", "gh pr -R o/r review 5 -c -b ok",
                                     "gh pr comment 5 --body x", "gh api graphql -f query=x"])
def test_merge_aprobacion_y_comentario_se_preguntan(comando):
    assert _calza(comando, _reglas("ask", "Bash"))


@pytest.mark.parametrize("comando", ["gh pr view 5", "gh api repos/o/r/pulls/5",
                                     "gh api repos/o/r/pulls/5/reviews --paginate", "git status"])
def test_lecturas_no_se_preguntan(comando):
    assert not _calza(comando, _reglas("ask", "Bash") + _reglas("deny", "Bash"))


def test_instalar_hooks_escribe_pre_commit(tmp_path):
    subprocess.run(["git", "init", str(tmp_path)], check=True, capture_output=True)
    from herramientas import instalar_hooks

    assert instalar_hooks.main(raiz=tmp_path) == 0
    destino = tmp_path / ".git" / "hooks" / "pre-commit"
    assert destino.exists()
    datos = destino.read_bytes()
    assert b"escanear_credenciales --staged" in datos
    assert b"\r\n" not in datos
    assert datos.splitlines()[0] == b"#!/bin/sh"
    assert b"exit $?" in datos


def test_instalar_hooks_usa_el_python_que_lo_corrio(tmp_path):
    # En el plugin no hay .venv en la carpeta: el pre-commit usa el Python del instalador,
    # que es el del entorno del plugin cuando se corre con la forma única.
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    from herramientas import instalar_hooks

    assert instalar_hooks.main(raiz=tmp_path) == 0
    texto = (tmp_path / ".git" / "hooks" / "pre-commit").read_text(encoding="utf-8")
    assert f'"{Path(sys.executable).as_posix()}" -m herramientas.escanear_credenciales --staged' in texto


def test_instalar_hooks_en_worktree(tmp_path):
    principal = tmp_path / "principal"
    subprocess.run(["git", "init", str(principal)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(principal), "-c", "user.name=t", "-c", "user.email=t@t",
         "commit", "--allow-empty", "-m", "i"],
        check=True, capture_output=True,
    )
    wt = tmp_path / "wt"
    subprocess.run(["git", "-C", str(principal), "worktree", "add", str(wt)], check=True, capture_output=True)
    from herramientas import instalar_hooks

    assert instalar_hooks.main(raiz=wt) == 0
    ruta = subprocess.run(
        ["git", "-C", str(wt), "rev-parse", "--git-path", "hooks"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    carpeta = Path(ruta) if Path(ruta).is_absolute() else wt / ruta
    assert (carpeta / "pre-commit").exists()


def test_instalar_hooks_help_no_instala(tmp_path, monkeypatch):
    from herramientas import instalar_hooks
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as e:
        instalar_hooks.main(["--help"])
    assert e.value.code == 0
    assert not (tmp_path / ".git" / "hooks" / "pre-commit").exists()


# --- el hook tambien mira Bash (dentro de una carpeta de trabajo) ---
def test_bash_remove_item_qvw_bloquea(trabajo):
    r = _bash(trabajo, r'Remove-Item "E:\a.qvw"')
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr


def test_bash_copy_item_destino_qvw_bloquea(trabajo):
    r = _bash(trabajo, r"Copy-Item x.txt E:\a.qvf")
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr


def test_bash_redireccion_qvw_bloquea(trabajo):
    r = _bash(trabajo, r"echo x > 'E:\a.qvw'")
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr


def test_bash_metodo_de_escritura_bloquea(trabajo):
    r = _bash(trabajo, 'python -c "x.' + "Do" + "Save" + '()"')
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr


def test_bash_lectura_qvw_pasa(trabajo):
    r = _bash(trabajo, r'.venv\Scripts\python -m herramientas.extraer_qlikview "E:\a.qvw" --salida x')
    assert r.returncode == 0 and r.stderr == ""


def test_bash_qvw_txt_pasa(trabajo):
    r = _bash(trabajo, "rm a.qvw.txt")
    assert r.returncode == 0 and r.stderr == ""


def test_bash_verbo_y_ruta_en_segmentos_distintos_pasa(trabajo):
    r = _bash(trabajo, "git status; echo a.qvw")
    assert r.returncode == 0 and r.stderr == ""


# --- ronda de arreglos: redirecciones, rutas, tuberias, PowerShell ---
def test_bash_lectura_con_redireccion_de_error_pasa(trabajo):
    for cmd in (
        r'.venv\Scripts\python -m herramientas.extraer_qlikview "E:\a.qvw" --salida x 2>&1',
        r'.venv\Scripts\python -m herramientas.extraer_qlikview "E:\a.qvw" --salida x > out.txt',
        r"cat a.qvw >&2",
        r"cat a.qvw > /dev/null",
        r"cat a.qvw > nul",
    ):
        r = _bash(trabajo, cmd)
        assert r.returncode == 0 and r.stderr == "", cmd


def test_bash_redireccion_con_destino_qlik_bloquea(trabajo):
    for cmd in ("echo x > a.qvw", 'echo x >> "b.qvf"', "echo x >c.qvw", "echo x > *.qv?"):
        r = _bash(trabajo, cmd)
        assert r.returncode == 2 and "BLOQUEADO" in r.stderr, cmd


def test_bash_formas_de_ruta_bloquean(trabajo):
    for cmd in ("Remove-Item a.qvw,b.txt", "del (a.qvw)", "rm {a.qvw}", "rm *.qv?", "rm a.qv*", "RM A.QVW"):
        r = _bash(trabajo, cmd)
        assert r.returncode == 2 and "BLOQUEADO" in r.stderr, cmd


def test_bash_tuberia_con_verbo_y_ruta_en_segmentos_distintos_bloquea(trabajo):
    for cmd in ("Get-ChildItem *.qvw | Remove-Item", "ls *.qvw | xargs rm", "Get-Item a.qvw | Move-Item d"):
        r = _bash(trabajo, cmd)
        assert r.returncode == 2 and "BLOQUEADO" in r.stderr, cmd


def test_bash_tuberia_de_solo_lectura_pasa(trabajo):
    for cmd in ("Get-ChildItem *.qvw | Select-Object Name", "ls *.qvw | wc -l", "rm a.txt | echo a.qvw"):
        r = _bash(trabajo, cmd)
        assert r.returncode == 0 and r.stderr == "", cmd


def test_powershell_tool_se_trata_como_bash(trabajo):
    r = correr_hook(_evento(trabajo, "PowerShell", command="Remove-Item prueba.qvw"))
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr
    r = correr_hook(_evento(trabajo, "PowerShell", command="Get-Content a.qvw.txt"))
    assert r.returncode == 0 and r.stderr == ""


def test_bash_destino_entre_comillas_con_espacios(trabajo):
    for cmd in (
        r'echo x > "E:\Qlik Apps\a.qvw"',
        r"echo x >> 'C:\Mis Docs\b.qvf'",
        r'Remove-Item "E:\Qlik Apps\a.qvw"',
    ):
        r = _bash(trabajo, cmd)
        assert r.returncode == 2 and "BLOQUEADO" in r.stderr, cmd
    for cmd in (
        r'echo x > "E:\Qlik Apps\salida.txt"',
        r'cat "E:\Qlik Apps\a.qvw" > "E:\Qlik Apps\salida.txt"',
    ):
        r = _bash(trabajo, cmd)
        assert r.returncode == 0 and r.stderr == "", cmd


# --- revision final: ningun agente registra una aprobacion en GitHub ---
def test_gh_que_registra_aprobacion_bloquea(trabajo):
    for cmd in (
        'gh pr comment 5 --body "Aprobado abc1234"',
        "gh pr review 5 --comment -b 'se ve bien'",
        "gh pr review 5 --approve",
        "gh api -X POST repos/x/y/issues/5/comments -f body=ok",
        "gh api --method PATCH repos/x/y/issues/comments/9 -f body=ok",
        "gh api repos/x/y/pulls/5/reviews -X post -f event=COMMENT",
        "gh api repos/x/y/pulls/5/reviews -f event=COMMENT",
        "git status && gh pr review 5 --request-changes -b no",
    ):
        r = _bash(trabajo, cmd)
        assert r.returncode == 2 and "BLOQUEADO" in r.stderr, cmd
        assert "a mano" in r.stderr, cmd
    r = correr_hook(_evento(trabajo, "PowerShell", command="gh pr review 5 --approve"))
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr


def test_gh_de_lectura_pasa(trabajo):
    for cmd in (
        "gh api repos/x/y/pulls/1",
        "gh pr view 5",
        "gh pr view 5 --comments",
        "gh api repos/x/y/issues/5/comments --paginate",
        "gh api repos/x/y/pulls/5/reviews --paginate",
        "gh pr create --title 'Cambio 001' --body-file cuerpo.md",
        "echo Aprobado",
    ):
        r = _bash(trabajo, cmd)
        assert r.returncode == 0 and r.stderr == "", cmd


# --- una caida imprevista del hook no deja pasar una app Qlik ---------------------------
def _main_con_caida(monkeypatch, evento: dict, funcion: str):
    """Corre main() en el proceso con `funcion` del hook forzada a lanzar una excepcion."""
    import io
    hook = _hook()

    def falla(*a, **k):
        raise RuntimeError("caida forzada")

    monkeypatch.setattr(hook, funcion, falla)
    crudo = json.dumps(evento, ensure_ascii=False).encode("utf-8")
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(crudo), encoding="utf-8"))
    err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    monkeypatch.setattr(sys, "stderr", err)
    with pytest.raises(SystemExit) as salida:
        hook.main()
    err.flush()
    return salida.value.code, err.buffer.getvalue().decode("utf-8")


def test_caida_imprevista_con_app_qlik_bloquea(tmp_path, monkeypatch):
    for evento, funcion in (
        (_evento(tmp_path, "Bash", command="cat E:/Qlik/Ventas.QVW"), "_motivo_bash"),
        (_evento(tmp_path, "Write", file_path=str(tmp_path / "a.qvf"), content="x"), "_ruta_destino"),
    ):
        codigo, err = _main_con_caida(monkeypatch, evento, funcion)
        assert codigo == 2 and "BLOQUEADO" in err, evento


def test_caida_imprevista_sin_app_qlik_sale_con_el_codigo_de_error(tmp_path, monkeypatch):
    codigo, err = _main_con_caida(monkeypatch, _evento(tmp_path, "Bash", command="ls modelos"), "_motivo_bash")
    assert codigo == 1 and "BLOQUEADO" not in err and "caida forzada" in err
