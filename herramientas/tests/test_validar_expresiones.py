import json

import pytest

from herramientas.validar_expresiones import main, revisar, revisar_extraccion, revisar_propuesta

CAMPOS = {"Ventas", "Pedido", "Año", "Region", "Nombre cliente", "%Llave", "vMeta"}


def reglas(texto, conocidos=None):
    return [h["regla"] for h in revisar(texto, conocidos)]


@pytest.mark.parametrize("texto", [
    "Sum(Count(Pedido))",
    "Sum(If(Count(Pedido) > 1, Ventas))",
    "Avg({<Año={2030}>} Sum(Ventas))",
    "$(=Sum(Max(Año)))",
])
def test_agregacion_anidada(texto):
    assert reglas(texto) == ["agregacion-anidada"]


@pytest.mark.parametrize("texto", [
    "Sum(Aggr(Count(DISTINCT Pedido), Region))",
    "Sum(Ventas) / Sum(TOTAL Ventas)",
    "Sum(If(Ventas > Avg(TOTAL Ventas), Ventas))",
    "RangeSum(Sum(Ventas), Count(Pedido))",
    "Rank(Count(Pedido))",
    "Sum({<Año={$(=Max(Año))}>} Ventas)",
    "Sum({<Region={\"=Sum(Ventas)>0\"}>} Ventas)",
    "'Sum(Count(x))' // Sum(Count(Pedido))",
])
def test_no_es_agregacion_anidada(texto):
    assert reglas(texto) == []


def test_dimension_de_aggr_tiene_que_ser_un_campo():
    assert reglas("Sum(Aggr(Sum(Ventas), Year(Fecha)))") == ["aggr-dimension"]
    assert reglas("Sum(Aggr(Sum(Ventas), Region & Año))") == ["aggr-dimension"]
    assert reglas("Sum(Aggr(NODISTINCT Sum(Ventas), [Nombre cliente], Año))") == []
    assert reglas("Sum(Aggr({<Año={1}, Region=>} Sum(Ventas), Region))") == []
    assert reglas("Sum(Aggr(Sum(Ventas), (Año, (NUMERIC, ASCENDING))))") == []
    assert reglas("Sum(Aggr(Sum(Ventas), $(vDims)))") == []


def test_total_fuera_de_una_agregacion():
    assert reglas("TOTAL Sum(Ventas)") == ["total-fuera"]
    assert reglas("Sum(Ventas) / (TOTAL Ventas)") == ["total-fuera"]
    assert reglas("Count({<Region=>} DISTINCT TOTAL <Region, Año> Pedido)") == []
    assert reglas("Rank(TOTAL Sum(Ventas))") == []


def test_parentesis_y_llaves():
    assert reglas("Sum(Ventas") == ["parentesis"]
    assert reglas("Sum(Ventas))") == ["parentesis"]
    assert reglas("Sum({<Año={2030}> Ventas)") == ["parentesis"]
    assert reglas("If(Ventas > 0 and Ventas < 9, ')')") == []


def test_comilla_sin_cerrar_es_un_solo_hallazgo():
    assert reglas("='Bias menor a 5 %", CAMPOS) == ["comillas"]
    assert reglas("Sum([Ventas) + 1", CAMPOS) == ["comillas"]
    assert reglas("='Es ' & 'O''Higgins'", CAMPOS) == []


def test_coma_del_parametro_de_una_variable():
    assert reglas("$(vRatio(Sum({<Año={1}, Region={2}>} Ventas), 3))") == ["coma-en-parametro"]
    assert reglas("$(vRatio(Año, Region))") == []
    assert reglas("$(=If(Max(Año) > 1, 2, 3))") == []


def test_funcion_y_sql_que_no_existen():
    assert reglas("RoundUp(Sum(Ventas))") == ["funcion-inexistente"]
    assert reglas("Sum(If(Ventas IS NULL, 0, Ventas))") == ["sql"]
    assert reglas("If(Año BETWEEN 1 AND 2, 1)") == ["sql"]
    assert reglas("CASE WHEN Año = 1 THEN 2 END") == ["sql"]
    assert reglas("Sum([RoundUp (x)])") == []


def test_campo_inexistente_con_y_sin_corchetes():
    assert reglas("Sum(Venta)", CAMPOS) == ["campo-inexistente"]
    assert reglas("Sum(ventas)", CAMPOS) == ["campo-inexistente"]
    assert reglas("Sum([Venta])", CAMPOS) == ["campo-inexistente"]
    assert reglas("Sum({<Regon={1}>} Ventas)", CAMPOS) == ["campo-inexistente"]
    assert reglas("Sum({<Regon>} Ventas)", CAMPOS) == ["campo-inexistente"]
    assert reglas("Sum(TOTAL <Regon> Ventas)", CAMPOS) == ["campo-inexistente"]
    assert "Venta" in revisar("Sum(Venta)", CAMPOS)[0]["mensaje"]


@pytest.mark.parametrize("texto", [
    "Count({<Año={2030}, Region-={Norte, Sur}, %Llave=>} DISTINCT TOTAL <Año> Pedido)",
    "Sum({Grupo1<Region=P({1<Año={1}>} Region)>} Ventas) * 1e6 + 1.5",
    "Sum({$<Region={'Norte'}>+1<Año={1}>} \"Nombre cliente\")",
    "If(Not IsNull(Año) and Ventas >= vMeta or Region like 'N*', Null(), RGB(1,2,3))",
    "Sum(Ventas$(vSufijo)) + $(vOtra) + [$(vCampo)]",
    "=Aggr(Sum(Ventas), (Año, (NUMERIC, DESCENDING)))",
])
def test_no_inventa_campos_inexistentes(texto):
    assert reglas(texto, CAMPOS | {"vSufijo", "vOtra", "vCampo"}) == []


def test_variable_inexistente_en_una_expansion():
    assert reglas("Sum({<Año={$(vAnio)}>} Ventas)", CAMPOS) == ["variable-inexistente"]
    assert reglas("$(vRatio(Año, 2))", CAMPOS) == ["variable-inexistente"]
    assert reglas("Sum({<Año={$(vMeta)}>} Ventas) + $(=Max(Año)) + $($(vMeta))", CAMPOS) == []
    assert reglas("$(vAnio)") == []


def test_sin_modelo_no_mira_campos():
    assert reglas("Sum(Cualquiera)") == []


def test_linea_dentro_de_la_expresion():
    assert revisar("/* a\nb */\nSum(\n  Count(Pedido))")[0]["linea"] == 4


def _inv(medida, campos=("Ventas", "Pedido"), titulo="='T'"):
    return {"plataforma": "qlik-sense", "variables": [],
            "modelo_datos": {"tablas": [{"nombre": "T", "campos": list(campos)}], "llaves": []},
            "objetos": [{"id": "abc", "tipo": "table", "propiedades": {"qHyperCubeDef": {
                "qMeasures": [{"qDef": {"qDef": medida, "qLabel": "Retroactivos (> 0)",
                                        "qLabelExpression": titulo,
                                        "qNumFormat": {"qFmt": "#.##0"}, "cId": "xYz"}}],
                "qDimensions": [{"qDef": {"qFieldDefs": ["Campo suelto"]}}]}}}]}


def test_extraccion_dice_el_objeto_y_salta_lo_que_ya_estaba():
    mala = _inv("Sum(Count(Pedido))")
    r = revisar_extraccion(mala)
    assert [(h["donde"], h["regla"]) for h in r["hallazgos"]] == [("objeto abc", "agregacion-anidada")]
    assert r["revisadas"] == 2
    igual = revisar_extraccion(mala, base=_inv("Sum(Count(Pedido))"))
    assert igual["hallazgos"] == [] and igual["revisadas"] == 0 and igual["ya_estaban"] == 2
    nueva = revisar_extraccion(mala, base=_inv("Sum(Ventas)"))
    assert len(nueva["hallazgos"]) == 1 and nueva["ya_estaban"] == 1


def test_etiqueta_de_una_medida_del_mismo_objeto_no_es_campo_inexistente():
    inv = _inv("Sum(Ventas)")
    medidas = inv["objetos"][0]["propiedades"]["qHyperCubeDef"]["qMeasures"]
    medidas[0]["qDef"]["qLabel"] = "m_ventas"
    medidas[0]["qAttributeExpressions"] = [{"qExpression": "If(m_ventas > 1, 2)"}]
    assert revisar_extraccion(inv)["hallazgos"] == []
    otro = _inv("Sum(m_ventas)")["objetos"][0]
    inv["objetos"].append({**otro, "id": "otro"})
    assert [h["donde"] for h in revisar_extraccion(inv)["hallazgos"]] == ["objeto otro"]


def test_nombre_con_corchetes_entre_comillas_dobles():
    assert reglas('="[Nombre cliente]"', CAMPOS) == []


def test_extraccion_sin_campos_lo_dice():
    inv = _inv("Sum(Fantasma)")
    inv["modelo_datos"] = None
    r = revisar_extraccion(inv)
    assert r["hallazgos"] == [] and r["mira_campos"] is False
    assert revisar_extraccion(_inv("Sum(Fantasma)"))["mira_campos"] is True


PROPUESTA = """# Cambio
## Qué
```qlik
Sum(Count(FueraDeSeccion))
```
## Cambios de front
Variable nueva: `vNueva`

```qlik
{exp}
```
## Limitaciones conocidas
"""


def _prop(exp, **kw):
    return revisar_propuesta(PROPUESTA.replace("{exp}", exp), **kw)


def test_propuesta_revisa_solo_cambios_de_front_con_su_linea():
    r = _prop("Sum(\nCount(Pedido))")
    assert r["revisadas"] == 1
    assert [(h["donde"], h["linea"]) for h in r["hallazgos"]] == [("propuesta", 11)]


def test_propuesta_acepta_campos_del_bloque_y_variables_nuevas():
    base = _inv("Sum(Ventas)")
    assert _prop("Sum(Nuevo) * vNueva", base=base, bloque="T:\nLOAD a as Nuevo\nResident V;")["hallazgos"] == []
    malo = _prop("Sum(Nuebo)", base=base, bloque="LOAD a as Nuevo Resident V; // Nuebo")
    assert [h["regla"] for h in malo["hallazgos"]] == ["campo-inexistente"]


def test_propuesta_salta_el_texto_de_antes():
    r = _prop("Sum( Count(Pedido) )", base=_inv("1 + Sum(\r\n Count(Pedido) ) + 2"))
    assert r["hallazgos"] == [] and r["ya_estaban"] == 1


def test_propuesta_fragmento_es_aviso_y_no_hallazgo():
    r = _prop("'Rama nueva',\nSum(Ventas)\n)")
    assert r["hallazgos"] == [] and r["fragmentos"] == [10]
    assert [h["regla"] for h in _prop("Sum(Count(Pedido)),\n)")["hallazgos"]] == ["agregacion-anidada"]


def _modelo(tmp_path, inv):
    carpeta = tmp_path / "modelos" / "ventas"
    carpeta.mkdir(parents=True)
    (carpeta / "extraccion.json").write_text(json.dumps(inv), encoding="utf-8")
    return carpeta


def test_main_propuesta_lee_el_bloque_vecino(tmp_path, capsys):
    modelo = _modelo(tmp_path, _inv("Sum(Ventas)"))
    p = tmp_path / "propuesta.md"
    p.write_text(PROPUESTA.replace("{exp}", "Sum(Nuevo)"), encoding="utf-8")
    assert main([str(p), "--modelo", str(modelo)]) == 1
    assert f"{p}:10 campo-inexistente" in capsys.readouterr().out
    (tmp_path / "bloque.qvs").write_text("LOAD a as Nuevo Resident V;", encoding="utf-8")
    assert main([str(p), "--modelo", str(modelo)]) == 0
    assert "1 expresión(es) revisada(s), 0 hallazgo(s)" in capsys.readouterr().out


def test_main_extraccion_no_imprime_la_expresion(tmp_path, capsys):
    modelo = _modelo(tmp_path, _inv("Sum(Count(Pedido)) + 987654"))
    assert main([str(modelo / "extraccion.json")]) == 1
    salida = capsys.readouterr().out
    assert "objeto abc" in salida and "987654" not in salida


def test_main_sale_con_2_si_no_puede_leer(tmp_path):
    assert main([str(tmp_path / "no.json")]) == 2
    malo = tmp_path / "extraccion.json"
    malo.write_text("{", encoding="utf-8")
    assert main([str(malo)]) == 2
