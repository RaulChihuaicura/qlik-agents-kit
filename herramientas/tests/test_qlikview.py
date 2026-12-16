"""Lectura de un .qvw y de su log sin abrir QlikView. Datos inventados."""
from herramientas import qlikview


def test_script_desde_zlib(qvw_sintetico):
    texto = qlikview.extraer_script(qvw_sintetico)
    assert texto is not None and texto.startswith("///$tab")
    assert "STORE Ventas" in texto


def test_script_ausente():
    assert qlikview.extraer_script(b"nada que ver" * 50) is None


def test_resumen_repetido_cuenta_una_vez(qvw_sintetico):
    res = qlikview.resumenes(qvw_sintetico)
    assert len(res) == 2
    ultimo = res[-1]
    hojas, objetos = qlikview.hojas_y_objetos(ultimo)
    assert [h["id"] for h in hojas] == ["SH01", "SH02"]
    assert len(objetos) == 2
    nombres = [v["qName"] for v in qlikview.variables(ultimo)]
    assert nombres == ["vUno"]  # vViejo solo está en el primer resumen
    assert qlikview.linaje_plano(ultimo) == ["lib://datos/ventas.qvd (qvd)", "RESIDENT Ventas & co"]


def test_shown_value_nunca_sale(qvw_sintetico):
    ultimo = qlikview.resumenes(qvw_sintetico)[-1]
    salida = (qlikview.variables(ultimo), qlikview.hojas_y_objetos(ultimo),
              qlikview.linaje_plano(ultimo), qlikview.tarea(ultimo))
    assert "98765" not in repr(salida)


def test_reservadas_fuera(qvw_sintetico):
    ultimo = qlikview.resumenes(qvw_sintetico)[-1]
    vs = qlikview.variables(ultimo)
    assert all(v["qName"] != "OSUser" for v in vs)
    assert vs == [{"qName": "vUno", "qDefinition": "1", "qIsConfig": True}]


def test_ids_sin_prefijo_y_expresion_colgada(qvw_sintetico):
    hojas, objetos = qlikview.hojas_y_objetos(qlikview.resumenes(qvw_sintetico)[-1])
    assert hojas[0]["tipo"] == "sheet"
    assert hojas[0]["propiedades"] == {"titulo": "Resumen", "hijos": ["CH01", "TB01"]}
    assert hojas[1]["propiedades"]["hijos"] == []
    ch = next(o for o in objetos if o["id"] == "CH01")
    assert ch["tipo"] == "Chart"
    assert ch["propiedades"]["campo"] == "Mes"
    assert ch["propiedades"]["expresiones"] == [
        {"etiqueta": "Monto", "definicion": "Sum(Monto)", "comentario": "suma simple"}]
    tb = next(o for o in objetos if o["id"] == "TB01")
    assert tb["propiedades"]["expresiones"] == []


def test_entidades_html(qvw_sintetico):
    _, objetos = qlikview.hojas_y_objetos(qlikview.resumenes(qvw_sintetico)[-1])
    assert next(o for o in objetos if o["id"] == "CH01")["propiedades"]["titulo"] == "Ventas <mes>"


def test_tarea(qvw_sintetico):
    ultimo = qlikview.resumenes(qvw_sintetico)[-1]
    assert qlikview.tarea(ultimo) == "Recarga diaria"
    assert qlikview.tarea(b"<DocumentSummary><SchedulerTaskName></SchedulerTaskName></DocumentSummary>") is None


def test_log_con_bom_y_prefijo():
    log = ("\ufeff20260101T080000.123-0300 0001 Iniciando\r\n"
           "20260101T080001.200-0300 0002 STORE Ventas INTO [lib://datos/ventas.qvd] (qvd)\r\n"
           "20260101T080002.300-0300 0003 Ventas << x 10 lines fetched\r\n"
           "20260101T080003.400-0300 0004 store [Clientes] into C:\\datos\\clientes.qvd (qvd);\r\n"
           "linea sin prefijo\r\n")
    r = qlikview.leer_log(log.encode("utf-8"))
    assert r["stores"] == [{"tabla": "Ventas", "destino": "lib://datos/ventas.qvd"},
                           {"tabla": "Clientes", "destino": "C:\\datos\\clientes.qvd"}]
    assert r["ultima_fecha"] == "2026-01-01T08:00:03"


def test_log_prefijo_antiguo_y_latin1():
    log = "20260102 09:10:11: 0007 STORE Año INTO x.qvd (qvd)\n".encode("latin-1")
    r = qlikview.leer_log(log)
    assert r["stores"] == [{"tabla": "Año", "destino": "x.qvd"}]
    assert r["ultima_fecha"] == "2026-01-02T09:10:11"


def test_log_destino_con_espacios_y_formas():
    log = ("20260101T080000.000-0300 0001 STORE t INTO ..\\..\\dir\\dir con espacio\\x.qvd(qvd)\r\n"
           "20260101T080001.000-0300 0002 STORE u INTO \"C:\\a b\\u.qvd\" (qvd);\r\n"
           "20260101T080002.000-0300 0003 STORE a INTO [..\\b c\\d.qvd] (qvd);\r\n"
           "20260101T080003.000-0300 0004 STORE v INTO C:\\p q\\v.txt (txt)\r\n"
           "20260101T080004.000-0300 0005 STORE w INTO C:\\p q\\w.qvd;\r\n"
           "20260101T080005.000-0300 0006 STORE z INTO C:\\p q\\z.qvd\r\n")
    r = qlikview.leer_log(log.encode("utf-8"))
    assert [s["destino"] for s in r["stores"]] == [
        "..\\..\\dir\\dir con espacio\\x.qvd", "C:\\a b\\u.qvd", "..\\b c\\d.qvd",
        "C:\\p q\\v.txt", "C:\\p q\\w.qvd", "C:\\p q\\z.qvd"]


def test_log_parentesis_dentro_de_la_ruta():
    log = ("20260101T080000.000-0300 0001 STORE t INTO C:\\dir Copia (2)\\x.qvd (qvd);\r\n"
           "20260101T080001.000-0300 0002 STORE u INTO $(vRuta)x.qvd (qvd)\r\n")
    r = qlikview.leer_log(log.encode("utf-8"))
    assert [s["destino"] for s in r["stores"]] == ["C:\\dir Copia (2)\\x.qvd", "$(vRuta)x.qvd"]


def test_log_vacio():
    assert qlikview.leer_log(b"") == {"stores": [], "ultima_fecha": None}


def test_shown_value_anidado_o_sin_cierre_no_sale():
    anidado = (b"<DocumentSummary><VariableDescription><Name>vA</Name>"
               b"<RawValue>1<ShownValue>98765</ShownValue></RawValue>"
               b"<IsReserved>false</IsReserved><IsConfig>false</IsConfig>"
               b"</VariableDescription></DocumentSummary>")
    vs = qlikview.variables(anidado)
    assert vs == [{"qName": "vA", "qDefinition": "1", "qIsConfig": False}]
    assert "98765" not in repr(vs)

    sin_cierre = (b"<DocumentSummary><VariableDescription><Name>vB</Name><RawValue>2</RawValue>"
                  b"<ShownValue>98765<IsReserved>false</IsReserved>"
                  b"</VariableDescription></DocumentSummary>")
    assert "98765" not in repr(qlikview.variables(sin_cierre))


def test_script_entrada_densa_en_cabeceras_es_rapida(qvw_sintetico):
    import time
    for denso in (b"\x78\x9c" * 200_000, b"\x78\x9c\x00" * 130_000):
        t0 = time.perf_counter()
        assert qlikview.extraer_script(denso) is None
        assert time.perf_counter() - t0 < 10
    t0 = time.perf_counter()
    texto = qlikview.extraer_script(b"\x78\x9c" * 100_000 + qvw_sintetico)
    assert time.perf_counter() - t0 < 10
    assert texto is not None and texto.startswith("///$tab")


def test_id_de_hoja_sin_prefijo_y_los_hijos_siguen_colgados():
    resumen = (b"<DocumentSummary><Sheet><SheetId>Document\\SH01</SheetId><Title>R</Title>"
               b"<ChildObjects><ObjectId>Document\\CH01</ObjectId></ChildObjects></Sheet>"
               b"<SheetObject><ObjectId>Document\\CH01</ObjectId><Type>Bar Chart</Type>"
               b"</SheetObject></DocumentSummary>")
    hojas, objetos = qlikview.hojas_y_objetos(resumen)
    assert [h["id"] for h in hojas] == ["SH01"]
    assert hojas[0]["propiedades"]["hijos"] == [o["id"] for o in objetos] == ["CH01"]
