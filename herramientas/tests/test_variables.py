"""Variables con la definición del script, nunca con el valor que dejó la recarga."""
import copy

from herramientas.variables import ORIGENES_DEFINICION, asignaciones, definir_variables


def _sense(nombre, definicion, script_created=True):
    return {"qName": nombre, "qDefinition": definicion, "qIsScriptCreated": script_created}


def _qlikview(nombre, definicion):
    return {"qName": nombre, "qDefinition": definicion, "qIsConfig": False}


def test_origenes():
    assert ORIGENES_DEFINICION == ("script-let", "script-set", "interfaz", "sin dato")


def test_let_toma_el_script_no_el_valor():
    salida, resumen = definir_variables([_sense("vHoy", "45981")], "LET vHoy = Today();",
                                        "qlik-sense")
    v = salida[0]
    assert v["qDefinition"] == "Today()"
    assert v["origen_definicion"] == "script-let"
    assert v["n_asignaciones"] == 1
    assert "45981" not in repr(salida)
    assert resumen == {"script": 1, "interfaz": 0, "sin_dato": 0, "asignaciones_multiples": 0}


def test_set_con_expansion_queda_escrito():
    script = "SET vRuta = '$(vBase)\\qvd\\';\r\n"
    salida, _ = definir_variables([_qlikview("vRuta", "\\\\srv\\x\\qvd\\")], script, "qlikview")
    assert salida[0]["qDefinition"] == "'$(vBase)\\qvd\\'"
    assert salida[0]["origen_definicion"] == "script-set"


def test_ultima_asignacion_y_multiples():
    script = "LET vA = 1;\nLOAD x FROM t.qvd (qvd);\nLET vA = vA + 1;\n"
    salida, resumen = definir_variables([_sense("vA", "2")], script, "qlik-sense")
    assert salida[0]["qDefinition"] == "vA + 1"
    assert salida[0]["n_asignaciones"] == 2
    assert resumen["asignaciones_multiples"] == 1
    assert [a["definicion"] for a in asignaciones(script)["va"]] == ["1", "vA + 1"]


def test_punto_y_coma_entre_comillas():
    script = "LET v = 'a;b' & Chr(59);\nSET w = [x;y] & \"c;d\";"
    a = asignaciones(script)
    assert a["v"][0]["definicion"] == "'a;b' & Chr(59)"
    assert a["w"][0]["definicion"] == "[x;y] & \"c;d\""


def test_definicion_de_varias_lineas_queda_con_lf():
    script = "LET vX = If(a = 1,\r\n  'uno;',\r\n  'otro');\r\nSET vY = 2;"
    a = asignaciones(script)
    assert a["vx"][0]["definicion"] == "If(a = 1,\n  'uno;',\n  'otro')"
    assert a["vy"][0]["definicion"] == "2"


def test_nombre_entre_corchetes_y_mayusculas():
    a = asignaciones("let [v Uno] = 1;")
    assert a["v uno"] == [{"tipo": "LET", "nombre": "v Uno", "definicion": "1"}]
    salida, _ = definir_variables([_sense("V UNO", "1")], "let [v Uno] = 1;", "qlik-sense")
    assert salida[0]["origen_definicion"] == "script-let"


def test_despues_de_then():
    a = asignaciones("IF 1=1 THEN LET vX = 2; END IF")
    assert a["vx"][0]["definicion"] == "2"
    b = asignaciones("IF a THEN\n  x = 1;\nELSE SET vY = 3;\nEND IF\nDO LET vZ = 4; LOOP")
    assert b["vy"][0]["tipo"] == "SET" and b["vz"][0]["definicion"] == "4"


def test_let_en_cualquier_posicion_cuenta():
    # Falla cerrado: un LET o SET en cualquier posición se toma como asignación. Un falso positivo
    # (el SET de un UPDATE de SQL) solo cambia un valor por texto del script.
    a = asignaciones("TRACE SET vSi = 2;\nSQL UPDATE t SET campo = 1;\nOFFSET x = 3;")
    assert a["vsi"][0]["definicion"] == "2"
    assert a["campo"][0]["definicion"] == "1"
    assert "x" not in a


SECRETO = "SECRETO"


def _qv_definir(script, *nombres):
    salida, _ = definir_variables([_qlikview(n, SECRETO) for n in nombres], script, "qlikview")
    assert SECRETO not in repr(salida)
    return {v["qName"]: v for v in salida}


def test_when_y_unless_se_reconocen():
    v = _qv_definir("WHEN 1=1 LET vX = Peek('x');\nUNLESS IsNull(y) SET vY = 3;", "vX", "vY")
    assert (v["vX"]["origen_definicion"], v["vX"]["qDefinition"]) == ("script-let", "Peek('x')")
    assert (v["vY"]["origen_definicion"], v["vY"]["qDefinition"]) == ("script-set", "3")


def test_case_de_switch_se_reconoce():
    v = _qv_definir("SWITCH vA\nCASE 1 LET vC = Peek('c');\nEND SWITCH", "vC")
    assert v["vC"]["qDefinition"] == "Peek('c')"


def test_variable_de_for_each_es_sin_dato():
    script = "FOR EACH vCli IN FieldValueList('Cliente')\n  TRACE $(vCli);\nNEXT vCli"
    v = _qv_definir(script, "vCli")
    assert v["vCli"]["origen_definicion"] == "sin dato" and v["vCli"]["qDefinition"] is None


def test_variable_de_for_es_sin_dato():
    v = _qv_definir("FOR i = 1 TO 3\n  TRACE $(i);\nNEXT", "i")
    assert v["i"]["origen_definicion"] == "sin dato"


def test_nombre_dinamico_con_espacios_es_sin_dato():
    script = "LET v$(i + 1) = Peek('x');"
    assert asignaciones(script)["v$(i + 1)"][0]["definicion"] == "Peek('x')"
    v = _qv_definir(script, "v2")
    assert v["v2"]["origen_definicion"] == "sin dato"


def test_comilla_suelta_no_se_traga_el_let_siguiente():
    script = "SET vRegion = O'Higgins;\nLET vTotal = Peek('Total');"
    v = _qv_definir(script, "vRegion", "vTotal")
    assert v["vTotal"]["origen_definicion"] in ("script-let", "sin dato")
    assert v["vRegion"]["origen_definicion"] == "script-set"


def test_comillas_cierran_en_el_salto_de_linea():
    a = asignaciones("SET vA = 'abierta\nx;\nSET vB = 2;")
    assert a["va"][0]["definicion"] == "'abierta\nx"
    assert a["vb"][0]["definicion"] == "2"


def test_interfaz_qlikview_nombre_no_mencionado_se_conserva():
    salida, _ = definir_variables([_qlikview("vColorFondo", "RGB(1,2,3)")],
                                  "LET vUno = 1;\nLOAD a FROM t.qvd (qvd);", "qlikview")
    assert salida[0]["origen_definicion"] == "interfaz"
    assert salida[0]["qDefinition"] == "RGB(1,2,3)"


def test_qlikview_nombre_mencionado_entre_corchetes_es_sin_dato():
    salida, _ = definir_variables([_qlikview("v Uno", SECRETO)], "TRACE [v Uno];", "qlikview")
    assert salida[0]["origen_definicion"] == "sin dato"
    assert SECRETO not in repr(salida)


def test_describir_variables_solo_origenes_validos():
    from herramientas.variables import describir_variables
    inv = {"variables": [{"origen_definicion": "interfaz"}, {}], "cobertura": {}}
    linea = describir_variables(inv)
    assert "1 interfaz" in linea and "None" not in linea


def test_asignacion_comentada_no_cuenta():
    a = asignaciones("// LET vX = 1;\n/* SET vY = 2; */\nREM LET vZ = 3;\nLET vW = 4;")
    assert "vx" not in a and "vy" not in a and "vz" not in a
    assert a["vw"][0]["definicion"] == "4"


def test_nombre_dinamico_queda_sin_dato():
    salida, resumen = definir_variables([_sense("v1", "777")], "LET v$(i) = Peek('x');",
                                        "qlik-sense")
    assert salida[0]["origen_definicion"] == "sin dato"
    assert salida[0]["qDefinition"] is None
    assert salida[0]["n_asignaciones"] == 0
    assert "777" not in repr(salida)
    assert resumen["sin_dato"] == 1


def test_interfaz_sense_se_conserva():
    salida, resumen = definir_variables([_sense("vColor", "RGB(1,2,3)", script_created=False)],
                                        "LET vOtra = 1;", "qlik-sense")
    assert salida[0]["qDefinition"] == "RGB(1,2,3)"
    assert salida[0]["origen_definicion"] == "interfaz"
    assert resumen["interfaz"] == 1
    # El motor omite qIsScriptCreated cuando es falso.
    sin_clave = [{"qName": "vColor", "qDefinition": "RGB(1,2,3)"}]
    assert definir_variables(sin_clave, "", "qlik-sense")[0][0]["origen_definicion"] == "interfaz"


def test_qlikview_con_include_es_sin_dato():
    script = "$(Must_Include=..\\comun\\variables.qvs);\nLET vUno = 1;"
    entrada = [_qlikview("vUno", "1"), _qlikview("vFecha", "45981")]
    salida, resumen = definir_variables(entrada, script, "qlikview")
    assert salida[0]["origen_definicion"] == "script-let"
    assert salida[1]["origen_definicion"] == "sin dato" and salida[1]["qDefinition"] is None
    assert "45981" not in repr(salida)
    script_minus = "$(include=x.qvs);"
    assert definir_variables([_qlikview("vFecha", "45981")], script_minus,
                             "qlikview")[0][0]["origen_definicion"] == "sin dato"
    assert resumen == {"script": 1, "interfaz": 0, "sin_dato": 1, "asignaciones_multiples": 0}


def test_qlikview_nombre_dinamico_sin_include_es_sin_dato():
    salida, resumen = definir_variables([_qlikview("v1", "777")], "LET v$(i) = Peek('x');",
                                        "qlikview")
    assert salida[0]["origen_definicion"] == "sin dato"
    assert salida[0]["qDefinition"] is None
    assert "777" not in repr(salida)
    assert resumen["sin_dato"] == 1


def test_qlikview_sin_include_es_interfaz():
    salida, _ = definir_variables([_qlikview("vColor", "RGB(1,2,3)")], "LET vUno = 1;",
                                  "qlikview")
    assert salida[0]["origen_definicion"] == "interfaz"
    assert salida[0]["qDefinition"] == "RGB(1,2,3)"


def test_no_muta_la_entrada():
    entrada = [_sense("vHoy", "45981"), _sense("vX", "9")]
    original = copy.deepcopy(entrada)
    definir_variables(entrada, "LET vHoy = Today();", "qlik-sense")
    assert entrada == original
