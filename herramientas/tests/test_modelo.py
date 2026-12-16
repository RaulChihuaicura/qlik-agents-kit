import json

import pytest

from herramientas.esquema import TIPOS_MODELO
from herramientas.modelo import inferir_tipo, proyectar_tablas


def t(nombre, campos=None, sintetica=False):
    return {"nombre": nombre, "campos": campos, "n_filas": 1, "sintetica": sintetica}


def m(tablas, llaves):
    return {"tablas": tablas, "llaves": llaves, "origen": "motor"}


def test_proyeccion_descarta_claves_desconocidas():
    respuesta = {
        "qtr": [{"qName": "Ventas", "qNoOfRows": 10, "qIsSynthetic": False, "qSample": ["s"],
                 "qComment": "c", "qFields": [{"qName": "id", "qValue": "v", "qText": "t",
                                                "qSample": "x", "qnNonNulls": 5}]}],
        "qk": [{"qKeyFields": ["id"], "qTables": ["Ventas", "Otra"], "qValue": "v", "qText": "t"}],
    }
    salida = proyectar_tablas(respuesta)
    texto = json.dumps(salida)
    for prohibida in ("qSample", "qValue", "qText", "qComment", "qnNonNulls"):
        assert prohibida not in texto
    assert salida == {
        "tablas": [{"nombre": "Ventas", "campos": ["id"], "n_filas": 10, "sintetica": False}],
        "llaves": [{"campos": ["id"], "tablas": ["Ventas", "Otra"]}],
        "origen": "motor",
    }


def test_proyeccion_defaults():
    salida = proyectar_tablas({"qtr": [{"qName": "A", "qFields": []}]})
    assert salida["tablas"][0]["n_filas"] is None
    assert salida["tablas"][0]["sintetica"] is False
    assert salida["llaves"] == []


def test_proyeccion_sin_qtr_levanta():
    with pytest.raises(ValueError):
        proyectar_tablas({"qk": []})


def test_inferir_sin_dato():
    assert inferir_tipo(None) == "sin dato"
    assert inferir_tipo(m([], [])) == "sin dato"


def test_inferir_mixto_por_sintetica():
    assert inferir_tipo(m([t("A", sintetica=True), t("B")], [{"campos": ["x"], "tablas": ["A", "B"]}])) == "mixto"


def test_inferir_tabla_unica():
    assert inferir_tipo(m([t("A", ["x"])], [])) == "tabla única"


def test_inferir_vinculo():
    tablas = [t("Link", ["k1", "k2"]), t("A", ["k1", "a"]), t("B", ["k2", "b"])]
    llaves = [{"campos": ["k1"], "tablas": ["Link", "A"]}, {"campos": ["k2"], "tablas": ["Link", "B"]}]
    assert inferir_tipo(m(tablas, llaves)) == "vínculo"


def test_inferir_estrella():
    tablas = [t("Hechos", ["a", "b", "m"]), t("DimA", ["a", "x"]), t("DimB", ["b", "y"])]
    llaves = [{"campos": ["a"], "tablas": ["Hechos", "DimA"]}, {"campos": ["b"], "tablas": ["Hechos", "DimB"]}]
    assert inferir_tipo(m(tablas, llaves)) == "estrella"


def test_inferir_estrella_dos_tablas():
    tablas = [t("A", ["k", "x"]), t("B", ["k", "y"])]
    assert inferir_tipo(m(tablas, [{"campos": ["k"], "tablas": ["A", "B"]}])) == "estrella"


def test_inferir_copo():
    tablas = [t("H", ["a", "m"]), t("D", ["a", "b", "nombre"]), t("S", ["b", "c", "z"]), t("U", ["c", "w"])]
    llaves = [{"campos": ["a"], "tablas": ["H", "D"]}, {"campos": ["b"], "tablas": ["D", "S"]},
              {"campos": ["c"], "tablas": ["S", "U"]}]
    assert inferir_tipo(m(tablas, llaves)) == "copo"


def test_inferir_mixto_por_ciclo():
    tablas = [t("A", ["x", "y", "p"]), t("B", ["x", "z", "q"]), t("C", ["y", "z", "r"])]
    llaves = [{"campos": ["x"], "tablas": ["A", "B"]}, {"campos": ["z"], "tablas": ["B", "C"]},
              {"campos": ["y"], "tablas": ["A", "C"]}]
    assert inferir_tipo(m(tablas, llaves)) == "mixto"


def test_inferir_mixto_tablas_sueltas():
    tablas = [t("A", ["x"]), t("B", ["y"])]
    assert inferir_tipo(m(tablas, [])) == "mixto"
    assert inferir_tipo(m(tablas, None)) == "mixto"


def test_todos_los_tipos_cubiertos():
    assert set(TIPOS_MODELO) == {"tabla única", "estrella", "copo", "vínculo", "mixto", "sin dato"}


def test_proyeccion_descarta_hojas_con_forma_de_objeto():
    r = {"qtr": [{"qName": "A", "qNoOfRows": 1, "qFields": [{"qName": "k"}]}],
         "qk": [{"qKeyFields": [{"qName": "k", "qValue": "SECRET"}, "k"],
                 "qTables": [{"qText": "SECRET"}, "A"]}]}
    s = proyectar_tablas(r)
    assert s["llaves"] == [{"campos": ["k"], "tablas": ["A"]}]
    assert "SECRET" not in json.dumps(s)


def test_proyeccion_descarta_qname_no_str():
    r = {"qtr": [{"qName": None, "qFields": []}, {"qName": {"qValue": "SECRET"}},
                 {"qName": "B", "qFields": [{"qName": None}, {"qName": "c"}]}]}
    s = proyectar_tablas(r)
    assert s["tablas"] == [{"nombre": "B", "campos": ["c"], "n_filas": None, "sintetica": False}]


def test_proyeccion_qnoofrows_bool_o_no_int_es_none():
    r = {"qtr": [{"qName": "A", "qNoOfRows": True}, {"qName": "B", "qNoOfRows": "SECRET"},
                 {"qName": "C", "qNoOfRows": 5}]}
    assert [t["n_filas"] for t in proyectar_tablas(r)["tablas"]] == [None, None, 5]


def test_proyeccion_ignora_qnrows_a_nivel_de_tabla():
    # En la Engine API `qnRows` es de cada campo (FieldInTableData); la tabla trae `qNoOfRows`.
    r = {"qtr": [{"qName": "A", "qnRows": 7}, {"qName": "B", "qnRows": 7, "qNoOfRows": 3}]}
    assert [t["n_filas"] for t in proyectar_tablas(r)["tablas"]] == [None, 3]


def test_proyeccion_nulls_explicitos_son_vacios():
    r = {"qtr": [{"qName": "A", "qFields": None}], "qk": None}
    s = proyectar_tablas(r)
    assert s["tablas"][0]["campos"] == [] and s["llaves"] == []
    assert proyectar_tablas({"qtr": None})["tablas"] == []


def test_inferir_mixto_por_llave_compuesta():
    tablas = [t("A", ["x", "y", "p"]), t("B", ["x", "y", "q"])]
    assert inferir_tipo(m(tablas, [{"campos": ["x", "y"], "tablas": ["A", "B"]}])) == "mixto"
