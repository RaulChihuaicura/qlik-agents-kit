from herramientas.objetos import huerfanos, ids_ambiguos, objetos_por_hoja


def _ids(lista):
    return [o["id"] for o in lista]


def test_hijo_de_contenedor_aparece_en_su_hoja(app_minima):
    hojas = objetos_por_hoja(app_minima["objetos"])
    ids = _ids(hojas["hoja-1"])
    assert "obj-hijo-1" in ids and "obj-hijo-2" in ids
    # Orden de celda: el kpi (fila 0) antes que el contenedor (fila 1), y los hijos tras el contenedor.
    assert ids[:4] == ["obj-kpi", "obj-contenedor", "obj-hijo-1", "obj-hijo-2"]


def test_hijo_de_tabbed_aparece(app_minima):
    hojas = objetos_por_hoja(app_minima["objetos"])
    # obj-tabbed se alcanza por su qId (ref en por_id) y su hijo por childRefId.
    assert _ids(hojas["hoja-1"]) == ["obj-kpi", "obj-contenedor", "obj-hijo-1", "obj-hijo-2",
                                     "obj-tabbed", "obj-hijo-tab"]


def test_huerfano_detectado(app_minima):
    assert _ids(huerfanos(app_minima["objetos"])) == ["obj-huerfano"]


def test_tipos_no_visuales_no_son_huerfanos(app_minima):
    extra = [{"id": "mo-" + t, "tipo": t, "propiedades": {}} for t in
             ("masterobject", "story", "slide", "slideitem", "bookmark", "snapshot")]
    assert _ids(huerfanos(app_minima["objetos"] + extra)) == ["obj-huerfano"]


def test_embeddedsnapshot_no_es_huerfano():
    objetos = [{"id": "s", "tipo": "embeddedsnapshot", "propiedades": {}},
               {"id": "x", "tipo": "EmbeddedSnapshot", "propiedades": {}}]
    assert huerfanos(objetos) == []


def test_ids_ambiguos(app_minima):
    assert ids_ambiguos(app_minima["objetos"]) == ["obj-hijo-1", "obj-hijo-2"]


def test_ciclo_no_cuelga():
    objetos = [
        {"id": "hoja-x", "tipo": "sheet",
         "propiedades": {"cells": [{"name": "obj-ciclo", "row": 0, "col": 0}]}},
        {"id": "obj-ciclo", "tipo": "container",
         "propiedades": {"containerChildId": "ref-ciclo", "children": [{"refId": "ref-ciclo"}]}},
    ]
    assert _ids(objetos_por_hoja(objetos)["hoja-x"]) == ["obj-ciclo"]
    assert huerfanos(objetos) == []


def test_hojas_ordenadas_por_rank():
    objetos = [
        {"id": "hoja-a", "tipo": "sheet", "propiedades": {"rank": 2, "cells": []}},
        {"id": "hoja-b", "tipo": "sheet", "propiedades": {"rank": 1, "cells": []}},
        {"id": "hoja-c", "tipo": "sheet", "propiedades": {"cells": []}},
    ]
    assert list(objetos_por_hoja(objetos)) == ["hoja-c", "hoja-b", "hoja-a"]


def test_mismo_valor_en_ambas_claves_no_es_ambiguo():
    objetos = [
        {"id": "obj-c", "tipo": "container", "propiedades": {"children": [{"refId": "ref-x"}]}},
        {"id": "obj-h", "tipo": "table",
         "propiedades": {"containerChildId": "ref-x", "childRefId": "ref-x"}},
    ]
    assert ids_ambiguos(objetos) == []


def test_rank_no_numerico():
    objetos = [
        {"id": "hoja-a", "tipo": "sheet", "propiedades": {"rank": "x", "cells": []}},
        {"id": "hoja-b", "tipo": "sheet", "propiedades": {"rank": 1, "cells": []}},
    ]
    assert list(objetos_por_hoja(objetos)) == ["hoja-b", "hoja-a"]
