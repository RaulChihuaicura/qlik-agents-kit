"""Detección de la plataforma Qlik a partir de lo que entrega el analista, y rutas UNC."""
import re
import subprocess

MENSAJE_AMBIGUO = "Indica el GUID, la URL de la app o la ruta del .qvw/.qvf"

_GUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_LINEA_NET_USE = re.compile(r"([A-Za-z]:)\s+(\\\\\S.*?)\s*(?:\s{2,}\S.*)?$")


class EntradaAmbigua(ValueError):
    """La entrada no permite saber qué app o archivo Qlik se quiere."""


def detectar(entrada: str) -> dict:
    texto = (entrada or "").strip().strip("\"'").strip()
    if not texto:
        raise EntradaAmbigua(MENSAJE_AMBIGUO)
    minuscula = texto.lower()
    if minuscula.endswith(".qvw"):
        return {"plataforma": "qlikview", "ruta": texto}
    if minuscula.endswith(".qvf"):
        return {"plataforma": "qlik-sense-qvf", "ruta": texto}
    guid = _GUID.search(texto)
    if guid:
        return {"plataforma": "qlik-sense", "id": guid.group(0).lower()}
    raise EntradaAmbigua(MENSAJE_AMBIGUO)


def _parsear_net_use(texto: str) -> dict[str, str]:
    mapa: dict[str, str] = {}
    for linea in texto.splitlines():
        m = _LINEA_NET_USE.search(linea.rstrip())
        if m:
            mapa[m.group(1).upper()] = m.group(2).strip()
    return mapa


def mapa_unidades() -> dict[str, str]:
    """Letras de unidad mapeadas a su ruta UNC, según `net use`. {} si falla."""
    try:
        r = subprocess.run(
            ["net", "use"], capture_output=True, text=True,
            encoding="oem", errors="replace", timeout=15,
        )
        return _parsear_net_use(r.stdout)
    except Exception:
        return {}


def a_unc(ruta: str, mapa: dict[str, str]) -> str:
    unidad = ruta[:2].upper()
    if len(ruta) >= 2 and ruta[1] == ":":
        for letra, unc in mapa.items():
            if letra.upper() == unidad:
                resto = ruta[2:].lstrip("\\/")
                base = unc.rstrip("\\")
                return base + "\\" + resto if resto else base
    return ruta
