import json

from herramientas.cruzar_campos import cruzar, expresiones, main


def _inv(campos, objetos=None, variables=None, llaves=None, plataforma="qlik-sense"):
    return {
        "plataforma": plataforma,
        "modelo_datos": {"tablas": [{"nombre": "T", "campos": campos, "n_filas": 1, "sintetica": False}],
                         "llaves": llaves or [], "origen": "motor", "tipo_inferido": "sin dato"},
        "objetos": objetos or [],
        "variables": variables or [],
    }


def _medida(oid, titulo, qdef, etiqueta=None):
    m = {"qDef": qdef}
    if etiqueta:
        m["qLabel"] = etiqueta
    return {"id": oid, "tipo": "measure", "propiedades": {"qMeasure": m, "qMetaDef": {"title": titulo}}}


def _grafico(oid, qdef):
    return {"id": oid, "tipo": "barchart", "propiedades": {"qHyperCubeDef": {
        "qMeasures": [{"qDef": {"qDef": qdef}}], "qDimensions": []}}}


def test_campo_usado_con_corchetes():
    inv = _inv(["Nombre cliente"], [_grafico("o1", "Count([Nombre cliente])")])
    assert cruzar(inv)["campos_sin_uso"] == []


def test_campo_usado_sin_corchetes():
    inv = _inv(["Ventas"], [_grafico("o1", "Sum(Ventas)")])
    assert cruzar(inv)["campos_sin_uso"] == []


def test_campo_sin_uso():
    inv = _inv(["Ventas", "Margen", "Ventas2"], [_grafico("o1", "Sum(Ventas2)")])
    r = cruzar(inv)
    assert r["aplica"] is True and r["razon"] is None
    assert r["campos_sin_uso"] == ["Margen", "Ventas"]  # palabra entera y mayusculas
    assert cruzar(_inv(["ventas"], [_grafico("o1", "Sum(Ventas)")]))["campos_sin_uso"] == ["ventas"]


def test_llave_no_es_sin_uso():
    inv = _inv(["id", "otro"], llaves=[{"campos": ["id"], "tablas": ["T", "U"]}])
    r = cruzar(inv)
    assert r["llaves"] == ["id"] and r["campos_sin_uso"] == ["otro"]


def test_referencia_inexistente_con_donde():
    inv = _inv(["Ventas"], [_grafico("o1", "Sum([Fantasma])"), _medida("m1", "Total", "Sum([Fantasma])")],
               variables=[{"qName": "vX", "qDefinition": "Sum([Fantasma]) + [$Dim]"}])
    r = cruzar(inv)
    assert r["referencias_inexistentes"] == [
        {"nombre": "Fantasma", "donde": ["medida Total", "objeto o1", "variable vX"]}]


def test_comentario_no_cuenta():
    inv = _inv(["Ventas", "Margen"], [_grafico("o1", "Sum(Margen) // Ventas\n/* [Otro] */")])
    r = cruzar(inv)
    assert r["campos_sin_uso"] == ["Ventas"] and r["referencias_inexistentes"] == []


def test_dentro_de_expansion_no_cuenta():
    inv = _inv(["Ventas"], [_grafico("o1", "Sum($(=[NoExiste]) * [Ventas])")])
    assert cruzar(inv)["referencias_inexistentes"] == []


def test_titulo_de_maestra_no_es_inexistente():
    inv = _inv(["Ventas"], [
        _medida("m1", "Venta neta", "Sum(Ventas)", etiqueta="Neta"),
        _grafico("o1", "[Venta neta] + [Neta] + [vX]")],
        variables=[{"qName": "vX", "qDefinition": "1"}])
    assert cruzar(inv)["referencias_inexistentes"] == []


def test_qlikview_no_aplica():
    inv = _inv(None, [{"id": "o1", "tipo": "Table", "propiedades": {
        "campo": "Cliente", "expresiones": [{"etiqueta": "", "definicion": "Sum(Ventas)", "comentario": ""}]}}],
        plataforma="qlikview")
    r = cruzar(inv)
    assert r["aplica"] is False and r["razon"]
    assert r["campos_sin_uso"] == [] and r["llaves"] == [] and r["referencias_inexistentes"] == []
    assert expresiones(inv) == [("objeto o1", "Cliente"), ("objeto o1", "Sum(Ventas)")]
    assert cruzar({"plataforma": "qlik-sense", "modelo_datos": None})["aplica"] is False


def test_salida_sin_texto_de_expresion():
    inv = _inv(["Ventas"], [_grafico("o1", "Sum([Fantasma]) * 12345")])
    assert "12345" not in json.dumps(cruzar(inv))


def test_cli(tmp_path, capsys):
    (tmp_path / "extraccion.json").write_text(json.dumps(_inv(["Ventas"])), encoding="utf-8")
    assert main([str(tmp_path)]) == 0
    assert "1" in capsys.readouterr().out
    assert main([str(tmp_path / "no")]) == 1


def _dim(oid, campo):
    return {"id": oid, "tipo": "table", "propiedades": {"qHyperCubeDef": {
        "qDimensions": [{"qDef": {"qFieldDefs": [campo]}}]}}}


def test_dimension_simple_con_espacios_es_uso():
    assert cruzar(_inv(["Nombre cliente"], [_dim("o1", "Nombre cliente")]))["campos_sin_uso"] == []
    assert cruzar(_inv(["Nombre cliente"], [_dim("o1", "Nombre cliente x")]))["campos_sin_uso"] == \
        ["Nombre cliente"]
    assert cruzar(_inv(["Nombre cliente"], [_dim("o1", "nombre cliente")]))["campos_sin_uso"] == \
        ["Nombre cliente"]


def test_expresiones_de_atributo_y_color():
    obj = {"id": "o1", "tipo": "barchart", "propiedades": {"qHyperCubeDef": {"qMeasures": [{
        "qDef": {"qDef": "1"},
        "qAttributeExpressions": [{"qExpression": "If(Margen>0,1)"}]}]},
        "color": {"colorExpression": "[Fantasma]"}}}
    r = cruzar(_inv(["Margen", "Otro"], [obj]))
    assert r["campos_sin_uso"] == ["Otro"]
    assert r["referencias_inexistentes"] == [{"nombre": "Fantasma", "donde": ["objeto o1"]}]
