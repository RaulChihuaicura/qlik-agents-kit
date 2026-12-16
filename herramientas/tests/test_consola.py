import io
import subprocess
import sys
from pathlib import Path

from herramientas import consola

RAIZ = Path(__file__).resolve().parents[2]


def test_salida_a_tuberia_es_utf8():
    codigo = (
        "from herramientas.consola import preparar_salida\n"
        "preparar_salida()\n"
        "print('canción')\n"
    )
    r = subprocess.run([sys.executable, "-c", codigo], cwd=RAIZ, capture_output=True)
    assert r.returncode == 0
    assert r.stdout.decode("utf-8").strip() == "canción"


def test_terminal_no_se_toca(monkeypatch):
    class Falsa(io.StringIO):
        llamadas = 0

        def isatty(self):
            return True

        def reconfigure(self, **kw):
            Falsa.llamadas += 1

    monkeypatch.setattr(sys, "stdout", Falsa())
    monkeypatch.setattr(sys, "stderr", Falsa())
    consola.preparar_salida()
    assert Falsa.llamadas == 0


def test_flujo_sin_reconfigure_no_falla(monkeypatch):
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    monkeypatch.setattr(sys, "stderr", io.StringIO())
    consola.preparar_salida()
    consola.preparar_salida()
