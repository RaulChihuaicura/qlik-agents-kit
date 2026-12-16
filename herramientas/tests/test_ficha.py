from pathlib import Path

import pytest

from herramientas.ficha import CAMPOS_FICHA, leer_ficha, validar_ficha

RAIZ = Path(__file__).resolve().parents[2]


def _ficha_ok():
    return {
        "plataforma": "qlik-sense",
        "app_publicada": "11111111-1111-4111-8111-111111111111",
        "copia_trabajo": None,
        "dueno_tecnico": "Alguien",
        "area_negocio": "Finanzas",
        "tipo_modelo": None,
        "tipo_modelo_confirmado_por": None,
        "ultima_extraccion": "2026-11-20",
    }


def test_plantilla_llena_valida(tmp_path):
    # Las fichas reales viven en la carpeta de trabajo; aquí se llena la plantilla del kit.
    plantilla = (RAIZ / "plantillas" / "ficha.md").read_text(encoding="utf-8")
    assert set(leer_ficha(RAIZ / "plantillas" / "ficha.md")) == set(CAMPOS_FICHA)
    llena = plantilla
    for campo, valor in _ficha_ok().items():
        llena = llena.replace(f"\n{campo}:\n", f"\n{campo}: {valor or ''}\n")
    ruta = tmp_path / "ficha.md"
    ruta.write_text(llena, encoding="utf-8")
    assert validar_ficha(leer_ficha(ruta)) == []


def test_ficha_base_valida():
    assert validar_ficha(_ficha_ok()) == []


def test_campo_ausente_es_problema():
    f = _ficha_ok()
    del f["area_negocio"]
    assert any("area_negocio" in p for p in validar_ficha(f))


def test_letra_de_unidad_es_problema():
    f = _ficha_ok()
    f["plataforma"] = "qlikview"
    f["app_publicada"] = r"G:\Modelos\app.qvw"
    assert any("letra de unidad" in p for p in validar_ficha(f))


def test_sense_exige_guid():
    f = _ficha_ok()
    f["app_publicada"] = "no-es-guid"
    assert any("GUID" in p for p in validar_ficha(f))


def test_plataforma_desconocida():
    f = _ficha_ok()
    f["plataforma"] = "excel"
    assert any("plataforma" in p for p in validar_ficha(f))


def test_tipo_sin_confirmador_es_problema():
    f = _ficha_ok()
    f["tipo_modelo"] = "estrella"
    assert any("tipo_modelo_confirmado_por" in p for p in validar_ficha(f))
    f["tipo_modelo_confirmado_por"] = "Ana"
    assert validar_ficha(f) == []


def test_tipo_fuera_de_lista():
    f = _ficha_ok()
    f["tipo_modelo"] = "galaxia"
    f["tipo_modelo_confirmado_por"] = "Ana"
    assert any("tipo_modelo" in p for p in validar_ficha(f))


def test_fecha_invalida_y_date_aceptada():
    import datetime

    f = _ficha_ok()
    f["ultima_extraccion"] = "20/11/2026"
    assert any("ultima_extraccion" in p for p in validar_ficha(f))
    f["ultima_extraccion"] = datetime.date(2026, 11, 20)
    assert validar_ficha(f) == []


def test_plantilla_vacia_lista_faltantes():
    ficha = leer_ficha(RAIZ / "plantillas" / "ficha.md")
    assert set(CAMPOS_FICHA) <= set(ficha)
    problemas = validar_ficha(ficha)
    assert any("plataforma" in p for p in problemas)
    assert any("app_publicada" in p for p in problemas)
    assert not any("falta" in p for p in problemas)


def test_sin_frontmatter_levanta(tmp_path):
    ruta = tmp_path / "ficha.md"
    ruta.write_text("# sin frontmatter\n", encoding="utf-8")
    with pytest.raises(ValueError):
        leer_ficha(ruta)
