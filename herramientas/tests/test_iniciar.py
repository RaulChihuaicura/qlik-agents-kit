import hashlib
import json
import sys
from pathlib import Path

import pytest

from herramientas import config_kit
from herramientas.iniciar import iniciar, main

RAIZ = Path(__file__).resolve().parents[2]


def _hashes(carpeta):
    return {str(p.relative_to(carpeta)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(carpeta.rglob("*")) if p.is_file()}


def test_carpeta_vacia_modo_local(tmp_path):
    lineas = iniciar(tmp_path)
    marcador = tmp_path / ".qlik-agents-kit" / "config.json"
    assert json.loads(marcador.read_text(encoding="utf-8")) == {"version": 1, "modo_aprobacion": "local"}
    assert marcador.read_text(encoding="utf-8").endswith("\n")
    assert (tmp_path / "modelos").is_dir() and (tmp_path / "cambios").is_dir()
    assert not (tmp_path / ".claude").exists() and not (tmp_path / "CLAUDE.md").exists()
    assert "creado: .qlik-agents-kit/config.json" in lineas
    assert "creado: .gitignore" in lineas
    assert "*.qvd" in (tmp_path / ".gitignore").read_text(encoding="utf-8")


def test_servidor_va_al_marcador(tmp_path):
    iniciar(tmp_path, servidor="sense.ejemplo.local")
    datos = json.loads((tmp_path / config_kit.MARCADOR).read_text(encoding="utf-8"))
    assert datos["servidor_sense"] == "sense.ejemplo.local"


def test_no_pisa_gitignore_ni_settings(tmp_path):
    (tmp_path / ".gitignore").write_text("propio\n", encoding="utf-8")
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    lineas = iniciar(tmp_path, modo="pr", aprobadores=["ana"])
    assert (tmp_path / ".gitignore").read_text(encoding="utf-8") == "propio\n"
    assert (tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8") == "{}"
    assert "ya existía: .gitignore" in lineas
    assert "ya existía: .claude/settings.json" in lineas
    assert any(l.startswith("aviso:") and "settings.json" in l for l in lineas)


def test_segunda_corrida_no_cambia_nada(tmp_path):
    iniciar(tmp_path, modo="pr", aprobadores=["ana"])
    antes = _hashes(tmp_path)
    lineas = iniciar(tmp_path, modo="pr", aprobadores=["ana"])
    assert _hashes(tmp_path) == antes
    assert not any(l.startswith("creado:") for l in lineas)


def test_marcador_existente_con_otro_modo_no_cambia(tmp_path):
    iniciar(tmp_path)
    lineas = iniciar(tmp_path, modo="pr", aprobadores=["ana"])
    assert config_kit.leer_config(tmp_path)["modo_aprobacion"] == "local"
    assert any(l.startswith("aviso:") and "local" in l for l in lineas)


def test_marcador_invalido_no_se_pisa(tmp_path):
    (tmp_path / ".qlik-agents-kit").mkdir()
    ruta = tmp_path / config_kit.MARCADOR
    ruta.write_text("{roto", encoding="utf-8")
    lineas = iniciar(tmp_path)
    assert ruta.read_text(encoding="utf-8") == "{roto"
    assert any(l.startswith("aviso:") and "no es un JSON válido" in l for l in lineas)


def test_modo_pr_sin_aprobador_falla(tmp_path):
    with pytest.raises(ValueError):
        iniciar(tmp_path, modo="pr")
    assert not (tmp_path / ".qlik-agents-kit").exists()


def test_modo_invalido_falla(tmp_path):
    with pytest.raises(ValueError):
        iniciar(tmp_path, modo="otro")


def test_modo_pr_escribe_permisos_y_aprobadores(tmp_path):
    iniciar(tmp_path, modo="pr", aprobadores=["ana", "luis"])
    settings = json.loads((tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8"))
    plantilla = json.loads((RAIZ / "plantillas" / "settings-modo-pr.json").read_text(encoding="utf-8"))
    assert settings == plantilla
    aprob = json.loads((tmp_path / "config" / "aprobadores.json").read_text(encoding="utf-8"))
    assert aprob == {"aprobadores": ["ana", "luis"]}


def test_avisa_si_hay_carpeta_herramientas_y_git(tmp_path):
    (tmp_path / "herramientas").mkdir()
    (tmp_path / ".git").mkdir()
    lineas = iniciar(tmp_path)
    assert any(l.startswith("aviso:") and "herramientas" in l and "quitar" in l for l in lineas)
    comando = f'& "{Path(sys.executable).as_posix()}" -m herramientas.instalar_hooks'
    assert any(l.startswith("aviso:") and comando in l for l in lineas)


def test_cli_sin_aprobador_sale_con_1(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["--modo", "pr"]) == 1
    assert capsys.readouterr().err.strip()
    assert main([]) == 0


def test_comando_usa_la_forma_unica():
    assert '"${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.iniciar' in (
        RAIZ / "commands" / "iniciar.md").read_text(encoding="utf-8")


def test_marcador_local_con_modo_pr_no_crea_archivos_de_pr(tmp_path):
    iniciar(tmp_path)
    lineas = iniciar(tmp_path, modo="pr", aprobadores=["ana"])
    assert not (tmp_path / ".claude").exists() and not (tmp_path / "config").exists()
    assert any(l.startswith("aviso:") and "editar el marcador a mano" in l for l in lineas)


def test_marcador_pr_con_modo_local_no_cambia_nada(tmp_path):
    iniciar(tmp_path, modo="pr", aprobadores=["ana"])
    antes = _hashes(tmp_path)
    lineas = iniciar(tmp_path, modo="local")
    assert _hashes(tmp_path) == antes
    assert any(l.startswith("aviso:") and "pr" in l for l in lineas)


def test_marcador_invalido_no_crea_archivos_de_modo(tmp_path):
    (tmp_path / ".qlik-agents-kit").mkdir()
    (tmp_path / config_kit.MARCADOR).write_text("{roto", encoding="utf-8")
    iniciar(tmp_path, modo="pr", aprobadores=["ana"])
    assert not (tmp_path / ".claude").exists() and not (tmp_path / "config").exists()


def test_cli_con_archivo_donde_va_carpeta(tmp_path, monkeypatch, capsys):
    (tmp_path / "modelos").write_text("x", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert main([]) == 1
    assert capsys.readouterr().err.strip()


def test_claude_md_previo_queda_identico(tmp_path):
    ruta = tmp_path / "CLAUDE.md"
    ruta.write_bytes("# mío\r\ntexto ñ\r\n".encode("utf-8"))
    antes = ruta.read_bytes()
    iniciar(tmp_path, modo="pr", aprobadores=["ana"])
    assert ruta.read_bytes() == antes


def test_gitignore_sale_con_lf_aunque_la_plantilla_traiga_crlf(tmp_path, monkeypatch):
    from herramientas import iniciar as mod
    falsa = tmp_path / "plugin"
    (falsa / "plantillas").mkdir(parents=True)
    (falsa / "plantillas" / "gitignore").write_bytes(b".venv/\r\n*.qvd\r\n")
    monkeypatch.setattr(mod, "RAIZ_PLUGIN", falsa)
    trabajo = tmp_path / "trabajo"
    trabajo.mkdir()
    iniciar(trabajo)
    assert (trabajo / ".gitignore").read_bytes() == b".venv/\n*.qvd\n"


# --- donde no se inicia -----------------------------------------------------------------
def test_carpeta_del_usuario_se_niega(tmp_path, monkeypatch, capsys):
    casa = tmp_path / "casa"
    casa.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: casa))
    with pytest.raises(ValueError) as e:
        iniciar(casa)
    assert "crea una carpeta para el kit" in str(e.value).lower()
    assert list(casa.iterdir()) == []
    monkeypatch.chdir(casa)
    assert main([]) == 1
    assert "carpeta para el kit" in capsys.readouterr().err
    assert list(casa.iterdir()) == []


def test_raiz_de_unidad_se_niega(tmp_path, monkeypatch):
    creados = []
    monkeypatch.setattr(Path, "mkdir", lambda self, *a, **k: creados.append(self))
    monkeypatch.setattr(Path, "write_text", lambda self, *a, **k: creados.append(self))
    with pytest.raises(ValueError) as e:
        iniciar(Path(tmp_path.anchor))
    assert "carpeta para el kit" in str(e.value)
    assert creados == []


def test_dentro_de_otra_carpeta_de_trabajo_se_niega(tmp_path):
    externa = tmp_path / "externa"
    externa.mkdir()
    iniciar(externa)
    sub = externa / "modelos" / "ventas"
    sub.mkdir(parents=True)
    with pytest.raises(ValueError) as e:
        iniciar(sub)
    assert str(externa.resolve()) in str(e.value)
    assert list(sub.iterdir()) == []


# --- avisos cuando un argumento no se aplica ---------------------------------------------
def test_servidor_con_marcador_existente_avisa(tmp_path):
    iniciar(tmp_path)
    lineas = iniciar(tmp_path, servidor="otro.ejemplo.local")
    assert "servidor_sense" not in (tmp_path / config_kit.MARCADOR).read_text(encoding="utf-8")
    assert ("aviso: .qlik-agents-kit/config.json ya existía y no se cambió; edítalo a mano si hace falta"
            in lineas)


def test_aprobador_con_aprobadores_existente_avisa(tmp_path):
    iniciar(tmp_path, modo="pr", aprobadores=["ana"])
    lineas = iniciar(tmp_path, modo="pr", aprobadores=["luis"])
    aprob = json.loads((tmp_path / "config" / "aprobadores.json").read_text(encoding="utf-8"))
    assert aprob == {"aprobadores": ["ana"]}
    assert ("aviso: config/aprobadores.json ya existía y no se cambió; edítalo a mano si hace falta"
            in lineas)


def test_sin_servidor_ni_aprobador_nuevo_no_avisa_de_mas(tmp_path):
    iniciar(tmp_path)
    lineas = iniciar(tmp_path)
    assert not any("edítalo a mano" in l for l in lineas)


# --- lider a pedido ----------------------------------------------------------------------
def test_lider_a_pedido_va_al_marcador(tmp_path):
    iniciar(tmp_path, lider="a_pedido")
    datos = json.loads((tmp_path / config_kit.MARCADOR).read_text(encoding="utf-8"))
    assert datos == {"version": 1, "modo_aprobacion": "local", "lider": "a_pedido"}


def test_sin_lider_el_marcador_no_trae_la_clave(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main([]) == 0
    datos = json.loads((tmp_path / config_kit.MARCADOR).read_text(encoding="utf-8"))
    assert "lider" not in datos


def test_cli_lider_a_pedido(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["--lider", "a_pedido"]) == 0
    assert config_kit.modo_lider(tmp_path) == "a_pedido"


def test_lider_invalido_falla(tmp_path):
    with pytest.raises(ValueError):
        iniciar(tmp_path, lider="otro")
    assert not (tmp_path / ".qlik-agents-kit").exists()


def test_marcador_existente_con_otro_lider_no_cambia(tmp_path):
    iniciar(tmp_path)
    antes = _hashes(tmp_path)
    lineas = iniciar(tmp_path, lider="a_pedido")
    assert _hashes(tmp_path) == antes
    assert any(l.startswith("aviso:") and "siempre" in l and "a_pedido" in l for l in lineas)


def test_marcador_a_pedido_con_lider_por_omision_avisa(tmp_path):
    iniciar(tmp_path, lider="a_pedido")
    lineas = iniciar(tmp_path)
    assert config_kit.modo_lider(tmp_path) == "a_pedido"
    assert any(l.startswith("aviso:") and "a_pedido" in l for l in lineas)


def test_mismo_lider_no_avisa(tmp_path):
    iniciar(tmp_path, lider="a_pedido")
    lineas = iniciar(tmp_path, lider="a_pedido")
    assert not any(l.startswith("aviso:") for l in lineas)


def test_comando_pasa_a_pedido_y_nombra_el_comando_del_lider():
    texto = (RAIZ / "commands" / "iniciar.md").read_text(encoding="utf-8")
    assert 'argument-hint: "[local|pr] [a_pedido]"' in texto
    assert "--lider a_pedido" in texto and "/qlik-agents-kit:lider" in texto
