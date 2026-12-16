from herramientas.sintaxis import quitar_comentarios


def test_comentario_no_come_lib():
    r = quitar_comentarios("LOAD * FROM [lib://Datos/a.qvd] (qvd); // fin")
    assert "lib://Datos/a.qvd" in r
    assert "fin" not in r


def test_comentario_no_come_url_entre_comillas():
    r = quitar_comentarios("FROM 'https://x/y' (ooxml); // nota")
    assert "https://x/y" in r
    assert "nota" not in r


def test_url_sin_comillas_precedida_de_dos_puntos():
    assert "https://x/y" in quitar_comentarios("FROM https://x/y (ooxml);")


def test_corchete_con_doble_barra():
    assert "[a//b]" in quitar_comentarios("LOAD [a//b] FROM t; // x")


def test_comentario_de_linea_y_bloque_conservan_saltos():
    r = quitar_comentarios("// uno\nA;\n/* dos\ntres */\nB; REM cuatro;\nC;")
    assert r.count("\n") == 5
    for fuera in ("uno", "dos", "tres", "cuatro"):
        assert fuera not in r
    assert "A;" in r and "B;" in r and "C;" in r


def test_rem_no_come_identificadores():
    assert "REMANENTE" in quitar_comentarios("LOAD REMANENTE FROM t;")


def test_rem_como_campo_en_load_multilinea():
    s = "LOAD\n    Rem as X,\n    B\nFROM [lib://A/a.qvd] (qvd);"
    r = quitar_comentarios(s)
    assert "FROM [lib://A/a.qvd]" in r and "Rem as X" in r


def test_rem_tras_palabra_de_control_en_otra_linea():
    r = quitar_comentarios("IF a THEN\n  REM nota;\nEND IF\nLOAD 1;")
    assert "nota" not in r and "LOAD 1;" in r


def test_rem_tras_for_each_no_deja_escritura_fantasma():
    from herramientas.linaje import escrituras

    s = "FOR EACH f in 'a'\nREM STORE Z INTO [lib://Datos/z.qvd];\nNEXT f"
    assert escrituras(s) == []


def test_rem_tras_encabezados_de_control_y_etiqueta():
    for cabecera in ("DO WHILE x<3", "SUB Carga", "FOR i=1 TO 3", "CASE 1", "Ventas:",
                     "LOOP UNTIL x", "NEXT i"):
        r = quitar_comentarios(cabecera + "\nREM oculto;\nLOAD 1;")
        assert "oculto" not in r, cabecera
        assert "LOAD 1;" in r


def test_rem_no_cuenta_tras_campo_then_o_precio_do():
    for campo in ("Then,", "Precio_DO,", "Then"):
        r = quitar_comentarios("LOAD\n " + campo + "\n Rem as X\nFROM [lib://A/a.qvd];")
        assert "FROM [lib://A/a.qvd]" in r, campo
