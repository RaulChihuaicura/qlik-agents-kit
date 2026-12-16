import pytest

from herramientas.escanear_credenciales import redactar, escanear, Hallazgo, main


def test_redacta_xpassword_y_conserva_resto():
    s = "CONNECT TO [x] (XUser" + "Id is abc, XPass" + "word is Ab12);"
    out, lineas = redactar(s)
    assert "Ab12" not in out and "abc" not in out
    assert out.count("[REDACTADO]") == 2 and lineas == [1]


def test_redacta_dentro_de_comillas_simples():
    s = "x\nCONNECT TO 'Provider=SQLOLEDB;Pass" + "word=Abc123;User " + "ID=u1';"
    out, lineas = redactar(s)
    assert "Abc123" not in out and "u1" not in out
    assert out.rstrip().endswith("';") and lineas == [2]


def test_redacta_url_con_usuario_y_clave():
    out, _ = redactar("lib://x https://u:cl" + "ave@host/a")
    assert "clave" not in out


def test_escanear_no_marca_lo_ya_redactado():
    out, _ = redactar("p" + "wd=Zz9;")
    assert escanear(out, "a.qvs") == []


def test_escanear_marca_credencial_sin_redactar():
    h = escanear("a\np" + "wd=Zz9;", "a.qvs")
    assert h == [Hallazgo("a.qvs", 2, "credencial")]


def test_lista_de_identificadores_solo_en_cambios():
    codigos = "\n".join(str(4000000 + i) for i in range(5))
    assert [x.regla for x in escanear(codigos, "cambios/001-x/supuestos.md")] == ["lista-identificadores"]
    assert escanear(codigos, "modelos/x/script.qvs") == []


def test_cifras_agregadas_con_separador_no_son_lista():
    assert escanear("4.075 SKU, 20.124 SKU, 1.234.567 h, 973, 159", "cambios/001-x/verificacion.md") == []


def test_cli_sale_1_con_hallazgo(tmp_path):
    f = tmp_path / "a.qvs"; f.write_text("p" + "wd=Zz9;", encoding="utf-8")
    assert main([str(f)]) == 1


import subprocess

import pytest

from herramientas.escanear_credenciales import _autotest, _casos


def test_autotest_pasa_y_cubre_los_casos_de_los_tests():
    assert _autotest() is None
    assert len(_casos()) >= 15


@pytest.mark.parametrize("texto,resto", [
    ("SET vPass" + "word = 'Secreto';", "Secreto"),
    ("LET vP" + "wd = 'Secreto';", "Secreto"),
    ("Pass" + 'word="Secreto";User ' + "ID=x", "Secreto"),
    ('"pass' + 'word": "Secreto"', "Secreto"),
    ("Pass" + "word=Secre,to;", "to;"),
    ("P" + "wd={Secr;eto};", "eto"),
])
def test_valores_entre_comillas_llaves_y_con_coma(texto, resto):
    out, lineas = redactar(texto)
    assert resto not in out and lineas == [1]
    assert escanear(texto, "a.qvs") == [Hallazgo("a.qvs", 1, "credencial")]
    assert escanear(out, "a.qvs") == []
    assert redactar(out)[0] == out


def test_conserva_comillas_y_llaves():
    assert redactar("SET vPass" + "word = 'S1';")[0] == "SET vPass" + "word = '[REDACTADO]';"
    assert redactar("P" + "wd={S;1};")[0] == "P" + "wd={[REDACTADO]};"


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def test_staged_lee_el_index_desde_un_subdirectorio(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-q")
    sub = tmp_path / "sub"; sub.mkdir()
    f = sub / "a.qvs"; f.write_text("p" + "wd=Zz9;", encoding="utf-8")
    _git(tmp_path, "add", "sub/a.qvs")
    f.write_text("limpio\n", encoding="utf-8")  # copia de trabajo limpia, index no
    monkeypatch.chdir(sub)
    assert main(["--staged"]) == 1


def test_staged_limpio_sale_0(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-q")
    (tmp_path / "a.qvs").write_text("limpio\n", encoding="utf-8")
    _git(tmp_path, "add", "a.qvs")
    monkeypatch.chdir(tmp_path)
    assert main(["--staged"]) == 0


def test_ruta_inexistente_falla():
    assert main(["no_existe_xyz.qvs"]) != 0


def test_utf16_se_decodifica(tmp_path):
    f = tmp_path / "a.qvs"; f.write_bytes(("p" + "wd=Zz9;").encode("utf-16"))
    assert main([str(f)]) == 1


def test_binario_real_se_omite(tmp_path):
    f = tmp_path / "a.bin"; f.write_bytes(b"\x00\x01\x02p" + b"wd=Zz9;")
    assert main([str(f)]) == 0


@pytest.mark.parametrize("texto,resto", [
    ("Pass" + "word='Sec\"reto'", "Sec"),
    ("Pass" + "word=\"it's\"", "it's"),
    ("Pass" + "word='abc", "abc"),
    ("P" + "wd={abc", "abc"),
])
def test_comillas_mixtas_y_sin_cierre(texto, resto):
    out, lineas = redactar(texto)
    assert resto not in out and lineas == [1]
    assert escanear(texto, "a.qvs") == [Hallazgo("a.qvs", 1, "credencial")]
    assert escanear(out, "a.qvs") == []


def test_linea_enorme_sin_backtracking():
    import time
    texto = "x" * 150000 + " y" * 100 + "x" * 150000 + " Pass" + "word=Zz9; fin"
    t = time.perf_counter(); out, _ = redactar(texto); t_red = time.perf_counter() - t
    t = time.perf_counter(); h = escanear(texto, "a.json"); t_esc = time.perf_counter() - t
    assert "Zz9" not in out and len(h) == 1
    assert t_red < 2 and t_esc < 2, (t_red, t_esc)
    for t0 in ("Pass" + 'word="' + "a" * 300000, "x" * 300000 + "://"):
        t = time.perf_counter(); redactar(t0); escanear(t0, "a.json")
        assert time.perf_counter() - t < 2


def test_staged_con_ruta_no_ascii(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-q")
    d = tmp_path / "cambios" / "001-análisis"; d.mkdir(parents=True)
    f = d / "propuesta.md"; f.write_text("p" + "wd=Zz9;", encoding="utf-8")
    _git(tmp_path, "add", "-A")
    f.write_text("limpio\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert main(["--staged"]) == 1


def test_url_acotada_en_json_minificado_de_una_linea():
    import time
    urls = ",".join('"http://h%d:8080/x%d"' % (i, i) for i in range(9000))
    json_min = '{"u":[' + urls + ']}'
    assert len(json_min) >= 150000
    repetido = "a://" * 70000
    for t0 in (json_min, repetido, "a://a:" * 40000):
        t = time.perf_counter(); redactar(t0); t1 = time.perf_counter() - t
        t = time.perf_counter(); escanear(t0, "a.json"); t2 = time.perf_counter() - t
        assert t1 < 2 and t2 < 2, (len(t0), t1, t2)


def test_url_con_clave_sigue_redactandose():
    for u in ("https://u:cl" + "ave@host/a", "odbc+mssql://u:cl" + "ave@h"):
        out, _ = redactar(u)
        assert "clave" not in out and "@" in out


# Marca visible para permitir una línea (autorizada por el aprobador el 19-11-2026).
from herramientas.escanear_credenciales import MARCA_PERMITIR

_CRED = "p" + "wd=Zz9;"


def test_marca_al_final_permite_la_linea():
    assert escanear(_CRED + "  " + MARCA_PERMITIR, "a.py") == []


def test_sin_marca_la_linea_se_marca():
    assert escanear(_CRED, "a.py") == [Hallazgo("a.py", 1, "credencial")]


def test_marca_al_medio_no_cuenta():
    assert len(escanear(_CRED + " " + MARCA_PERMITIR + " x", "a.py")) == 1


def test_marca_no_vale_fuera_de_py():
    linea = _CRED + " " + MARCA_PERMITIR
    for ruta in ("extraccion.json", "modelos/x/script.qvs", "notas.py.txt"):
        assert escanear(linea, ruta) == [Hallazgo(ruta, 1, "credencial")]
    assert escanear(linea, "herramientas" + chr(92) + "A.PY") == []


def test_redactar_ignora_la_marca():
    out, lineas = redactar(_CRED + " " + MARCA_PERMITIR)
    assert "Zz9" not in out and lineas == [1]


def test_cli_lista_las_lineas_permitidas(tmp_path, capsys):
    f = tmp_path / "a.py"
    f.write_text("x = 1\n" + _CRED + "  " + MARCA_PERMITIR + "\n", encoding="utf-8")
    assert main([str(f)]) == 0
    salida = capsys.readouterr().out
    assert "Líneas permitidas por marca: 1" in salida
    assert str(f) + ":2" in salida
    assert "Zz9" not in salida


# --- JSON: se escanea por hojas, no por el texto serializado ---
import json


def test_json_redactado_con_comillas_dobles_no_se_marca():
    # Serializado, las comillas quedan escapadas (\") y la rama sin envolver matchearía.
    texto = json.dumps({"script": "CONNECT TO 'x' (Pass" + 'word="[REDACTADO]");'})
    assert '\\"' in texto
    assert escanear(texto, "modelos/x/extraccion.json") == []


def test_json_con_credencial_reporta_el_camino(tmp_path, capsys):
    datos = {"objetos": [{"propiedades": {"d": "ok"}}, {"propiedades": {"d": "p" + "wd=Zz9;"}}]}
    f = tmp_path / "extraccion.json"
    f.write_text(json.dumps(datos, indent=1), encoding="utf-8")
    assert escanear(f.read_text(encoding="utf-8"), "e.json") == [
        Hallazgo("e.json", 0, "credencial", "objetos[1].propiedades.d")]
    assert main([str(f)]) == 1
    salida = capsys.readouterr().out
    assert str(f) + ":objetos[1].propiedades.d credencial" in salida and "Zz9" not in salida


def test_json_clave_secreta_con_valor_se_marca():
    clave = "pass" + "word"
    assert len(escanear(json.dumps({"a": {clave: "Zz9"}}), "e.json")) == 1
    assert escanear(json.dumps({"a": {clave: "[REDACTADO]"}}), "e.json") == []


def test_json_invalido_cae_al_escaneo_por_lineas():
    texto = '{"a": 1,\n"b": "p' + 'wd=Zz9;"'
    assert escanear(texto, "e.json") == [Hallazgo("e.json", 2, "credencial")]


def test_json_con_clave_duplicada_cae_al_escaneo_por_lineas():
    # json.loads se queda con la última; la primera no puede esconder una credencial.
    texto = '{"a": "p' + 'wd=Zz9;",\n"a": "ok"}'
    assert escanear(texto, "e.json") == [Hallazgo("e.json", 1, "credencial")]


# --- tokens en cadenas de conexión (spec §9) ---
_TOK = "Zz9aB3cD4eF5"
_M = "[REDACTADO]"


@pytest.mark.parametrize("texto,queda", [
    ("Authori" + "zation: Bea" + "rer " + _TOK, "Authori" + "zation: Bea" + "rer " + _M),
    ("h = 'Bea" + "rer " + _TOK + "';", "h = 'Bea" + "rer " + _M + "';"),
    ('WITH CONNECTION (HTTPHEADER "Authori' + 'zation" "Bas' + 'ic ' + _TOK + '==")',
     'WITH CONNECTION (HTTPHEADER "Authori' + 'zation" "Bas' + 'ic ' + _M + '")'),
    ('{"Authori' + 'zation": "' + _TOK + '"}', '{"Authori' + 'zation": "' + _M + '"}'),
    ("https://h/v1/x?api_" + "key=" + _TOK + "&n=1", "https://h/v1/x?api_" + "key=" + _M + "&n=1"),
    ("u=https://h/x?a=1&api" + "key=" + _TOK, "u=https://h/x?a=1&api" + "key=" + _M),
    ("url=https://h/x?access" + "_token=" + _TOK + "#f", "url=https://h/x?access" + "_token=" + _M + "#f"),
    ("Server=h;refresh" + "_token=" + _TOK + ";Db=x", "Server=h;refresh" + "_token=" + _M + ";Db=x"),
    ("Server=h; client" + "_secret = " + _TOK + ";", "Server=h; client" + "_secret = " + _M + ";"),
    ("https://h/feed?to" + "ken=" + _TOK, "https://h/feed?to" + "ken=" + _M),
])
def test_tokens_se_redactan_y_la_salida_escanea_limpia(texto, queda):
    out, lineas = redactar(texto)
    assert out == queda and lineas == [1]
    assert _TOK not in out
    assert len(escanear(texto, "a.qvs")) == 1
    assert escanear(out, "a.qvs") == []
    assert redactar(out) == (out, [])


@pytest.mark.parametrize("texto", [
    "El token de sesión expira a los 30 minutos; pide uno nuevo con el botón.",
    "LET vTokenCount = Count(DISTINCT TokenCount);",
    "https://h/api/v1/tokens?page=2&limit=10&TokenCount=5",
    "https://h/oauth/token",
    "La autorización (Authorization) la da el jefe de área.",
    "Bearer de la tarjeta: ver anexo.",
    "x = {'Authori" + "zation': f'Bea" + "rer {clave}'}",
])
def test_no_secretos_no_se_marcan(texto):
    assert escanear(texto, "a.qvs") == []
    assert redactar(texto) == (texto, [])


def test_tokens_linea_de_200_kb_en_menos_de_1_s():
    import time
    piezas = ("Bea" + "rer ", "a" * 50000, "?to" + "ken=", "Authori" + "zation: ",
              " " * 30000, "&api_" + "key", ";" + " " * 20000, "Bea" + "rer " + " " * 20000)
    adversarios = [("".join(piezas) * 3)[:200000]]
    adversarios += [(p * (200000 // len(p) + 1))[:200000] for p in
                    ("Bea" + "rer ", "?to" + "ken=", "&api_" + "key=", "Authori" + "zation: ",
                     '"Authori' + 'zation" "', "; ")]
    adversarios.append("Bea" + "rer " + "a" * 200000)
    for texto in adversarios:
        assert len(texto) >= 200000 and "\n" not in texto
        t = time.perf_counter(); redactar(texto); escanear(texto, "a.qvs")
        dt = time.perf_counter() - t
        assert dt < 1, (texto[:30], dt)


def test_autotest_cubre_tokens():
    nombres = [n for n, _ in _casos()]
    assert sum("token" in n for n in nombres) >= 10
    assert sum("no secreto" in n for n in nombres) >= 3


def test_hojas_vive_en_el_escaner():
    from herramientas import escanear_credenciales, extraer_sense
    assert extraer_sense._hojas is escanear_credenciales._hojas


def test_numero_bajo_clave_secreta():
    from herramientas.escanear_credenciales import caminos_con_credencial
    clave = "pass" + "word"
    assert caminos_con_credencial({clave: 12345678}) == [clave]


def test_lista_bajo_clave_secreta():
    from herramientas.escanear_credenciales import caminos_con_credencial
    caminos = caminos_con_credencial({"p" + "wd": ["x"]})
    assert caminos and caminos[0].startswith("p" + "wd")


def test_clave_con_credencial():
    from herramientas.escanear_credenciales import caminos_con_credencial
    k = "P" + "assword=Ab12;"
    caminos = caminos_con_credencial({k: 1})
    assert caminos and "Ab12" not in "".join(caminos)


def test_ninguna_ruta_lleva_el_texto_de_una_clave_con_credencial():
    from herramientas.escanear_credenciales import caminos_con_credencial
    k = "P" + "assword=Ab12;"
    casos = [
        {k: {"p" + "wd": "x"}},                 # clave anidada, ancestro con credencial
        {k: {"p" + "wd=Zz9;": 1}},              # clave con credencial dentro de otra
        {k: "P" + "assword=Xy99;"},             # valor string bajo una clave con credencial
        {"a": [{k: 5}]},                        # dentro de una lista
    ]
    for caso in casos:
        caminos = caminos_con_credencial(caso)
        assert caminos
        texto = "".join(caminos)
        assert "Ab12" not in texto and "Zz9" not in texto and "Xy99" not in texto


def test_json_muy_anidado_no_revienta():
    from herramientas.escanear_credenciales import caminos_con_credencial
    nodo = {}
    for _ in range(5000):
        nodo = {"a": nodo}
    assert caminos_con_credencial(nodo) == []


@pytest.mark.parametrize("clave", ["api_" + "key", "access" + "_token", "to" + "ken", "client" + "_secret"])
def test_query_rest_redacta(clave):
    out, _ = redactar('QUERY "' + clave + '" "Ab12cd34"')
    assert "Ab12cd34" not in out


def test_bearer_corto_se_marca():
    assert escanear("Authori" + "zation: Bea" + "rer " + "abcdef", "a.txt")


def test_sin_git_mensaje_claro(monkeypatch, capsys):
    def sin_git(*a, **k):
        raise FileNotFoundError("git")
    monkeypatch.setattr("herramientas.escanear_credenciales.subprocess.run", sin_git)
    assert main([]) == 1
    assert "git no está instalado" in capsys.readouterr().err


def test_commits_secreto_agregado_y_borrado(tmp_path, monkeypatch, capsys):
    import subprocess

    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.name", "t")
    git("config", "user.email", "t@t")
    git("config", "commit.gpgsign", "false")
    (tmp_path / "base.txt").write_text("base\n", encoding="utf-8")
    git("add", "base.txt")
    git("commit", "-q", "-m", "base")
    (tmp_path / "a.qvs").write_text("x\n" + "p" + "wd=Zz9;\n", encoding="utf-8")
    git("add", "a.qvs")
    git("commit", "-q", "-m", "agrega")
    (tmp_path / "a.qvs").write_text("x\n", encoding="utf-8")
    git("add", "a.qvs")
    git("commit", "-q", "-m", "borra")
    monkeypatch.chdir(tmp_path)
    assert main(["--commits", "HEAD~2..HEAD"]) == 1
    salida = capsys.readouterr().out
    assert "Zz9" not in salida
    assert ":a.qvs:2 credencial" in salida


def _repo_temporal(tmp_path, monkeypatch):
    import subprocess

    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.name", "t")
    git("config", "user.email", "t@t")
    git("config", "commit.gpgsign", "false")
    git("config", "core.autocrlf", "false")
    (tmp_path / "base.txt").write_text("base\n", encoding="utf-8")
    git("add", "base.txt")
    git("commit", "-q", "-m", "base")
    monkeypatch.chdir(tmp_path)
    return git


def test_commits_lista_de_identificadores_agregada_y_borrada(tmp_path, monkeypatch, capsys):
    git = _repo_temporal(tmp_path, monkeypatch)
    carpeta = tmp_path / "cambios" / "x"
    carpeta.mkdir(parents=True)
    (carpeta / "a.md").write_text("\n".join(str(4000000 + i) for i in range(5)) + "\n", encoding="utf-8")
    git("add", "cambios")
    git("commit", "-q", "-m", "agrega")
    git("rm", "-q", "cambios/x/a.md")
    git("commit", "-q", "-m", "borra")
    assert main(["--commits", "HEAD~2..HEAD"]) == 1
    salida = capsys.readouterr().out
    assert "cambios/x/a.md:1 lista-identificadores" in salida
    assert "4000000" not in salida


def test_commits_utf16_agregado_y_borrado(tmp_path, monkeypatch, capsys):
    git = _repo_temporal(tmp_path, monkeypatch)
    (tmp_path / "s.qvs").write_text("x\n" + "p" + "wd=Zz9;\n", encoding="utf-16")
    git("add", "s.qvs")
    git("commit", "-q", "-m", "agrega")
    git("rm", "-q", "s.qvs")
    git("commit", "-q", "-m", "borra")
    assert main(["--commits", "HEAD~2..HEAD"]) == 1
    salida = capsys.readouterr().out
    assert "Zz9" not in salida
    assert ":s.qvs:2 credencial" in salida


def test_commits_binario_de_verdad_se_salta(tmp_path, monkeypatch, capsys):
    git = _repo_temporal(tmp_path, monkeypatch)
    (tmp_path / "b.bin").write_bytes(b"\x00\x01\x02" + b"p" + b"wd=Zz9;" + b"\x00")
    git("add", "b.bin")
    git("commit", "-q", "-m", "binario")
    assert main(["--commits", "HEAD~1..HEAD"]) == 0


def test_commits_ruta_con_espacios(tmp_path, monkeypatch, capsys):
    git = _repo_temporal(tmp_path, monkeypatch)
    (tmp_path / "con espacio.qvs").write_text("p" + "wd=Zz9;\n", encoding="utf-8")
    git("add", "con espacio.qvs")
    git("commit", "-q", "-m", "agrega")
    assert main(["--commits", "HEAD~1..HEAD"]) == 1
    assert ":con espacio.qvs:1 credencial" in capsys.readouterr().out
