import pytest

from herramientas.esquema import (
    VERSION_ESQUEMA,
    VERSIONES_SOPORTADAS,
    TIPOS_MODELO,
    PLATAFORMAS,
    CAMPOS_OPCIONALES,
    nuevo_inventario,
    validar,
    EsquemaDesconocido,
    exigir_version,
)


def _inv(plataforma="qlik-sense"):
    return nuevo_inventario(plataforma, "qs.ejemplo.test", "App Prueba", "0.1")


def test_nuevo_inventario_valida():
    inv = _inv()
    assert validar(inv) == []
    assert inv["version_esquema"] == VERSION_ESQUEMA
    assert inv["medidas_maestras_aplica"] is True
    assert set(inv["sin_dato"]) == set(CAMPOS_OPCIONALES)
    assert all(inv[c] is None for c in CAMPOS_OPCIONALES)
    assert inv["redacciones"] == {"total": 0, "lineas_script": []}


def test_qlikview_sin_medidas_maestras():
    assert _inv("qlikview")["medidas_maestras_aplica"] is False


def test_campo_nulo_sin_razon_es_problema():
    inv = _inv()
    del inv["sin_dato"]["linaje"]
    assert "linaje es null sin razón en sin_dato" in validar(inv)


def test_clave_con_punto_en_sin_dato_se_acepta():
    inv = _inv()
    inv["sin_dato"]["administracion.dueno"] = "no disponible"
    assert validar(inv) == []


def test_plataforma_invalida():
    with pytest.raises(ValueError):
        nuevo_inventario("otra", "o", "a", "0.1")
    inv = _inv()
    inv["plataforma"] = "otra"
    assert any("plataforma" in p for p in validar(inv))


def test_falta_clave():
    inv = _inv()
    del inv["script"]
    assert any("script" in p for p in validar(inv))


def test_version_desconocida_levanta():
    inv = _inv()
    inv["version_esquema"] = 4
    with pytest.raises(EsquemaDesconocido) as e:
        exigir_version(inv)
    assert "4" in str(e.value) and str(VERSION_ESQUEMA) in str(e.value)
    assert any("version_esquema" in p for p in validar(inv))


def test_exigir_version_ok():
    assert exigir_version(_inv()) is None


def _modelo():
    return {
        "tablas": [
            {"nombre": "Ventas", "campos": ["a", "b"], "n_filas": 10, "sintetica": False}
        ],
        "llaves": [{"campos": ["a"], "tablas": ["Ventas", "Clientes"]}],
        "origen": "motor",
        "tipo_inferido": "estrella",
    }


def test_nuevo_inventario_es_v3():
    assert VERSION_ESQUEMA == 3
    assert VERSIONES_SOPORTADAS == (1, 2, 3)
    assert _inv()["version_esquema"] == 3
    assert "estrella" in TIPOS_MODELO and "sin dato" in TIPOS_MODELO


def test_v1_se_acepta_v4_no():
    inv = _inv()
    inv["version_esquema"] = 1
    assert exigir_version(inv) is None
    assert validar(inv) == []
    inv["version_esquema"] = 4
    with pytest.raises(EsquemaDesconocido):
        exigir_version(inv)


def _variable(origen, definicion):
    return {"qName": "v", "qDefinition": definicion, "origen_definicion": origen,
            "n_asignaciones": 0}


def test_v3_exige_origen():
    inv = _inv()
    inv["variables"] = [_variable("script-let", "Today()"), _variable("sin dato", None)]
    assert validar(inv) == []
    inv["variables"] = [{"qName": "v", "qDefinition": "1"}]
    assert any("origen_definicion" in p for p in validar(inv))
    inv["variables"] = [_variable("recarga", "1")]
    assert any("origen_definicion" in p for p in validar(inv))
    inv["variables"] = [_variable("sin dato", "45981")]
    assert any("qDefinition" in p for p in validar(inv))
    inv["variables"] = [_variable("interfaz", None)]
    assert any("qDefinition" in p for p in validar(inv))


def test_v2_se_acepta():
    inv = _inv()
    inv["version_esquema"] = 2
    inv["variables"] = [{"qName": "v", "qDefinition": "45981"}]
    assert exigir_version(inv) is None
    assert validar(inv) == []


def test_modelo_valido():
    inv = _inv()
    inv["modelo_datos"] = _modelo()
    assert validar(inv) == []
    inv["modelo_datos"]["llaves"] = None
    inv["modelo_datos"]["tablas"][0]["campos"] = None
    inv["modelo_datos"]["tablas"][0]["n_filas"] = None
    assert validar(inv) == []


def test_tabla_sin_nombre():
    inv = _inv()
    inv["modelo_datos"] = _modelo()
    inv["modelo_datos"]["tablas"][0]["nombre"] = ""
    assert "modelo_datos.tablas[0] sin nombre" in validar(inv)


def test_modelo_origen_invalido():
    inv = _inv()
    inv["modelo_datos"] = _modelo()
    inv["modelo_datos"]["origen"] = "otro"
    assert any("modelo_datos.origen" in p for p in validar(inv))


def test_tipo_inferido_fuera_de_lista():
    inv = _inv()
    inv["modelo_datos"] = _modelo()
    inv["modelo_datos"]["tipo_inferido"] = "galaxia"
    assert any("tipo_inferido" in p for p in validar(inv))


def test_linaje_valido_y_sin_tipo():
    inv = _inv()
    inv["linaje"] = {
        "lee": [{"fuente": "lib://x/a.qvd", "tipo": "qvd"}],
        "escribe": [{"tabla": "T", "destino": "lib://x/t.qvd"}],
        "internas": {"resident": 1, "inline": 0},
        "origen": {"lee": "GetLineage", "escribe": "script"},
    }
    assert validar(inv) == []
    inv["linaje"]["lee"][0]["tipo"] = ""
    assert "linaje.lee[0] sin tipo" in validar(inv)


def test_conexiones_forma():
    inv = _inv()
    inv["conexiones"] = [{"nombre": "c", "tipo": None, "ruta_real": None}]
    assert validar(inv) == []
    inv["conexiones"] = [{"tipo": "folder", "ruta_real": None}]
    assert "conexiones[0] sin nombre" in validar(inv)


def test_administracion_falta_clave():
    inv = _inv()
    inv["administracion"] = {
        "dueno": None, "stream": None, "publicada": None,
        "publicada_el": None, "tarea_recarga": None, "ultima_recarga": None,
    }
    assert validar(inv) == []
    del inv["administracion"]["stream"]
    assert any("administracion" in p and "stream" in p for p in validar(inv))


def test_cobertura_acepta_claves_extra():
    inv = _inv()
    inv["cobertura"] = {"resumenes": 3, "graficos_sin_expresiones": 2}
    assert validar(inv) == []
