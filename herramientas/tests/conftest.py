"""Fixtures compartidas. Los datos son inventados: ids genéricos y expresiones sin campos reales."""
import pytest


def _obj(oid, tipo, **props):
    return {"id": oid, "tipo": tipo, "propiedades": props}


@pytest.fixture
def app_minima():
    """App mínima con una hoja, contenedores nativo y tabbed, un huérfano y maestros."""
    objetos = [
        _obj("hoja-1", "sheet", rank=0, cells=[
            {"name": "obj-contenedor", "row": 1, "col": 0},
            {"name": "obj-kpi", "row": 0, "col": 0},
        ]),
        _obj("obj-kpi", "kpi", qHyperCubeDef={"qMeasures": [{"qDef": {"qDef": "Sum(Valor)"}}]}),
        _obj("obj-contenedor", "container", children=[{"refId": "ref-nativo"}, {"refId": "obj-tabbed"}]),
        # Dos objetos distintos declaran el mismo id interno: el contenedor no dice cuál muestra.
        _obj("obj-hijo-1", "barchart", containerChildId="ref-nativo"),
        _obj("obj-hijo-2", "linechart", containerChildId="ref-nativo"),
        _obj("obj-tabbed", "sn-tabbed-container",
             children=[{"childRefId": "ref-tab", "label": "Pestaña A"}]),
        _obj("obj-hijo-tab", "table", childRefId="ref-tab"),
        _obj("obj-huerfano", "kpi"),
        _obj("med-1", "measure", qMeasure={"qDef": "Sum(Valor)"}, qMetaDef={"title": "Medida uno"}),
        _obj("med-2", "measure", qMeasure={"qDef": "Count(Id)"}, qMetaDef={"title": "Medida dos"}),
        _obj("dim-1", "dimension", qDim={"qFieldDefs": ["Campo"]}, qMetaDef={"title": "Dimensión uno"}),
    ]
    return {
        "objetos": objetos,
        "script": "///$tab Principal\r\nLET vUno = 1;\r\nSET vDos = 'a';\r\n",
        "variables": [{"qName": "vUno", "qDefinition": "1", "qIsScriptCreated": True},
                      {"qName": "vDos", "qDefinition": "a", "qIsScriptCreated": True}],
    }


SCRIPT_QVW = ("///$tab Principal\r\nSET ThousandSep='.';\r\nLET vUno = 1;\r\n"
              "///$tab Salida\r\nSTORE Ventas INTO [lib://datos/ventas.qvd] (qvd);\r\n")


def _resumen_qvw(variable_extra: str = "") -> bytes:
    """Resumen sintético que imita al real: ids con prefijo `Document\\` en SheetObject, ids sin
    prefijo en Expression, un ShownValue con una cifra marcadora y los Discriminator adentro."""
    xml = (
        "<DocumentSummary>"
        "<Sheet><SheetId>SH01</SheetId><Title>Resumen</Title><ChildObjects>"
        "<ObjectId>Document\\CH01</ObjectId><ObjectId>Document\\TB01</ObjectId></ChildObjects></Sheet>"
        "<Sheet><SheetId>SH02</SheetId><Title>Detalle</Title><ChildObjects/></Sheet>"
        "<SheetObject><ObjectId>Document\\CH01</ObjectId><Caption>Ventas &lt;mes&gt;</Caption>"
        "<Type>Chart</Type><Field>Mes</Field><Text></Text></SheetObject>"
        "<SheetObject><ObjectId>Document\\TB01</ObjectId><Caption>Tabla</Caption>"
        "<Type>TableBox</Type><Field></Field><Text>Detalle</Text></SheetObject>"
        "<Expression><ObjectId>CH01</ObjectId><Definition>Sum(Monto)</Definition>"
        "<Label>Monto</Label><Comment>suma simple</Comment></Expression>"
        "<VariableDescription><Name>vUno</Name><RawValue>1</RawValue>"
        "<ShownValue>98765</ShownValue><IsReserved>false</IsReserved><IsConfig>true</IsConfig>"
        "</VariableDescription>"
        "<VariableDescription><Name>OSUser</Name><RawValue>x</RawValue>"
        "<ShownValue>zz</ShownValue><IsReserved>true</IsReserved><IsConfig>false</IsConfig>"
        "</VariableDescription>"
        f"{variable_extra}"
        "<LineageInfo><Discriminator>lib://datos/ventas.qvd (qvd)</Discriminator></LineageInfo>"
        "<LineageInfo><Discriminator>lib://datos/ventas.qvd (qvd)</Discriminator></LineageInfo>"
        "<LineageInfo><Discriminator>RESIDENT Ventas &amp; co</Discriminator></LineageInfo>"
        "<TaskInfo><SchedulerTaskName>Recarga diaria</SchedulerTaskName>"
        "<ExecutionTime>0000000000000000</ExecutionTime></TaskInfo>"
        "</DocumentSummary>"
    )
    return xml.encode("utf-8")


@pytest.fixture
def qvw_sintetico() -> bytes:
    """`.qvw` falso en bytes: ruido, un bloque zlib con el script tras un preámbulo binario, y dos
    resúmenes. El primero trae una variable que el último no tiene (el último es el que vale)."""
    import zlib
    bloque = b"\x01\x02\x03" + SCRIPT_QVW.encode("utf-8") + b"\x01\x02\x03\x04\x05" + b"x" * 300
    primero = _resumen_qvw("<VariableDescription><Name>vViejo</Name><RawValue>0</RawValue>"
                           "<ShownValue>1</ShownValue><IsReserved>false</IsReserved>"
                           "<IsConfig>false</IsConfig></VariableDescription>")
    return (b"QVW\x00" * 8 + b"\x00\xff" * 50 + zlib.compress(bloque) + b"\x00" * 20
            + primero + b"\x00" * 10 + _resumen_qvw() + b"\x00\x00")


def _qvd_minimo(ruta, campo: str, valores: list[str]) -> None:
    """Escribe un QVD mínimo con un campo de texto, en el formato que lee `herramientas.qvd`.

    Cabecera XML cerrada con `\r\n\0`, la tabla de símbolos (byte 0x04, texto UTF-8 y `\0`
    por símbolo) y un byte de índice por fila (BitWidth 8, BitOffset 0, Bias 0).
    """
    from pathlib import Path
    from xml.sax.saxutils import escape

    simbolos = list(dict.fromkeys(valores))
    if len(simbolos) > 256:
        raise ValueError("el QVD mínimo admite hasta 256 valores distintos (un byte por índice)")
    tabla = b"".join(b"\x04" + s.encode("utf-8") + b"\x00" for s in simbolos)
    registros = bytes(simbolos.index(v) for v in valores)
    cabecera = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
        "<QvdTableHeader>\r\n"
        "  <QvBuildNo>0</QvBuildNo>\r\n"
        "  <CreatorDoc>prueba</CreatorDoc>\r\n"
        "  <CreateUtcTime>2026-11-20 00:00:00</CreateUtcTime>\r\n"
        "  <TableName>Prueba</TableName>\r\n"
        "  <Fields>\r\n"
        "    <QvdFieldHeader>\r\n"
        f"      <FieldName>{escape(campo)}</FieldName>\r\n"
        "      <BitOffset>0</BitOffset>\r\n"
        "      <BitWidth>8</BitWidth>\r\n"
        "      <Bias>0</Bias>\r\n"
        f"      <NoOfSymbols>{len(simbolos)}</NoOfSymbols>\r\n"
        "      <Offset>0</Offset>\r\n"
        f"      <Length>{len(tabla)}</Length>\r\n"
        "      <Tags></Tags>\r\n"
        "    </QvdFieldHeader>\r\n"
        "  </Fields>\r\n"
        "  <RecordByteSize>1</RecordByteSize>\r\n"
        f"  <NoOfRecords>{len(valores)}</NoOfRecords>\r\n"
        f"  <Offset>{len(tabla)}</Offset>\r\n"
        f"  <Length>{len(registros)}</Length>\r\n"
        "</QvdTableHeader>\r\n"
    )
    Path(ruta).write_bytes(cabecera.encode("utf-8") + b"\x00" + tabla + registros)


@pytest.fixture
def escribir_qvd():
    """Devuelve `escribir_qvd(ruta, campo, valores)`. La ruta va siempre bajo `tmp_path`."""
    return _qvd_minimo
