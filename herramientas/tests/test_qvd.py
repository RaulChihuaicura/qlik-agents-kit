import json
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def _qvd(*args):
    r = subprocess.run([sys.executable, "-m", "herramientas.qvd", "--json", *map(str, args)],
                       cwd=RAIZ, capture_output=True)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    return json.loads(r.stdout.decode("utf-8"))


def test_qvd_info_cuenta_registros(tmp_path, escribir_qvd):
    ruta = tmp_path / "prueba.qvd"
    escribir_qvd(ruta, "Código", ["a", "a", "b"])
    info = _qvd("info", ruta)
    assert info["registros"] == 3
    assert info["campos"] == 1


def test_qvd_unique_detecta_repetido(tmp_path, escribir_qvd):
    ruta = tmp_path / "prueba.qvd"
    escribir_qvd(ruta, "Código", ["a", "a", "b"])
    r = _qvd("unique", ruta, "Código")
    assert r["unica"] is False
    assert (r["registros"], r["distintos"], r["valores_repetidos"], r["filas_sobrantes"]) == (3, 2, 1, 1)


def test_qvd_unique_reconoce_llave_unica(tmp_path, escribir_qvd):
    # Control del instrumento: sin este caso, un `unica` siempre falso pasaría la prueba anterior.
    ruta = tmp_path / "prueba.qvd"
    escribir_qvd(ruta, "Código", ["a", "b", "c"])
    assert _qvd("unique", ruta, "Código")["unica"] is True


def test_qvd_error_por_tuberia_sale_en_utf8(tmp_path, escribir_qvd):
    # `emit` ya fuerza UTF-8 en stdout; stderr solo lo arregla `preparar_salida()`.
    ruta = tmp_path / "prueba.qvd"
    escribir_qvd(ruta, "Código", ["a"])
    r = subprocess.run([sys.executable, "-m", "herramientas.qvd", "unique", str(ruta), "Otro"],
                       cwd=RAIZ, capture_output=True)
    assert r.returncode == 2
    assert "Código" in r.stderr.decode("utf-8")
