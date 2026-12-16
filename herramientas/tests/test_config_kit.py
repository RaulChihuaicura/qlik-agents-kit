import json

import pytest

from herramientas import config_kit, qlik_sense


def test_servidor_sale_de_config_kit(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "kit.json").write_text('{"servidor_sense": "qs.ejemplo.test"}', encoding="utf-8")
    monkeypatch.setattr(config_kit, "RAIZ_PLUGIN", tmp_path)
    assert config_kit.servidor_sense() == "qs.ejemplo.test"


def test_qlik_sense_no_tiene_servidor_en_el_codigo():
    assert not hasattr(qlik_sense, "SERVIDOR")


def test_sin_clave_levanta_con_la_ruta(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "kit.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(config_kit, "RAIZ_PLUGIN", tmp_path)
    with pytest.raises(ValueError, match="kit.json"):
        config_kit.servidor_sense()


def test_kit_ejemplo_del_repo_trae_un_servidor_ficticio():
    datos = json.loads((config_kit.RAIZ_PLUGIN / "config" / "kit.ejemplo.json").read_text(encoding="utf-8"))
    assert datos["servidor_sense"] == "qs.ejemplo.test"


def test_sin_kit_json_el_error_dice_como_configurar(tmp_path, monkeypatch):
    monkeypatch.setattr(config_kit, "RAIZ_PLUGIN", tmp_path)
    with pytest.raises(ValueError, match="iniciar --servidor"):
        config_kit.servidor_sense()


def _marcador(raiz, **extra):
    (raiz / ".qlik-agents-kit").mkdir(parents=True, exist_ok=True)
    datos = {"version": 1, "modo_aprobacion": "local", **extra}
    (raiz / ".qlik-agents-kit" / "config.json").write_text(json.dumps(datos), encoding="utf-8")


def test_buscar_raiz_desde_subcarpeta(tmp_path):
    _marcador(tmp_path)
    sub = tmp_path / "cambios" / "001"
    sub.mkdir(parents=True)
    assert config_kit.buscar_raiz(sub) == tmp_path.resolve()


def test_buscar_raiz_desde_archivo_y_con_barras(tmp_path):
    _marcador(tmp_path)
    (tmp_path / "a").mkdir()
    f = tmp_path / "a" / "x.txt"
    f.write_text("x", encoding="utf-8")
    assert config_kit.buscar_raiz(f) == tmp_path.resolve()
    assert config_kit.buscar_raiz(str(tmp_path / "a").replace("\\", "/")) == tmp_path.resolve()


def test_buscar_raiz_sin_marcador_devuelve_none(tmp_path):
    assert config_kit.buscar_raiz(tmp_path) is None


def test_carpeta_sin_archivo_no_cuenta(tmp_path):
    (tmp_path / ".qlik-agents-kit").mkdir()
    assert config_kit.buscar_raiz(tmp_path) is None


def test_leer_config_y_modo(tmp_path):
    _marcador(tmp_path, modo_aprobacion="pr")
    assert config_kit.modo_aprobacion(tmp_path) == "pr"


def test_leer_config_rechaza_modo_desconocido(tmp_path):
    _marcador(tmp_path, modo_aprobacion="github")
    with pytest.raises(ValueError, match="local"):
        config_kit.leer_config(tmp_path)


def test_leer_config_rechaza_faltante_json_y_version(tmp_path):
    with pytest.raises(ValueError):
        config_kit.leer_config(tmp_path)
    (tmp_path / ".qlik-agents-kit").mkdir()
    (tmp_path / ".qlik-agents-kit" / "config.json").write_text("no json", encoding="utf-8")
    with pytest.raises(ValueError):
        config_kit.leer_config(tmp_path)
    (tmp_path / ".qlik-agents-kit" / "config.json").write_text('{"version": 2, "modo_aprobacion": "local"}', encoding="utf-8")
    with pytest.raises(ValueError, match="version"):
        config_kit.leer_config(tmp_path)


def test_servidor_de_la_carpeta_manda(tmp_path, monkeypatch):
    plugin = tmp_path / "plugin"
    (plugin / "config").mkdir(parents=True)
    (plugin / "config" / "kit.json").write_text('{"servidor_sense": "qs.plugin.test"}', encoding="utf-8")
    monkeypatch.setattr(config_kit, "RAIZ_PLUGIN", plugin)
    trabajo = tmp_path / "trabajo"
    _marcador(trabajo, servidor_sense="qs.carpeta.test")
    assert config_kit.servidor_sense(trabajo) == "qs.carpeta.test"
    sin = tmp_path / "otra"
    _marcador(sin)
    assert config_kit.servidor_sense(sin) == "qs.plugin.test"


def test_ruta_con_espacio_y_tilde(tmp_path):
    raiz = tmp_path / "José Pérez" / "trabajo"
    _marcador(raiz)
    (raiz / "c").mkdir()
    assert config_kit.buscar_raiz(raiz / "c") == raiz.resolve()
    assert config_kit.modo_aprobacion(raiz) == "local"


# --- lider a pedido ----------------------------------------------------------------------
def test_modo_lider_por_omision_es_siempre(tmp_path):
    _marcador(tmp_path)
    assert config_kit.modo_lider(tmp_path) == "siempre"


def test_modo_lider_a_pedido(tmp_path):
    _marcador(tmp_path, lider="a_pedido")
    assert config_kit.modo_lider(tmp_path) == "a_pedido"


def test_leer_config_rechaza_lider_desconocido(tmp_path):
    _marcador(tmp_path, lider="otro")
    with pytest.raises(ValueError, match="lider"):
        config_kit.leer_config(tmp_path)
