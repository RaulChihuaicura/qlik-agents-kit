import pytest

from herramientas.validar_script import main, validar


def _reglas(texto):
    return [(h["linea"], h["regla"]) for h in validar(texto)["hallazgos"]]


@pytest.mark.parametrize("clausula, regla", [
    ("Resident V Group By Cliente HAVING Sum(Monto) > 1", "having"),
    ("Resident V Where Monto IS NULL", "is-null"),
    ("Resident V Where Monto is not null", "is-null"),
    ("Resident V Where Monto BETWEEN 1 AND 5", "between"),
    ("Resident V Where Region IN ('Norte', 'Sur')", "in-lista"),
    ("Resident V LIMIT 10", "limit"),
])
def test_sql_en_un_load(clausula, regla):
    assert _reglas(f"T:\nLOAD Cliente\n{clausula};") == [(3, regla)]


@pytest.mark.parametrize("expresion, regla", [
    ("Count(*) as N", "count-asterisco"),
    ("count( * ) as N", "count-asterisco"),
    ("CASE WHEN a = 1 THEN 2 END as N", "case-when"),
    ("CASE a WHEN 1 THEN 2 END as N", "case-when"),
])
def test_expresion_sql_en_un_load(expresion, regla):
    assert _reglas(f"LOAD\n  {expresion}\nResident V;") == [(2, regla)]


@pytest.mark.parametrize("sql", [
    "SQL SELECT Count(*) FROM v WHERE a IS NULL AND b BETWEEN 1 AND 2 HAVING c IN (1);",
    "SELECT Count(*)\nFROM v\nWHERE a IN (1, 2);",
    "T:\nLOAD *;\nSQL SELECT * FROM v WHERE a IS NOT NULL;",
    "Concatenate (T) SQL SELECT load FROM v WHERE a IN (1);",
])
def test_el_sql_que_va_a_la_base_no_se_marca(sql):
    assert _reglas(sql) == []


@pytest.mark.parametrize("texto", [
    "// CASE WHEN y BETWEEN\nLOAD a Resident V;",
    "/* HAVING\nLIMIT 5 */ LOAD a Resident V;",
    "LOAD 'x IS NULL' as a, [Limit 5], \"Count(*)\" Resident V;",
    "T:\nLOAD * Inline [\nTexto\nentre; IN (1)\nBETWEEN\nO'Higgins IS NULL\n];",
    "TRACE Carga between fechas;\nLOAD a Resident V;",
    "SET vConteo = Count(*);",
    "LOAD Match(a, 1, 2) as b Resident V Where IsNull(a) and Exists(k);",
])
def test_texto_que_no_es_codigo_o_es_qlik_valido(texto):
    assert _reglas(texto) == []


@pytest.mark.parametrize("texto", [
    "IF 1 = 1 THEN\nTRACE a;\nELSEIF 2 = 2 THEN\nTRACE c;\nELSE\nTRACE b;\nEND IF",
    "IF(1 = 1) THEN\nTRACE a;\nENDIF;",
    "FOR EACH v IN 'a', 'b'\nTRACE $(v);\nNEXT v",
    "FOR i = 1 TO 3\nEXIT FOR WHEN i = 2;\nNEXT",
    "SUB Carga(x)\nEXIT SUB\nEND SUB\nCALL Carga(1);",
    "DO WHILE x < 3\nLET x = x + 1;\nLOOP",
    "SWITCH x\nCASE 1\nTRACE a;\nDEFAULT\nTRACE b;\nEND SWITCH",
])
def test_bloques_de_control_cerrados(texto):
    assert _reglas(texto) == []


@pytest.mark.parametrize("texto, esperado", [
    ("TRACE a;\nIF 1 = 1 THEN\nTRACE b;", [(2, "bloque-sin-cerrar")]),
    ("FOR i = 1 TO 3\nTRACE a;", [(1, "bloque-sin-cerrar")]),
    ("SUB Carga\nTRACE a;", [(1, "bloque-sin-cerrar")]),
    ("DO WHILE x < 3\nTRACE a;", [(1, "bloque-sin-cerrar")]),
    ("SWITCH x\nCASE 1\nTRACE a;", [(1, "bloque-sin-cerrar")]),
    ("TRACE a;\nEND IF", [(2, "cierre-sin-abrir")]),
    ("FOR i = 1 TO 3\nIF i = 1 THEN\nTRACE a;\nNEXT", [(2, "bloque-sin-cerrar")]),
])
def test_bloques_de_control_desbalanceados(texto, esperado):
    assert _reglas(texto) == esperado


def test_un_campo_llamado_como_una_palabra_de_control_no_abre_bloque():
    assert _reglas("LOAD\n  Next,\n  Do,\n  For as x,\n  If(a = 1, 'THEN') as b\nResident V;") == []


def test_un_load_dentro_de_un_bloque_se_revisa():
    assert _reglas("IF 1 = 1 THEN\nLOAD Count(*) as n Resident V;\nEND IF") == [(2, "count-asterisco")]


def test_errormode_0_sin_restaurar():
    assert _reglas("SET ErrorMode = 0;\nLOAD a Resident V;") == [(1, "errormode-abierto")]
    assert _reglas("SET ErrorMode=0;\nSET ErrorMode=1;\nlet errormode = 0;") == [(3, "errormode-abierto")]
    assert _reglas("SET ErrorMode=0;\nIF 1 = 1 THEN\nSET ErrorMode='0';\nEND IF") == [(3, "errormode-abierto")]


def test_errormode_restaurado_o_sin_tocar():
    assert _reglas("SET ErrorMode = 0;\nLOAD a Resident V;\nSET ErrorMode = 1;") == []
    assert _reglas("SET ErrorMode = 2;") == []
    assert _reglas("SET ErrorMode=0; LOAD a Resident V; SET ErrorMode=1;") == []
    assert _reglas("SET ErrorMode=1; /* x */ SET ErrorMode=0; // SET ErrorMode=1;") == [(1, "errormode-abierto")]
    assert _reglas("// SET ErrorMode = 0;\nTRACE SET ErrorMode = 0;") == []


def test_cuenta_los_load_revisados():
    r = validar("LOAD a Resident V;\nSQL SELECT 1;\nT: LOAD b;\nLOAD c Resident V;")
    assert r["loads"] == 3


def _archivo(tmp_path, texto, codificacion="utf-8"):
    ruta = tmp_path / "bloque.qvs"
    ruta.write_bytes(texto.encode(codificacion))
    return str(ruta)


def test_cli_limpio_sale_con_0_y_dice_cuanto_reviso(tmp_path, capsys):
    assert main([_archivo(tmp_path, "LOAD Año Resident V;", "utf-8-sig")]) == 0
    assert "1 LOAD revisado(s), 0 hallazgo(s)" in capsys.readouterr().out


def test_cli_con_hallazgo_sale_con_1_y_ubica_la_linea(tmp_path, capsys):
    ruta = _archivo(tmp_path, "LOAD a\r\nResident V\r\nLIMIT 3;")
    assert main([ruta]) == 1
    assert f"{ruta}:3 limit" in capsys.readouterr().out


def test_cli_archivo_ilegible_sale_con_2(tmp_path, capsys):
    assert main([str(tmp_path / "no.qvs")]) == 2
    assert main([_archivo(tmp_path, "LOAD Año Resident V;", "latin-1")]) == 2
    assert "no.qvs" in capsys.readouterr().err
