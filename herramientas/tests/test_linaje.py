import json

from herramientas.esquema import nuevo_inventario, validar
from herramientas.linaje import (
    armar_conexiones,
    armar_linaje,
    clasificar,
    escrituras,
    fuente_publicable,
    referencias_lib,
    resolver_lib,
)

QRS = [
    {"name": "Datos QV", "type": "folder", "connectionstring": "\\\\srv\\rec\\"},
    {"name": "Maestro", "type": "ODBC",
     "connectionstring": "DSN=x;" + "U" + "ID=u;P" + "WD=k"},
]


def test_from_comentado_no_cuenta():
    s = "// LOAD * FROM [lib://X/b.qvd];\nLOAD * FROM [lib://Datos QV/a.qvd] (qvd);"
    assert referencias_lib(s) == ["lib://Datos QV/a.qvd"]


def test_referencias_formas_y_orden():
    s = (
        "LOAD * FROM lib://Z/a.qvd (qvd);\n"
        "load * from [lib://Datos QV/Excel/m.xlsx] (ooxml, embedded labels, table is Hoja1);\n"
        "STORE T into 'lib://Datos QV/qvd/x.qvd' (qvd);\n"
        "BINARY [lib://Datos QV/app.qvw];\n"
        "LOAD * FROM [lib://Z/a.qvd] (qvd);"
    )
    assert referencias_lib(s) == [
        "lib://Z/a.qvd",
        "lib://Datos QV/Excel/m.xlsx",
        "lib://Datos QV/qvd/x.qvd",
        "lib://Datos QV/app.qvw",
    ]


def test_resolver_folder():
    r = resolver_lib("lib://datos qv/qvd/ventas region/m.qvd", QRS)
    assert r == "\\\\srv\\rec\\qvd\\ventas region\\m.qvd"


def test_resolver_odbc_es_none():
    assert resolver_lib("lib://Maestro/x", QRS) is None
    assert resolver_lib("lib://Otra/x", QRS) is None


def test_odbc_no_llega_a_conexiones():
    con, faltan = armar_conexiones("LOAD * FROM [lib://Maestro/t.qvd];", QRS)
    assert con[0]["ruta_real"] is None
    assert con[0]["tipo"] == "ODBC"
    assert "PWD" not in json.dumps(con) and "DSN" not in json.dumps(con)
    assert faltan == []


def test_conexiones_resueltas_y_faltantes():
    s = "FROM [lib://Datos QV/a.qvd];FROM [lib://Datos QV/b.qvd];FROM [lib://Nada/c.qvd];"
    con, faltan = armar_conexiones(s, QRS)
    assert [c["nombre"] for c in con] == ["Datos QV", "Nada"]
    assert con[0]["ruta_real"] == "\\\\srv\\rec"
    assert faltan == ["Nada"]


def test_clasificar():
    assert clasificar("\\\\srv\\a.qvd") == "qvd"
    assert clasificar("\\\\srv\\a.xlsx") == "excel"
    assert clasificar("\\\\srv\\a.csv") == "texto"
    assert clasificar("\\\\srv\\a.dat") == "archivo"
    assert clasificar(r"\\srv\c\carpeta\archivo") == "archivo"
    assert clasificar(r"e:\x\sinext") == "archivo"
    assert clasificar("https://h.com/a.xlsx") == "web"
    assert clasificar("CONNECT TO [x]") == "conexion"


def test_fuente_web_se_reduce():
    assert fuente_publicable("https://docs.google.com/spreadsheets/d/e/AAA/pub?output=xlsx") == (
        "https://docs.google.com/[REDACTADO]"
    )


def test_fuente_conexion_sin_sentencia():
    f = fuente_publicable("CONNECT TO [x];SELECT a FROM t WHERE c='1'")
    assert "SELECT" not in f and f == "[CONEXION]"


def test_store_dos_formas():
    s = (
        "STORE Ventas INTO [lib://Datos QV/qvd/v.qvd] (qvd);\n"
        "STORE a, b FROM Plan INTO [lib://Otra/p.qvd] (qvd);\n"
        "// STORE Z INTO [lib://Datos QV/z.qvd];"
    )
    assert escrituras(s, QRS) == [
        {"tabla": "Ventas", "destino": "\\\\srv\\rec\\qvd\\v.qvd"},
        {"tabla": "Plan", "destino": "lib://Otra/p.qvd"},
    ]


def test_internas_contadas():
    q = [
        {"qDiscriminator": "RESIDENT A;"},
        {"qDiscriminator": "RESIDENT B;"},
        {"qDiscriminator": "INLINE;"},
        {"qDiscriminator": "\\\\srv\\rec\\qvd\\a.qvd;", "qStatement": "SECRETO"},
        {"qDiscriminator": "\\\\srv\\rec\\qvd\\a.qvd;"},
        {"qDiscriminator": "https://h.com/p?k=1;"},
    ]
    l = armar_linaje(q, "", QRS)
    assert l["internas"] == {"resident": 2, "inline": 1}
    assert l["lee"] == [
        {"fuente": "\\\\srv\\rec\\qvd\\a.qvd", "tipo": "qvd"},
        {"fuente": "https://h.com/[REDACTADO]", "tipo": "web"},
    ]
    assert l["escribe"] == []
    assert l["origen"] == {"lee": "GetLineage", "escribe": "script"}
    assert "SECRETO" not in json.dumps(l)
    inv = nuevo_inventario("qlik-sense", "s", "a", "0.1")
    inv["linaje"] = l
    assert validar(inv) == []


def test_store_y_autogenerate_no_son_lecturas():
    q = [
        {"qDiscriminator": "{STORE - ..\\..\\d d\\x.qvd(qvd)};"},
        {"qDiscriminator": "AUTOGENERATE;"},
        {"qDiscriminator": "RESIDENT A;"},
        {"qDiscriminator": "\\\\srv\\rec\\qvd\\a.qvd;"},
    ]
    l = armar_linaje(q, "", QRS)
    assert l["lee"] == [{"fuente": "\\\\srv\\rec\\qvd\\a.qvd", "tipo": "qvd"}]
    assert l["internas"] == {"resident": 1, "inline": 0}
    # Rutas reales que empiezan con esas palabras siguen siendo lecturas.
    q = [{"qDiscriminator": d} for d in (
        "Store\\ventas.qvd;", "store.qvd;", "STORE.xlsx;", "Autogenerate\\x.qvd;")]
    assert len(armar_linaje(q, "", QRS)["lee"]) == 4
    assert armar_linaje([{"qDiscriminator": "AUTOGENERATE(5);"}], "", QRS)["lee"] == []


def test_odbc_no_llega_a_linaje():
    usuario = "XUser" + "Id is abc"
    clave = "XPass" + "word is def"
    q = [
        {"qDiscriminator": "ODBC CONNECT TO [Maestro] (" + usuario + ", " + clave + ");SQL SELECT a FROM t;"},
        {"qDiscriminator": "OLEDB CONNECT TO [Provider=SQLOLEDB.1;" + "User " + "ID=u;Pass" + "word=k];"},
    ]
    texto = json.dumps(armar_linaje(q, "", QRS))
    for prohibido in ("PW" + "D", "XPass" + "word", "Pass" + "word", "User " + "ID", "XUser", "SELECT"):
        assert prohibido not in texto
    assert "[CONEXION]" in texto


def test_conexion_solo_nombre_se_conserva():
    assert fuente_publicable("CONNECT TO [Maestro]") == "CONNECT TO [Maestro]"
    assert fuente_publicable("LIB CONNECT TO 'Maestro'") == "CONNECT TO [Maestro]"


def test_web_sin_userinfo_query_ni_fragmento():
    u = "https://usr:" + "k" + "@host.com/x?y=1#z"
    r = fuente_publicable(u)
    assert r == "https://host.com/[REDACTADO]"


def test_connect_con_barra_no_llega_a_linaje():
    q = [{"qDiscriminator": "ODBC CONNECT TO [Maestro] (" + "XUser" + "Id is a/b, XPass" + "word is c)"},
         {"qDiscriminator": "ODBC CONNECT32 TO [M] (" + "XPass" + "word is c/d);"}]
    texto = json.dumps(armar_linaje(q, "", QRS))
    for prohibido in ("XPass" + "word", "XUser" + "Id", "PW" + "D", "a/b"):
        assert prohibido not in texto
    assert {x["tipo"] for x in armar_linaje(q, "", QRS)["lee"]} == {"conexion"}


def test_ftp_con_userinfo_se_reduce():
    u = "ftp://usr:" + "k" + "@host.com/dir/x.csv"
    assert clasificar(u) == "texto"
    r = fuente_publicable(u)
    assert r == "ftp://host.com/[REDACTADO]"
    assert "usr" not in json.dumps(armar_linaje([{"qDiscriminator": u + ";"}], "", QRS))


def test_web_entre_corchetes_se_reduce():
    u = "[https://docs.google.com/spreadsheets/d/e/" + "AAA" + "/pub?output=csv]"
    assert clasificar(u) == "web"
    assert fuente_publicable(u) == "https://docs.google.com/[REDACTADO]"
    # Con el formato después del cierre, también.
    assert fuente_publicable(u + " (txt)") == "https://docs.google.com/[REDACTADO]"


def test_ftp_entre_comillas_con_userinfo_se_reduce():
    u = "'ftp://u:" + "k" + "@h/x'"
    r = fuente_publicable(u)
    assert r == "ftp://h/[REDACTADO]"
    texto = json.dumps(armar_linaje([{"qDiscriminator": u + ";"}], "", QRS))
    assert "u:" + "k" not in texto and "/x" not in texto


def test_userinfo_con_barra_no_publica_la_autoridad():
    u = "ftp://u:" + "k/w" + "@h/x"
    assert fuente_publicable(u) == "ftp://[REDACTADO]"


def test_store_a_url_se_reduce():
    clave = "to" + "ken=abc"
    s = ("STORE T INTO 'https://h.com/sub/x.qvd?" + clave + "' (qvd);\n"
         "STORE U INTO [lib://Datos QV/u.qvd] (qvd);")
    e = escrituras(s, QRS)
    assert e == [{"tabla": "T", "destino": "https://h.com/[REDACTADO]"},
                 {"tabla": "U", "destino": r"\\srv\rec\u.qvd"}]
    assert clave not in json.dumps(e)


def test_store_sin_corchetes_con_espacios():
    # Forma real medida el 23-11-2026 en una app de Sense: destino sin corchetes y con espacios.
    s = (
        "Store Pedidos into lib://Datos QV/Panel Ventas/Nivel 2/Carga Pedidos.qvd(qvd);\n"
        "STORE T into lib://Datos QV/a b.qvd (qvd);\n"
        "STORE U INTO lib://Datos QV/sin formato.qvd;\n"
        "STORE V INTO lib://Otra/x.qvd\n(qvd);"
    )
    assert escrituras(s, QRS) == [
        {"tabla": "Pedidos", "destino": r"\\srv\rec\Panel Ventas\Nivel 2\Carga Pedidos.qvd"},
        {"tabla": "T", "destino": r"\\srv\rec\a b.qvd"},
        {"tabla": "U", "destino": r"\\srv\rec\sin formato.qvd"},
        {"tabla": "V", "destino": "lib://Otra/x.qvd"},
    ]


def test_escribe_sale_de_getlineage():
    # GetLineage trae la sentencia STORE ejecutada; el script puede tenerla en otra forma.
    q = [
        {"qDiscriminator": "{STORE - Store Pedidos into lib://Datos QV/Panel Ventas/f.qvd(qvd)};"},
        {"qDiscriminator": "{STORE - Store Plan into lib://Datos QV/p.qvd(qvd)};"},
        {"qDiscriminator": "RESIDENT A;"},
    ]
    script = "LET r = 'lib://Datos QV/Panel Ventas';\nStore Pedidos into $(r)/f.qvd(qvd);\n// Store Plan into lib://Datos QV/p.qvd;"
    l = armar_linaje(q, script, QRS)
    assert l["escribe"] == [
        {"tabla": "Pedidos", "destino": r"\\srv\rec\Panel Ventas\f.qvd"},
        {"tabla": "Plan", "destino": r"\\srv\rec\p.qvd"},
    ]
    assert l["origen"] == {"lee": "GetLineage", "escribe": "GetLineage"}
    assert l["lee"] == []
    inv = nuevo_inventario("qlik-sense", "s", "a", "0.1")
    inv["linaje"] = l
    assert validar(inv) == []


def test_escribe_vuelve_al_script_si_getlineage_no_trae_sentencias():
    script = "STORE Ventas INTO [lib://Datos QV/v.qvd] (qvd);"
    esperado = [{"tabla": "Ventas", "destino": r"\\srv\rec\v.qvd"}]
    # Sin entradas STORE en el linaje.
    l = armar_linaje([{"qDiscriminator": "RESIDENT A;"}], script, QRS)
    assert l["escribe"] == esperado and l["origen"]["escribe"] == "script"
    # Con una entrada STORE que trae solo la ruta, sin la sentencia: no se sabe la tabla.
    l = armar_linaje([{"qDiscriminator": r"{STORE - ..\d d\x.qvd(qvd)};"}], script, QRS)
    assert l["escribe"] == esperado and l["origen"]["escribe"] == "script"
