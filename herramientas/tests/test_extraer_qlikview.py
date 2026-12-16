import json
import os

from herramientas.esquema import validar
from herramientas.extraer_qlikview import armar_inventario, main
from herramientas.plataforma import detectar

LOG = (b"20260101T080000.123-0300 0012 STORE Ventas INTO [lib://datos/ventas.qvd] (qvd);\r\n"
       b"20260101T080500.000-0300 0012 STORE Otra INTO e:\\sal\\otra.qvd (qvd);\r\n")
RAZON_LOG = "no hay .qvw.log junto al archivo: activar 'Generar archivo de registro' en el documento"


def test_armar_qlikview_valida(qvw_sintetico):
    inv = armar_inventario(r"E:\Carga.qvw", qvw_sintetico, LOG, {})
    assert validar(inv) == []
    assert inv["plataforma"] == "qlikview"
    assert inv["medidas_maestras_aplica"] is False
    assert inv["app"] == "Carga"
    assert inv["conexiones"] is None
    assert inv["sin_dato"]["conexiones"] == "no aplica en QlikView: las rutas están en el script"
    assert [t["nombre"] for t in inv["modelo_datos"]["tablas"]] == ["Ventas", "Otra"]
    assert inv["modelo_datos"]["origen"] == "store-log"
    assert inv["linaje"]["origen"] == {"lee": "LineageInfo", "escribe": "log"}
    assert inv["linaje"]["internas"] == {"resident": 1, "inline": 0}
    adm = inv["administracion"]
    assert adm["ultima_recarga"] == "2026-01-01T08:05:00"
    assert adm["tarea_recarga"][0]["nombre"] == "Recarga diaria"
    assert inv["sin_dato"]["administracion.dueno"] == "QlikView no guarda el dueño en el archivo"
    # hojas, objetos y variables salen de un solo resumen; objetos_leidos incluye las hojas
    cob = inv["cobertura"]
    assert (cob["hojas"], cob["objetos_leidos"], cob["objetos_huerfanos"]) == (2, 4, 0)
    assert cob["resumenes"] == 2
    assert cob["graficos_sin_expresiones"] == 0
    assert [v["qName"] for v in inv["variables"]] == ["vUno"]
    assert "98765" not in json.dumps(inv)


def test_letra_del_linaje_no_se_traduce(qvw_sintetico):
    # Una ruta con letra en el linaje o en el log es local del servidor que recargó: el mapa de
    # unidades del analista no le corresponde y se guarda tal cual. El origen sí va en UNC.
    raw = qvw_sintetico.replace(b"lib://datos/ventas.qvd (qvd)", b"e:\\a.qvd")
    log = b"20260101T080000.000-0300 0001 STORE t INTO e:\\sal\\t.qvd (qvd)\r\n"
    inv = armar_inventario(r"E:\Carga.qvw", raw, log, {"E:": r"\\srv\rec"})
    assert inv["linaje"]["lee"] == [{"fuente": r"e:\a.qvd", "tipo": "qvd"}]
    assert inv["linaje"]["escribe"] == [{"tabla": "t", "destino": r"e:\sal\t.qvd"}]
    assert inv["origen"] == r"\\srv\rec\Carga.qvw"


def test_relativa_sube_por_encima_de_la_unidad_mapeada(qvw_sintetico):
    # La E: del analista apunta a la carpeta del .qvw: los `..` suben por la ruta UNC y no se
    # pierden contra la raíz de la unidad.
    log = b"20260101T080000.000-0300 0001 STORE y INTO ..\\..\\QVD\\y.qvd (qvd)\r\n"
    raw = qvw_sintetico.replace(b"lib://datos/ventas.qvd (qvd)", b"..\\..\\QVD\\z.qvd")
    inv = armar_inventario(r"E:\x.qvw", raw, log, {"E:": r"\\srv\share\a\b"})
    assert inv["linaje"]["escribe"] == [{"tabla": "y", "destino": r"\\srv\share\QVD\y.qvd"}]
    assert {"fuente": r"\\srv\share\QVD\z.qvd", "tipo": "qvd"} in inv["linaje"]["lee"]
    assert inv["origen"] == r"\\srv\share\a\b\x.qvw"


def test_destino_relativo_se_resuelve_contra_la_carpeta(qvw_sintetico):
    log = b"20260101T080000.000-0300 0001 STORE t INTO ..\\..\\x\\y y.qvd(qvd)\r\n"
    inv = armar_inventario("\\\\srv\\a\\b\\c\\Carga.qvw", qvw_sintetico, log, {})
    assert inv["linaje"]["escribe"] == [{"tabla": "t", "destino": "\\\\srv\\a\\x\\y y.qvd"}]


def test_store_en_lineage_no_es_lectura_y_bd_no_filtra(qvw_sintetico):
    extra = (b"<LineageInfo><Discriminator>{STORE - ..\\d\\x.qvd(qvd)};</Discriminator></LineageInfo>"
             b"<LineageInfo><Discriminator>AUTOGENERATE;</Discriminator></LineageInfo>"
             b"<LineageInfo><Discriminator>BD x;k=v ;</Discriminator></LineageInfo>")
    raw = qvw_sintetico.replace(b"<TaskInfo>", extra + b"<TaskInfo>")
    inv = armar_inventario("E:\\Carga.qvw", raw, None, {})
    fuentes = [f["fuente"] for f in inv["linaje"]["lee"]]
    assert not any("STORE" in f for f in fuentes)
    assert "[CONEXION]" in fuentes
    assert "k=v" not in json.dumps(inv)


def test_sin_log_razon(qvw_sintetico):
    inv = armar_inventario(r"E:\Carga.qvw", qvw_sintetico, None, {})
    assert inv["modelo_datos"] is None
    assert inv["sin_dato"]["modelo_datos"] == RAZON_LOG
    assert inv["linaje"]["escribe"] == []
    assert validar(inv) == []


def test_tarea_vacia_lleva_razon(qvw_sintetico):
    inv = armar_inventario(r"E:\C.qvw", qvw_sintetico.replace(b"Recarga diaria", b""), LOG, {})
    assert inv["administracion"]["tarea_recarga"] is None
    assert inv["sin_dato"]["administracion.tarea_recarga"] == (
        "sin dato en el archivo; el Publisher no se consulta")
    assert validar(inv) == []


def test_main_no_escribe_junto_al_qvw(tmp_path, qvw_sintetico, capsys):
    carpeta = tmp_path / "origen"
    carpeta.mkdir()
    (carpeta / "Carga.qvw").write_bytes(qvw_sintetico)
    (carpeta / "Carga.qvw.log").write_bytes(LOG)
    antes = {p.name: p.read_bytes() for p in carpeta.iterdir()}
    salida = tmp_path / "salida"
    assert main([str(carpeta / "Carga.qvw"), "--salida", str(salida)]) == 0
    assert {p.name: p.read_bytes() for p in carpeta.iterdir()} == antes
    inv = json.loads((salida / "extraccion.json").read_text(encoding="utf-8"))
    assert inv["plataforma"] == "qlikview" and inv["modelo_datos"] is not None
    assert "Listo" in capsys.readouterr().out


def test_main_ruta_relativa_queda_absoluta(tmp_path, qvw_sintetico, monkeypatch):
    carpeta = tmp_path / "origen"
    carpeta.mkdir()
    (carpeta / "Carga.qvw").write_bytes(qvw_sintetico)
    monkeypatch.chdir(carpeta)
    salida = tmp_path / "salida"
    assert main(["Carga.qvw", "--salida", str(salida)]) == 0
    inv = json.loads((salida / "extraccion.json").read_text(encoding="utf-8"))
    assert os.path.isabs(inv["origen"])


def test_main_rechaza_salida_en_la_carpeta_del_qvw(tmp_path, qvw_sintetico, monkeypatch, capsys):
    (tmp_path / "Carga.qvw").write_bytes(qvw_sintetico)
    monkeypatch.chdir(tmp_path)
    assert main(["Carga.qvw", "--salida", "."]) == 1
    assert "carpeta del .qvw" in capsys.readouterr().err
    assert [p.name for p in tmp_path.iterdir()] == ["Carga.qvw"]


def test_main_rechaza_salida_dentro_de_la_carpeta_del_qvw(tmp_path, qvw_sintetico, capsys):
    (tmp_path / "Carga.qvw").write_bytes(qvw_sintetico)
    assert main([str(tmp_path / "Carga.qvw"), "--salida", str(tmp_path / "sub")]) == 1
    assert "carpeta del .qvw" in capsys.readouterr().err
    assert main([str(tmp_path / "Carga.qvw"), "--salida", str(tmp_path / "sub" / "otra")]) == 1
    assert [p.name for p in tmp_path.iterdir()] == ["Carga.qvw"]


def test_main_acepta_carpeta_hermana(tmp_path, qvw_sintetico):
    origen = tmp_path / "origen"
    origen.mkdir()
    (origen / "Carga.qvw").write_bytes(qvw_sintetico)
    # El nombre empieza igual que la carpeta del .qvw, pero no está dentro de ella.
    hermana = tmp_path / "origen-salida"
    assert main([str(origen / "Carga.qvw"), "--salida", str(hermana)]) == 0
    assert (hermana / "extraccion.json").is_file()
    assert [p.name for p in origen.iterdir()] == ["Carga.qvw"]


def test_main_rechaza_guid(tmp_path, capsys):
    g = "22222222-2222-4222-8222-222222222222"
    assert main([g, "--salida", str(tmp_path)]) == 1
    assert "extraer_sense" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_main_archivo_inexistente(tmp_path, capsys):
    assert main([str(tmp_path / "origen" / "no.qvw"), "--salida", str(tmp_path / "s")]) == 1
    assert "Error de sistema" in capsys.readouterr().err


def test_detectar_ruta_gana_a_guid():
    r = detectar(r"\\srv\c\22222222-2222-4222-8222-222222222222\a.qvw")
    assert r["plataforma"] == "qlikview"


def test_store_a_url_en_el_log_se_reduce(qvw_sintetico):
    clave = "to" + "ken=abc"
    log = ("20260101T080000.000-0300 0001 STORE t INTO [https://h.com/x.qvd?" + clave
           + "] (qvd)\r\n").encode()
    inv = armar_inventario(r"E:\Carga.qvw", qvw_sintetico, log, {})
    assert inv["linaje"]["escribe"] == [{"tabla": "t", "destino": "https://h.com/[REDACTADO]"}]
    assert clave not in json.dumps(inv)


def test_extraccion_qlikview_no_guarda_resultado_let(qvw_sintetico):
    # En QlikView el RawValue de una variable de LET es el resultado de la recarga.
    raw = qvw_sintetico.replace(b"<RawValue>1</RawValue>", b"<RawValue>98765</RawValue>")
    assert b"<RawValue>98765</RawValue>" in raw
    inv = armar_inventario(r"E:\Carga.qvw", raw, LOG, {})
    assert "98765" not in json.dumps(inv)
    assert inv["variables"][0]["qDefinition"] == "1"
    assert inv["variables"][0]["origen_definicion"] == "script-let"
    assert inv["cobertura"]["variables"] == {"script": 1, "interfaz": 0, "sin_dato": 0,
                                             "asignaciones_multiples": 0}
    assert inv["version_extractor"] == "1.1.0"
    assert validar(inv) == []


def test_extraccion_qlikview_variable_de_for_each_no_guarda_valor():
    # Falla cerrado: una variable que el script nombra sin LET ni SET (la de un FOR EACH) no
    # conserva su RawValue, que es el último valor de datos que tomó el ciclo.
    import zlib

    from herramientas.tests.conftest import SCRIPT_QVW, _resumen_qvw
    script = SCRIPT_QVW + "FOR EACH vCli IN FieldValueList('Cliente')\r\nNEXT vCli\r\n"
    bloque = b"\x01\x02\x03" + script.encode("utf-8") + b"\x01\x02\x03\x04\x05" + b"x" * 300
    extra = ("<VariableDescription><Name>vCli</Name><RawValue>SECRETO</RawValue>"
             "<ShownValue>1</ShownValue><IsReserved>false</IsReserved>"
             "<IsConfig>false</IsConfig></VariableDescription>")
    raw = (b"QVW\x00" * 8 + b"\x00\xff" * 50 + zlib.compress(bloque) + b"\x00" * 20
           + _resumen_qvw(extra) + b"\x00\x00")
    inv = armar_inventario(r"E:\Carga.qvw", raw, LOG, {})
    assert "SECRETO" not in json.dumps(inv)
    por_nombre = {v["qName"]: v for v in inv["variables"]}
    assert por_nombre["vCli"]["origen_definicion"] == "sin dato"
    assert por_nombre["vUno"]["origen_definicion"] == "script-let"
    assert validar(inv) == []
