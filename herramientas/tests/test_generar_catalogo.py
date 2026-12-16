import json

import pytest

from herramientas.esquema import EsquemaDesconocido
from herramientas.extraer_sense import armar_inventario
from herramientas.generar_catalogo import generar, main


def _inv(app, errores=None):
    return armar_inventario("g", {}, app["script"], app["variables"], app["objetos"], errores or [])


def test_conteos(app_minima, tmp_path):
    r = generar(_inv(app_minima), tmp_path)
    assert r["medidas"] == 2 and r["dimensiones"] == 1 and r["variables"] == 2
    assert r["hojas"] == 1 and r["huerfanos"] == 1 and r["ambiguos"] == 2
    assert r["objetos"] == 6 and r["con_error"] == 0
    for nombre in ("script.qvs", "catalogo-medidas.md", "catalogo-por-hoja.md"):
        assert (tmp_path / nombre).exists()


def test_script_con_lf(app_minima, tmp_path):
    generar(_inv(app_minima), tmp_path)
    crudo = (tmp_path / "script.qvs").read_bytes()
    assert b"\r" not in crudo and b"LET vUno = 1;" in crudo


def test_medidas_en_orden_alfabetico(app_minima, tmp_path):
    app_minima["objetos"].append({"id": "med-0", "tipo": "measure",
                                  "propiedades": {"qMeasure": {"qDef": "Max(X)"},
                                                  "qMetaDef": {"title": "ancla"}}})
    generar(_inv(app_minima), tmp_path)
    texto = (tmp_path / "catalogo-medidas.md").read_text(encoding="utf-8")
    assert texto.index("#### ancla") < texto.index("#### Medida dos") < texto.index("#### Medida uno")


def test_medida_de_objeto_igual_a_maestra_se_marca(app_minima, tmp_path):
    generar(_inv(app_minima), tmp_path)
    texto = (tmp_path / "catalogo-por-hoja.md").read_text(encoding="utf-8")
    assert "= medida maestra Medida uno" in texto


def test_seccion_huerfanos_y_errores(app_minima, tmp_path):
    inv = _inv(app_minima, [{"tipo": "kpi", "id": "obj-roto", "error": "motor dijo no"}])
    r = generar(inv, tmp_path)
    texto = (tmp_path / "catalogo-por-hoja.md").read_text(encoding="utf-8")
    assert "## Objetos que no se ven desde ninguna hoja" in texto
    assert "## Objetos que no se pudieron leer" in texto
    assert "`obj-roto`" in texto and "kpi" in texto and r["con_error"] == 1
    assert "motor dijo no" not in texto


def test_encabezado_lleva_cobertura(app_minima, tmp_path):
    inv = _inv(app_minima)
    generar(inv, tmp_path)
    for nombre in ("catalogo-medidas.md", "catalogo-por-hoja.md"):
        texto = (tmp_path / nombre).read_text(encoding="utf-8")
        assert "- Origen: `g` (qlik-sense)" in texto
        assert inv["extraido"][:10] in texto
        assert "Objetos huérfanos" in texto and "Redacciones" in texto


def test_sin_emdash(app_minima, tmp_path):
    generar(_inv(app_minima, [{"tipo": "kpi", "id": "x", "error": "e"}]), tmp_path)
    for nombre in ("catalogo-medidas.md", "catalogo-por-hoja.md"):
        assert "—" not in (tmp_path / nombre).read_text(encoding="utf-8")


def test_qlikview_sin_maestras(app_minima, tmp_path):
    inv = _inv(app_minima)
    inv["plataforma"] = "qlikview"
    inv["medidas_maestras_aplica"] = False
    generar(inv, tmp_path)
    texto = (tmp_path / "catalogo-medidas.md").read_text(encoding="utf-8")
    assert "No aplica en QlikView" in texto
    assert "####" not in texto
    por_hoja = (tmp_path / "catalogo-por-hoja.md").read_text(encoding="utf-8")
    assert "= medida maestra" not in por_hoja


def test_nombre_de_hoja_en_una_linea(app_minima, tmp_path):
    app_minima["objetos"][0]["propiedades"]["qMetaDef"] = {"title": "Ventas\n# Foo|x"}
    generar(_inv(app_minima), tmp_path)
    texto = (tmp_path / "catalogo-por-hoja.md").read_text(encoding="utf-8")
    assert "## Ventas\n" in texto and "\n# Foo" not in texto
    fila = [l for l in texto.splitlines() if l.startswith("| Ventas")]
    assert fila == ["| Ventas | 2 | 6 |"]


def test_expresion_con_triple_acento_queda_en_su_bloque(app_minima, tmp_path):
    expr = "Sum(Valor) // ```raro```"
    app_minima["objetos"][1]["propiedades"]["qHyperCubeDef"]["qMeasures"][0]["qDef"]["qDef"] = expr
    generar(_inv(app_minima), tmp_path)
    texto = (tmp_path / "catalogo-por-hoja.md").read_text(encoding="utf-8")
    assert "````qlik\n" + expr + "\n````" in texto


def test_cli_con_json_danado(tmp_path, capsys):
    (tmp_path / "extraccion.json").write_text("{no es json", encoding="utf-8")
    assert main([str(tmp_path)]) == 1
    assert "dañado" in capsys.readouterr().err


def test_version_desconocida_no_genera(app_minima, tmp_path):
    inv = _inv(app_minima)
    inv["version_esquema"] = 99
    with pytest.raises(EsquemaDesconocido):
        generar(inv, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_cli_lee_extraccion(app_minima, tmp_path, capsys):
    (tmp_path / "extraccion.json").write_text(json.dumps(_inv(app_minima)), encoding="utf-8")
    assert main([str(tmp_path)]) == 0
    assert (tmp_path / "catalogo-medidas.md").exists()


# --- modelo de datos, linaje y QlikView (tarea 10) -------------------------------------

RED = "\\\\srv"
LOG_QVW = (b"20260101T080000.123-0300 0012 STORE Ventas INTO [lib://datos/ventas.qvd] (qvd);\r\n")


def _inv_modelo(app):
    inv = _inv(app)
    inv["modelo_datos"] = {
        "tablas": [{"nombre": "Ventas", "campos": ["Mes", "Monto", "IdCli", "Huerfano"],
                    "n_filas": 120, "sintetica": False},
                   {"nombre": "Clientes", "campos": ["IdCli", "Nombre"], "n_filas": 7, "sintetica": True}],
        "llaves": [{"campos": ["IdCli"], "tablas": ["Ventas", "Clientes"]}],
        "origen": "motor", "tipo_inferido": "estrella"}
    inv["sin_dato"].pop("modelo_datos", None)
    return inv


def test_modelo_datos_md_tabla_y_tipo(app_minima, tmp_path):
    inv = _inv_modelo(app_minima)
    inv["variables"].append({"qName": "vX", "qDefinition": "Sum([Campo Fantasma])"})
    r = generar(inv, tmp_path)
    texto = (tmp_path / "modelo-datos.md").read_text(encoding="utf-8")
    assert texto.startswith("# ") and "- Origen: `g` (qlik-sense)" in texto
    assert ("Tipo inferido: estrella. Lo confirma una persona en la ficha "
            "(tipo_modelo_confirmado_por).") in texto
    assert "| `Ventas` | 120 | 4 | no |" in texto
    assert "| `Clientes` | 7 | 2 | sí |" in texto
    assert "## Campos sin uso en el front" in texto and "`Huerfano`" in texto
    assert "## Expresiones que nombran campos inexistentes" in texto
    assert "`Campo Fantasma`" in texto and "variable vX" in texto
    assert "`IdCli`" in texto   # la llave
    assert r["tablas"] == 2 and r["campos"] == 6 and r["llaves"] == 1
    assert r["campos_sin_uso"] >= 1 and r["referencias_inexistentes"] == 1


def test_modelo_sin_dato_dice_razon(app_minima, tmp_path):
    inv = _inv(app_minima)
    inv["sin_dato"]["modelo_datos"] = "sin sesión con datos"
    r = generar(inv, tmp_path)
    texto = (tmp_path / "modelo-datos.md").read_text(encoding="utf-8")
    assert "Sin dato: sin sesión con datos" in texto
    assert "Sin dato: El inventario no trae modelo de datos." in texto
    assert texto.count("Sin dato:") == 3
    assert r["tablas"] is None and r["campos"] is None and r["llaves"] is None
    assert r["campos_sin_uso"] is None and r["referencias_inexistentes"] is None


def test_linaje_md_secciones(app_minima, tmp_path):
    inv = _inv(app_minima)
    inv["linaje"] = {
        "lee": [{"fuente": RED + "\\a\\ventas.qvd", "tipo": "qvd"},
                {"fuente": RED + "\\a\\b.qvd", "tipo": "qvd"},
                {"fuente": "https://docs.google.com/[REDACTADO]", "tipo": "web"}],
        "escribe": [{"tabla": "Ventas", "destino": RED + "\\a\\sal|ida.qvd"}],
        "internas": {"resident": 11, "inline": 1},
        "origen": {"lee": "GetLineage", "escribe": "script"}}
    inv["conexiones"] = [{"nombre": "datos", "tipo": "folder", "ruta_real": RED + "\\a"}]
    r = generar(inv, tmp_path)
    texto = (tmp_path / "linaje.md").read_text(encoding="utf-8")
    for seccion in ("## Lee", "## Escribe", "## Conexiones en uso"):
        assert seccion in texto
    assert texto.index("### qvd") < texto.index("### web")
    assert "`" + RED + "\\a\\ventas.qvd`" in texto
    assert "sal\\|ida.qvd" in texto
    assert "| `datos` | folder | `" + RED + "\\a` |" in texto
    assert "11" in texto and "RESIDENT" in texto and "INLINE" in texto
    assert r["fuentes"] == 3 and r["destinos"] == 1


def test_linaje_sin_dato(app_minima, tmp_path):
    inv = _inv(app_minima)
    inv["sin_dato"]["linaje"] = "no extraído"
    r = generar(inv, tmp_path)
    texto = (tmp_path / "linaje.md").read_text(encoding="utf-8")
    assert "Sin dato: no extraído" in texto
    assert r["fuentes"] is None and r["destinos"] is None


def test_qlikview_por_hoja(qvw_sintetico, tmp_path):
    from herramientas.extraer_qlikview import armar_inventario as armar_qv
    inv = armar_qv(r"E:\Carga.qvw", qvw_sintetico, LOG_QVW, {})
    r = generar(inv, tmp_path)
    texto = (tmp_path / "catalogo-por-hoja.md").read_text(encoding="utf-8")
    assert "## Resumen" in texto and "## Detalle" in texto
    assert "Ventas <mes>" in texto
    assert "Sum(Monto)" in texto and "Monto" in texto
    assert "```qlik\nSum(Monto)\n```" in texto
    assert "TableBox" in texto
    assert r["hojas"] == 2 and r["objetos"] == 2 and r["huerfanos"] == 0
    modelo = (tmp_path / "modelo-datos.md").read_text(encoding="utf-8")
    assert "`Ventas`" in modelo and "sin dato" in modelo
    assert "Sin dato: Las tablas no traen sus campos" in modelo
    assert r["tablas"] == 1 and r["campos"] is None and r["campos_sin_uso"] is None
    assert r["fuentes"] == 1 and r["destinos"] == 1
    linaje = (tmp_path / "linaje.md").read_text(encoding="utf-8")
    assert "Sin dato: no aplica en QlikView" in linaje


def test_qlikview_list_box_muestra_campo(qvw_sintetico, tmp_path):
    from herramientas.extraer_qlikview import armar_inventario as armar_qv
    inv = armar_qv(r"E:\Carga.qvw", qvw_sintetico, None, {})
    inv["objetos"].append({"tipo": "List Box", "id": "LB01", "propiedades": {
        "titulo": "Mes", "campo": "Mes", "texto": "", "expresiones": []}})
    grafico = next(o for o in inv["objetos"] if o["id"] == "CH01")
    grafico["propiedades"]["expresiones"][0]["definicion"] = "Sum(```x) | y\nz"
    sheet = next(o for o in inv["objetos"] if o["tipo"] == "sheet")
    sheet["propiedades"]["hijos"].append("LB01")
    r = generar(inv, tmp_path)
    texto = (tmp_path / "catalogo-por-hoja.md").read_text(encoding="utf-8")
    assert "- Campo: `Mes`" in texto
    assert "````qlik\nSum(```x) | y\nz\n````" in texto
    assert r["objetos"] == 3


def test_conteos_nuevos(app_minima, tmp_path):
    r = generar(_inv(app_minima), tmp_path)
    for clave in ("tablas", "campos", "llaves", "fuentes", "destinos",
                  "campos_sin_uso", "referencias_inexistentes"):
        assert clave in r
    for nombre in ("modelo-datos.md", "linaje.md"):
        assert (tmp_path / nombre).exists()
        assert "—" not in (tmp_path / nombre).read_text(encoding="utf-8")


def test_catalogo_columna_origen(tmp_path):
    variables = [{"qName": "vHoy", "qDefinition": "45981", "qIsScriptCreated": True},
                 {"qName": "vColor", "qDefinition": "RGB(1,2,3)"},
                 {"qName": "vSuelta", "qDefinition": "4321", "qIsScriptCreated": True}]
    script = "LET vHoy = Today();\nLET vHoy = Today() - 1;\n"
    generar(armar_inventario("g", {}, script, variables, [], []), tmp_path)
    texto = (tmp_path / "catalogo-medidas.md").read_text(encoding="utf-8")
    assert "| Variable | Origen | Definición | Descripción |" in texto
    filas = {l.split("|")[1].strip(): l for l in texto.splitlines() if l.startswith("| `v")}
    assert "script-let (última de 2 asignaciones)" in filas["`vHoy`"]
    assert "`Today() - 1`" in filas["`vHoy`"]
    assert "| interfaz |" in filas["`vColor`"]
    assert "sin dato: asignada fuera del texto del script" in filas["`vSuelta`"]
    assert "45981" not in texto and "4321" not in texto
