import pytest

from herramientas.plataforma import detectar, EntradaAmbigua, a_unc, mapa_unidades
from herramientas.plataforma import _parsear_net_use

G = "abcdef12-3456-4abc-8def-1234567890ab"


def test_guid_suelto():
    assert detectar(G.upper()) == {"plataforma": "qlik-sense", "id": G}


def test_url_editor():
    assert detectar(f"https://qs.ejemplo.test/dataloadeditor/app/{G}")["id"] == G


def test_url_de_hoja():
    assert detectar(f"https://qs.ejemplo.test/sense/app/{G}/sheet/abc/state/analysis")["id"] == G


def test_qvw():
    assert detectar(r"E:\Modelo Ventas Mensuales.QVW")["plataforma"] == "qlikview"


def test_qvf():
    assert detectar(r"C:\x\app.qvf")["plataforma"] == "qlik-sense-qvf"


def test_nombre_solo_es_ambiguo():
    with pytest.raises(EntradaAmbigua, match="GUID, la URL de la app o la ruta"):
        detectar("Modelo de prueba")


def test_vacio_es_ambiguo():
    with pytest.raises(EntradaAmbigua, match="GUID, la URL de la app o la ruta"):
        detectar("   ")


def test_comillas_y_espacios():
    assert detectar(f'  "{G}"  ')["id"] == G
    ruta = r"C:\x y\app.qvw"
    assert detectar('"' + ruta + '"')["ruta"] == ruta


def test_ruta_gana_sobre_guid():
    assert detectar(rf"C:\{G}\app.qvw")["plataforma"] == "qlikview"
    assert detectar(rf"C:\{G}\app.qvf")["plataforma"] == "qlik-sense-qvf"


def test_a_unc():
    assert a_unc(r"S:\Stock.qvd", {"S:": r"\\10.0.0.1\QVD"}) == r"\\10.0.0.1\QVD\Stock.qvd"


def test_a_unc_sin_mapa_deja_igual():
    assert a_unc(r"Z:\a.qvd", {}) == r"Z:\a.qvd"


def test_a_unc_minuscula_y_sin_doble_barra():
    assert a_unc(r"s:\x\a.qvd", {"S:": r"\\10.0.0.1\QVD" + "\\"}) == r"\\10.0.0.1\QVD\x\a.qvd"


def test_parsear_net_use():
    texto = (
        "Estado       Local     Remoto                    Red\n"
        "-------------------------------------------------------------------------------\n"
        "Conectado    D:        " + r"\\SERVIDOR-QLIK\Modelos Qlikview\QVD" + " \n"
        "                                                Microsoft Windows Network\n"
        "No disponible K:       " + r"\\ARCHIVOS\CPP" + "             Microsoft Windows Network\n"
        "Conectado    Z:        " + r"\\ARCHIVOS\Comun" + "\n"
        "Se ha completado el comando correctamente.\n"
    )
    assert _parsear_net_use(texto) == {
        "D:": r"\\SERVIDOR-QLIK\Modelos Qlikview\QVD",
        "K:": r"\\ARCHIVOS\CPP",
        "Z:": r"\\ARCHIVOS\Comun",
    }


def test_mapa_unidades_devuelve_dict():
    assert isinstance(mapa_unidades(), dict)
