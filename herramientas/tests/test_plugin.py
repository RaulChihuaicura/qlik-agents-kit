import json
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def test_plugin_json_minimo():
    d = json.loads((RAIZ / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert d["name"] == "qlik-agents-kit" and re.fullmatch(r"\d+\.\d+\.\d+", d["version"])


def test_marketplace_una_entrada_en_la_raiz():
    d = json.loads((RAIZ / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    assert d["name"] == "qlik-agents-kit" and d["owner"]["name"]
    assert [(p["name"], p["source"]) for p in d["plugins"]] == [("qlik-agents-kit", "./")]


def test_agentes_en_agents_y_no_en_punto_claude():
    assert len(list((RAIZ / "agents").glob("*.md"))) == 7 and not (RAIZ / ".claude" / "agents").exists()


def test_ningun_py_del_plugin_da_syntaxwarning():
    # Una secuencia de escape invalida ('\M' en una ruta de Windows) es SyntaxWarning hoy y
    # sera SyntaxError en una version futura de Python.
    import warnings
    for ruta in sorted(RAIZ.rglob("*.py")):
        if any(p in (".venv", ".superpowers", "__pycache__") for p in ruta.relative_to(RAIZ).parts):
            continue
        with warnings.catch_warnings():
            warnings.simplefilter("error", SyntaxWarning)
            compile(ruta.read_text(encoding="utf-8"), str(ruta), "exec")
