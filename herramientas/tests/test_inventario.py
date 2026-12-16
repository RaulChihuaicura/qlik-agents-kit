import pytest

from herramientas import extraer_sense, inventario
from herramientas.escanear_credenciales import MARCA, caminos_con_credencial
from herramientas.esquema import nuevo_inventario
from herramientas.inventario import CredencialDetectada, escribir, redactar_arbol, redactar_secciones


def _inv():
    return nuevo_inventario("qlik-sense", "g", "app", "t")


def test_mismo_objeto_en_los_dos_modulos():
    assert extraer_sense.escribir is inventario.escribir
    assert extraer_sense.CredencialDetectada is inventario.CredencialDetectada


def test_redacta_conexiones_y_linaje():
    inv = _inv()
    crudo = {"linaje": {"lee": [{"fuente": "ODBC CONNECT TO x (" + "p" + "wd=Q9;)"}]}}
    redactar_secciones(inv, crudo)
    assert "Q9" not in str(inv["linaje"])
    assert inv["redacciones"]["total"] >= 1
    assert inv["redacciones"]["rutas"] == ["linaje.lee[0].fuente"]


def test_redactar_secciones_ignora_lo_ausente_y_cuenta_lineas_del_script():
    inv = _inv()
    redactar_secciones(inv, {"script": "CONNECT TO 'x' (Pass" + 'word="Q1");\n', "otra": {"a": 1}})
    assert "Q1" not in inv["script"] and "otra" not in inv
    assert inv["redacciones"]["lineas_script"] == [1]


def test_escribir_atomico_sin_temporales(tmp_path):
    inv = _inv()
    inv["objetos"] = [{"id": "o", "propiedades": {"d": "Pass" + "word=Q5;"}}]
    with pytest.raises(CredencialDetectada):
        escribir(inv, tmp_path)
    assert list(tmp_path.glob(".extraccion-*.tmp")) == []
    assert not (tmp_path / "extraccion.json").exists()


@pytest.mark.parametrize("valor", [12345678, 1.5, {"minLength": 8}, ["x", {"a": 5}]])
def test_redactar_arbol_redacta_todo_escalar_bajo_clave_secreta(valor):
    rutas = []
    copia, n = redactar_arbol({"p" + "wd": valor}, "r", rutas)
    assert caminos_con_credencial(copia) == []
    assert n == len(rutas) >= 1
    assert all(r.startswith("r.pwd") for r in rutas)


def test_redactar_arbol_anidado_y_bool_none_intactos():
    rutas = []
    k = "pass" + "word"
    copia, n = redactar_arbol({k: ["x", {"a": 5, "b": True, "c": None, "d": ""}]}, "r", rutas)
    assert copia == {k: [MARCA, {"a": MARCA, "b": True, "c": None, "d": ""}]}
    assert n == 2 and rutas == [f"r.{k}[0]", f"r.{k}[1].a"]


def test_escribir_acepta_password_numerico_redactado(tmp_path):
    inv = _inv()
    k = "pass" + "word"
    redactar_secciones(inv, {"objetos": [{"id": "o", "propiedades": {k: 12345678}}]})
    assert inv["objetos"][0]["propiedades"][k] == MARCA
    assert escribir(inv, tmp_path).exists()


def test_clave_con_aspecto_de_credencial_no_se_renombra_y_escribir_rechaza(tmp_path):
    inv = _inv()
    clave = "p" + "wd=Q9;"
    redactar_secciones(inv, {"objetos": [{"id": "o", "propiedades": {clave: "v"}}]})
    assert clave in inv["objetos"][0]["propiedades"]
    with pytest.raises(CredencialDetectada) as e:
        escribir(inv, tmp_path)
    assert "Q9" not in str(e.value)
