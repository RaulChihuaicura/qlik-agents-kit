import json

from herramientas.comparar import a_markdown, comparar, main
from herramientas.esquema import nuevo_inventario


def _app(script="", variables=(), objetos=()):
    return {"script": script, "variables": list(variables), "objetos": list(objetos)}


def _obj(tipo, oid, **propiedades):
    return {"id": oid, "tipo": tipo, "propiedades": propiedades}


def _medida(oid, titulo, definicion):
    return _obj("measure", oid, qMetaDef={"title": titulo}, qMeasure={"qDef": definicion})


def test_crlf_no_es_cambio():
    antes = _app(script="LOAD a;\r\nLOAD b;\r\n")
    despues = _app(script="LOAD a;\nLOAD b;\n")
    assert comparar(antes, despues)["script"] == []


def test_script_agregado_da_lineas_de_diff():
    dif = comparar(_app(script="LOAD a;\n"), _app(script="LOAD a;\nLOAD b;\n"))
    assert "+LOAD b;" in dif["script"]
    assert not any(l.startswith("-") and not l.startswith("---") for l in dif["script"])


def test_variable_cambiada():
    antes = _app(variables=[{"qName": "vAnio", "qDefinition": "2025"}, {"qName": "vX", "qDefinition": "1"}])
    despues = _app(variables=[{"qName": "vAnio", "qDefinition": "2026"}, {"qName": "vY", "qDefinition": "1"}])
    dif = comparar(antes, despues)["variables"]
    assert dif["agregadas"] == ["vY"]
    assert dif["eliminadas"] == ["vX"]
    assert [c["nombre"] for c in dif["cambiadas"]] == ["vAnio"]
    assert dif["cambiadas"][0]["antes"] == "2025" and dif["cambiadas"][0]["despues"] == "2026"


def test_medida_agregada():
    antes = _app(objetos=[_medida("m1", "Ventas", "Sum(v)")])
    despues = _app(objetos=[_medida("m1", "Ventas", "Sum(v)"), _medida("m2", "Margen", "Sum(m)")])
    dif = comparar(antes, despues)
    assert dif["medidas"]["agregadas"] == ["Margen"]
    assert dif["medidas"]["eliminadas"] == [] and dif["medidas"]["cambiadas"] == []


def test_medida_cambiada_por_titulo_aunque_cambie_el_id():
    antes = _app(objetos=[_medida("m1", "Ventas", "Sum(v)")])
    despues = _app(objetos=[_medida("zz", "Ventas", "Sum(v*2)")])
    dif = comparar(antes, despues)["medidas"]
    assert dif["cambiadas"] == ["Ventas"] and dif["agregadas"] == []


def test_ids_repetidos_sin_falso_cambio():
    copias = [_obj("table", "dup", title="A"), _obj("table", "dup", title="B")]
    dif = comparar(_app(objetos=copias), _app(objetos=json.loads(json.dumps(copias))))
    assert dif["objetos"]["cambiados"] == []
    assert dif["objetos"]["agregados"] == [] and dif["objetos"]["eliminados"] == []


def test_ids_repetidos_detecta_la_copia_que_cambia():
    antes = _app(objetos=[_obj("table", "dup", title="A"), _obj("table", "dup", title="B")])
    despues = _app(objetos=[_obj("table", "dup", title="A"), _obj("table", "dup", title="C")])
    cambiados = comparar(antes, despues)["objetos"]["cambiados"]
    assert cambiados == [{"tipo": "table", "id": "dup", "n": 2}]


def test_solo_fecha_de_modificacion_no_es_cambio():
    antes = _app(objetos=[_obj("table", "t1", title="A", qMeta={"modifiedDate": "2026-01-01"},
                               anidado={"modifiedDate": "x", "createdDate": "y", "k": 1})])
    despues = _app(objetos=[_obj("table", "t1", title="A", qMeta={"modifiedDate": "2026-02-02"},
                                 anidado={"modifiedDate": "z", "createdDate": "w", "k": 1})])
    assert comparar(antes, despues)["objetos"]["cambiados"] == []


def test_objeto_agregado_y_eliminado():
    antes = _app(objetos=[_obj("table", "a"), _obj("kpi", "b")])
    despues = _app(objetos=[_obj("table", "a"), _obj("pie", "c")])
    dif = comparar(antes, despues)["objetos"]
    assert dif["agregados"] == [{"tipo": "pie", "id": "c", "n": 1}]
    assert dif["eliminados"] == [{"tipo": "kpi", "id": "b", "n": 1}]


def test_markdown_tiene_secciones():
    dif = comparar(_app(script="a\n"), _app(script="b\n"))
    md = a_markdown(dif)
    for seccion in ("## Script", "## Variables", "## Medidas maestras", "## Objetos"):
        assert seccion in md
    assert "```diff" in md
    assert "—" not in md


def test_markdown_neutraliza_nombres_de_la_app():
    antes = _app(variables=[{"qName": "ok", "qDefinition": "1"}])
    despues = _app(variables=[{"qName": "ok", "qDefinition": "1"},
                              {"qName": "x\n# Titulo falso|`", "qDefinition": "1"}])
    md = a_markdown(comparar(antes, despues))
    assert "\n# Titulo falso" not in md


def _escribir(ruta, inv):
    ruta.write_text(json.dumps(inv), encoding="utf-8")


def _inv(script):
    inv = nuevo_inventario("qlik-sense", "o", "app", "1.0.0")
    inv["script"] = script
    return inv


def test_cli_escribe_markdown(tmp_path):
    _escribir(tmp_path / "a.json", _inv("x\n"))
    _escribir(tmp_path / "b.json", _inv("y\n"))
    salida = tmp_path / "dif.md"
    assert main([str(tmp_path / "a.json"), str(tmp_path / "b.json"), "-o", str(salida)]) == 0
    contenido = salida.read_bytes().decode("utf-8")
    assert "## Script" in contenido and "\r" not in contenido


def test_cli_version_desconocida(tmp_path, capsys):
    mala = _inv("x\n")
    mala["version_esquema"] = 99
    _escribir(tmp_path / "a.json", mala)
    _escribir(tmp_path / "b.json", _inv("y\n"))
    assert main([str(tmp_path / "a.json"), str(tmp_path / "b.json")]) == 1
    assert "esquema" in capsys.readouterr().err.lower()


def test_cli_archivo_faltante_o_corrupto(tmp_path, capsys):
    _escribir(tmp_path / "b.json", _inv("y\n"))
    assert main([str(tmp_path / "no.json"), str(tmp_path / "b.json")]) == 1
    (tmp_path / "c.json").write_text("{no es json", encoding="utf-8")
    assert main([str(tmp_path / "c.json"), str(tmp_path / "b.json")]) == 1
    (tmp_path / "d.json").write_text("{}", encoding="utf-8")
    assert main([str(tmp_path / "d.json"), str(tmp_path / "b.json")]) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err


def test_cli_sin_salida_imprime_markdown(tmp_path, capsys):
    _escribir(tmp_path / "a.json", _inv("x\n"))
    _escribir(tmp_path / "b.json", _inv("y\n"))
    assert main([str(tmp_path / "a.json"), str(tmp_path / "b.json")]) == 0
    assert "## Script" in capsys.readouterr().out


def _tabla(nombre, campos):
    return {"nombre": nombre, "campos": None if campos is None else [{"nombre": c} for c in campos],
            "n_filas": 1, "sintetica": False}


def _con_modelo(tablas):
    app = _app()
    app["modelo_datos"] = {"tablas": tablas, "llaves": [], "origen": "motor",
                           "tipo_inferido": "estrella"}
    return app


def _con_linaje(lee=(), escribe=()):
    app = _app()
    app["linaje"] = {"lee": [{"fuente": f, "tipo": "qvd"} for f in lee],
                     "escribe": [{"tabla": "T", "destino": d} for d in escribe],
                     "internas": {"resident": 0, "inline": 0},
                     "origen": {"lee": "x", "escribe": "y"}}
    return app


def test_campo_agregado():
    antes = _con_modelo([_tabla("Ventas", ["id"]), _tabla("Viejo", ["a"])])
    despues = _con_modelo([_tabla("Ventas", ["id", "monto"]), _tabla("Nueva", ["b"])])
    m = comparar(antes, despues)["modelo"]
    assert m["tablas"] == {"agregadas": ["Nueva"], "eliminadas": ["Viejo"]}
    assert m["campos"]["agregados"] == ["Nueva.b", "Ventas.monto"]
    assert m["campos"]["eliminados"] == ["Viejo.a"]
    md = a_markdown(comparar(antes, despues))
    assert "## Modelo de datos" in md and "`Ventas.monto`" in md


def test_fuente_eliminada():
    antes = _con_linaje(lee=["lib://a/x.qvd", "lib://a/y.qvd"], escribe=["lib://o/z.qvd"])
    despues = _con_linaje(lee=["lib://a/x.qvd", "lib://a/n.qvd"], escribe=[])
    ln = comparar(antes, despues)["linaje"]
    assert ln["lee"] == {"agregadas": ["lib://a/n.qvd"], "eliminadas": ["lib://a/y.qvd"]}
    assert ln["escribe"] == {"agregadas": [], "eliminadas": ["lib://o/z.qvd"]}
    assert "## Linaje" in a_markdown(comparar(antes, despues))


def test_v1_contra_v2_dice_sin_dato():
    dif = comparar(_app(), _con_modelo([_tabla("T", ["a"])]))
    assert dif["modelo"] == {"tablas": "sin dato en antes", "campos": "sin dato en antes"}
    assert comparar(_app(), _con_linaje(lee=["a"]))["linaje"] == {
        "lee": "sin dato en antes", "escribe": "sin dato en antes"}
    assert "sin dato en antes" in a_markdown(dif).lower()


def test_sin_dato_dice_cual():
    con = _con_modelo([_tabla("T", ["a"])])
    assert comparar(con, _app())["modelo"]["tablas"] == "sin dato en después"
    assert comparar(_app(), _app())["modelo"]["tablas"] == "sin dato en las dos"
    assert comparar(_con_linaje(lee=["a"]), _app())["linaje"]["lee"] == "sin dato en después"
    assert comparar(_app(), _app())["linaje"]["escribe"] == "sin dato en las dos"
    sin_campos = _con_modelo([_tabla("T", None)])
    assert comparar(con, sin_campos)["modelo"]["campos"] == "sin dato en después"
    assert comparar(sin_campos, sin_campos)["modelo"]["campos"] == "sin dato en las dos"
    assert "sin dato en después" in a_markdown(comparar(con, _app())).lower()


def test_qlikview_sin_campos_compara_tablas_pero_no_campos():
    antes = _con_modelo([_tabla("A", None)])
    despues = _con_modelo([_tabla("A", None), _tabla("B", None)])
    m = comparar(antes, despues)["modelo"]
    assert m["tablas"]["agregadas"] == ["B"]
    assert m["campos"] == "sin dato en las dos"


def test_salida_en_carpeta_nueva(tmp_path):
    _escribir(tmp_path / "a.json", _inv("x\n"))
    _escribir(tmp_path / "b.json", _inv("y\n"))
    salida = tmp_path / "nueva" / "sub" / "dif.md"
    assert main([str(tmp_path / "a.json"), str(tmp_path / "b.json"), "-o", str(salida)]) == 0
    assert salida.exists()


def test_comparar_v2_contra_v3_no_compara_definiciones():
    antes = _app(variables=[{"qName": "vHoy", "qDefinition": "45981"},
                            {"qName": "vVieja", "qDefinition": "1"}])
    antes["version_esquema"] = 2
    despues = _app(variables=[{"qName": "vHoy", "qDefinition": "Today()",
                               "origen_definicion": "script-let", "n_asignaciones": 1},
                              {"qName": "vNueva", "qDefinition": "2",
                               "origen_definicion": "script-set", "n_asignaciones": 1}])
    despues["version_esquema"] = 3
    dif = comparar(antes, despues)["variables"]
    assert dif["cambiadas"] == []
    assert dif["agregadas"] == ["vNueva"] and dif["eliminadas"] == ["vVieja"]
    assert dif["sin_definiciones"] == ["antes"]
    md = a_markdown(comparar(antes, despues))
    seccion = md.split("## Variables", 1)[1].split("## Medidas maestras", 1)[0]
    assert "antes" in seccion and "después" not in seccion
    assert "45981" not in seccion and "Today()" not in seccion
    assert "`vNueva`" in seccion


def test_cli_v2_contra_v3_nombra_cual(tmp_path):
    a = _inv("x\n")
    a["version_esquema"] = 2
    a["variables"] = [{"qName": "vHoy", "qDefinition": "45981"}]
    b = _inv("x\n")
    b["variables"] = [{"qName": "vHoy", "qDefinition": "Today()",
                       "origen_definicion": "script-let", "n_asignaciones": 1}]
    _escribir(tmp_path / "a.json", b)
    _escribir(tmp_path / "b.json", a)
    salida = tmp_path / "dif.md"
    assert main([str(tmp_path / "a.json"), str(tmp_path / "b.json"), "-o", str(salida)]) == 0
    seccion = salida.read_text(encoding="utf-8").split("## Variables", 1)[1]
    seccion = seccion.split("## Medidas maestras", 1)[0]
    assert "después" in seccion and "45981" not in seccion
