import json
from pathlib import Path

import pytest

from herramientas import cambio
from herramientas.cambio import (avanzar, evaluar_aprobacion, faltantes, leer_aprobadores,
                                 leer_estado, nuevo)

RAIZ_REPO = Path(__file__).resolve().parents[2]
HEAD = "abc1234def5678abc1234def5678abc1234def56"
APROB = frozenset({"aprobador-ejemplo"})
SI = lambda n: (True, "ok", HEAD)
NO = lambda n: (False, "sin aprobación", None)


@pytest.fixture
def raiz(tmp_path):
    (tmp_path / "modelos" / "m").mkdir(parents=True)
    (tmp_path / "modelos" / "m" / "ficha.md").write_text("---\nplataforma: qlik-sense\n---\n", encoding="utf-8")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "aprobadores.json").write_text(json.dumps({"aprobadores": ["aprobador-ejemplo"]}))
    _marcar(tmp_path, "pr")
    return tmp_path


def _marcar(raiz, modo):
    marcador = raiz / ".qlik-agents-kit" / "config.json"
    marcador.parent.mkdir(exist_ok=True)
    marcador.write_text(json.dumps({"version": 1, "modo_aprobacion": modo}), encoding="utf-8")


def _rellenar_propuesta(carpeta, pr="PR: 7"):
    p = carpeta / "propuesta.md"
    t = p.read_text(encoding="utf-8").replace("PR:\n", pr + "\n", 1)
    for s in ("Qué", "Por qué", "Dónde va", "Cifras de control esperadas"):
        t = t.replace(f"## {s}\n", f"## {s}\ntexto\n", 1)
    p.write_text(t, encoding="utf-8")
    (carpeta / "bloque.qvs").write_text("Let vX = 1;\n", encoding="utf-8")
    with (carpeta / "supuestos.md").open("a", encoding="utf-8") as f:
        f.write("| 1 | La llave es única | `qvd unique` | 715 filas, 581 distintos | **REFUTADO** |\n")
    _revision(carpeta, "| 1 | Resuelve el hallazgo completo | PASA | el bloque cubre el caso |",
              "APTO PARA APLICAR")


def _revision(carpeta, filas, veredicto):
    ver = carpeta / "verificacion.md"
    cuerpo = ("| # | Ítem | Veredicto | Evidencia |\n|---|---|---|---|\n" + filas
              + f"\n\n**Veredicto:** {veredicto}\n")
    t = ver.read_text(encoding="utf-8").replace(
        "## Revisión antes del PR\n", f"## Revisión antes del PR\n{cuerpo}", 1)
    ver.write_text(t, encoding="utf-8")


def _sin_revision(carpeta):
    t = (_PLANT / "verificacion.md").read_text(encoding="utf-8")
    (carpeta / "verificacion.md").write_text(t, encoding="utf-8")


def _listo_para_aprobar(raiz, modo=None, con_pr=True):
    if modo:
        _marcar(raiz, modo)
    c = nuevo(raiz, "m", "c")
    _rellenar_propuesta(c, pr="PR: 7" if con_pr else "PR:")
    return c


def test_nuevo_numera_y_copia(raiz):
    (raiz / "cambios" / "001-x-y").mkdir(parents=True)
    c = nuevo(raiz, "m", "arreglo")
    assert c.name == "002-m-arreglo"
    assert (c / "bloque.qvs").read_text() == ""
    assert "Modelo: m" in (c / "propuesta.md").read_text(encoding="utf-8")
    assert leer_estado(c) == "borrador"
    assert (c / "supuestos.md").exists() and (c / "verificacion.md").exists()


def test_nuevo_sin_ficha_levanta(raiz):
    with pytest.raises(ValueError, match="ficha"):
        nuevo(raiz, "otro", "c")


def test_nuevo_slug_invalido_levanta(raiz):
    with pytest.raises(ValueError, match="slug"):
        nuevo(raiz, "m", "Mal Nombre")


def test_plantilla_fresca_no_pasa_ninguna_puerta(raiz):
    c = nuevo(raiz, "m", "c")
    for destino in ("aprobado", "verificado", "archivado"):
        assert faltantes(c, destino), destino
    assert "pendiente" not in (c / "verificacion.md").read_text(encoding="utf-8").replace("\n", " ").split("-->")[-1]


def test_no_salta_estados(raiz):
    c = _listo_para_aprobar(raiz)
    with pytest.raises(ValueError, match="No se puede pasar"):
        avanzar(c, "aplicado", confirmado_por="Ana")


def test_aprobado_exige_supuesto_medido(raiz):
    c = _listo_para_aprobar(raiz)
    (c / "supuestos.md").write_text(
        "| Supuesto | Comando | Cifra medida | Veredicto |\n|---|---|---|---|\n"
        "| a | `x` |  | VERIFICADO |\n| b | `y` | 5 | SIN MEDIR |\n", encoding="utf-8")
    assert any("supuestos.md" in f for f in faltantes(c, "aprobado"))
    with pytest.raises(ValueError, match="supuestos"):
        avanzar(c, "aprobado", aprobacion_pr=SI)


def test_aprobado_exige_pr_con_numero(raiz):
    c = _listo_para_aprobar(raiz)
    t = (c / "propuesta.md").read_text(encoding="utf-8").replace("PR: 7", "PR:")
    (c / "propuesta.md").write_text(t, encoding="utf-8")
    assert any("PR" in f for f in faltantes(c, "aprobado"))


def test_aprobado_exige_la_revision_antes_del_pr(raiz):
    c = _listo_para_aprobar(raiz)
    _sin_revision(c)
    assert any("Revisión antes del PR" in f for f in faltantes(c, "aprobado"))
    with pytest.raises(ValueError, match="Revisión antes del PR"):
        avanzar(c, "aprobado", aprobacion_pr=SI)


def test_aprobado_rechaza_un_item_con_falla(raiz):
    c = _listo_para_aprobar(raiz)
    _sin_revision(c)
    _revision(c, "| 1 | Resuelve | PASA | ok |\n| 2 | Supuestos verificados | **FALLA** | S2 refutado |",
              "APTO CON REPAROS")
    assert any("FALLA" in f for f in faltantes(c, "aprobado"))


def test_aprobado_acepta_la_palabra_falla_en_la_evidencia(raiz):
    c = _listo_para_aprobar(raiz)
    _sin_revision(c)
    _revision(c, "| 2 | Supuestos verificados | PASA CON LIMITACIÓN | la regla marcaría FALLA, "
                 "pero S2 está en Limitaciones conocidas |", "APTO CON REPAROS")
    assert faltantes(c, "aprobado") == []


def test_aprobado_rechaza_el_veredicto_no_aplicar(raiz):
    c = _listo_para_aprobar(raiz)
    _sin_revision(c)
    _revision(c, "| 1 | Resuelve | PASA | ok |", "NO APLICAR")
    assert any("NO APLICAR" in f for f in faltantes(c, "aprobado"))


def test_aprobado_pasa_y_consulta_el_pr(raiz):
    c = _listo_para_aprobar(raiz)
    vistos = []
    avanzar(c, "aprobado", aprobacion_pr=lambda n: (vistos.append(n), (True, "ok", HEAD))[1])
    assert vistos == [7] and leer_estado(c) == "aprobado"


def test_aprobado_sin_aprobacion_levanta(raiz):
    c = _listo_para_aprobar(raiz)
    with pytest.raises(ValueError, match="aprobación"):
        avanzar(c, "aprobado", aprobacion_pr=NO)
    assert leer_estado(c) == "borrador"


def test_humano_exige_confirmador(raiz):
    c = _listo_para_aprobar(raiz)
    avanzar(c, "aprobado", aprobacion_pr=SI)
    with pytest.raises(ValueError, match="confirma"):
        avanzar(c, "aplicado")
    avanzar(c, "aplicado", confirmado_por="Ana")
    assert leer_estado(c) == "aplicado"


def test_verificado_exige_secciones_y_sin_pendiente(raiz):
    c = _listo_para_aprobar(raiz)
    avanzar(c, "aprobado", aprobacion_pr=SI)
    avanzar(c, "aplicado", confirmado_por="Ana")
    assert len(faltantes(c, "verificado")) == 2
    ver = c / "verificacion.md"
    t = ver.read_text(encoding="utf-8")
    t = t.replace("## Comparación del script\n", "## Comparación del script\n+8 -2\n")
    t = t.replace("## Cifras medidas\n", "## Cifras medidas\n4.075\npendiente: confirmar en el front\n")
    ver.write_text(t, encoding="utf-8")
    assert any("pendiente" in f for f in faltantes(c, "verificado"))
    ver.write_text(t.replace("pendiente: confirmar en el front\n", ""), encoding="utf-8")
    avanzar(c, "verificado")
    assert leer_estado(c) == "verificado"


def test_vuelve_a_borrador_desde_verificado(raiz):
    c = _listo_para_aprobar(raiz)
    avanzar(c, "aprobado", aprobacion_pr=SI)
    avanzar(c, "aplicado", confirmado_por="Ana")
    ver = c / "verificacion.md"
    t = ver.read_text(encoding="utf-8").replace("## Comparación del script\n", "## Comparación del script\nok\n")
    ver.write_text(t.replace("## Cifras medidas\n", "## Cifras medidas\n1\n"), encoding="utf-8")
    avanzar(c, "verificado")
    avanzar(c, "borrador")
    assert leer_estado(c) == "borrador"


def test_archivado_exige_reextraccion(raiz):
    c = nuevo(raiz, "m", "c")
    assert faltantes(c, "archivado")
    ver = c / "verificacion.md"
    ver.write_text(ver.read_text(encoding="utf-8").replace(
        "## Reextracción publicada\n", "## Reextracción publicada\n2026-11-21, sin diferencias\n"), encoding="utf-8")
    assert faltantes(c, "archivado") == []


def test_historial_registra_quien(raiz):
    c = _listo_para_aprobar(raiz)
    avanzar(c, "aprobado", aprobacion_pr=SI)
    avanzar(c, "aplicado", confirmado_por="Ana")
    texto = (c / "propuesta.md").read_text(encoding="utf-8")
    assert "aprobado (kit)" in texto and "aplicado (Ana)" in texto
    assert texto.count("Estado:") == 1 and "Estado: aplicado" in texto


# --- aprobación leída de GitHub (funciones puras) ---

def _rev(login, estado, sha=HEAD):
    return {"user": {"login": login}, "state": estado, "commit_id": sha}


def _com(login, cuerpo):
    return {"user": {"login": login}, "body": cuerpo}


def test_aprobacion_de_no_aprobador_no_vale():
    ok, _ = evaluar_aprobacion("autor", HEAD, [_rev("analista", "APPROVED")], [], APROB)
    assert not ok


def test_aprobacion_vieja_no_vale():
    ok, motivo = evaluar_aprobacion("autor", HEAD, [_rev("aprobador-ejemplo", "APPROVED", "0" * 40)], [], APROB)
    assert not ok and "anterior" in motivo


def test_aprobacion_retirada_no_vale():
    revs = [_rev("aprobador-ejemplo", "APPROVED"), _rev("aprobador-ejemplo", "CHANGES_REQUESTED")]
    assert not evaluar_aprobacion("autor", HEAD, revs, [], APROB)[0]


def test_aprobacion_valida():
    revs = [_rev("aprobador-ejemplo", "COMMENTED"), _rev("aprobador-ejemplo", "APPROVED")]
    assert evaluar_aprobacion("analista", HEAD, revs, [], APROB)[0]


def test_comentario_del_aprobador_autor_vale():
    c = [_com("aprobador-ejemplo", f"Aprobado {HEAD[:7]}\n")]
    assert evaluar_aprobacion("aprobador-ejemplo", HEAD, [], c, APROB)[0]


def test_autor_aprobador_no_cuenta_su_review():
    assert not evaluar_aprobacion("aprobador-ejemplo", HEAD, [_rev("aprobador-ejemplo", "APPROVED")], [], APROB)[0]


def test_comentario_con_sha_viejo_no_vale():
    assert not evaluar_aprobacion("aprobador-ejemplo", HEAD, [], [_com("aprobador-ejemplo", "Aprobado 1111111")], APROB)[0]


def test_comentario_de_no_aprobador_no_vale():
    assert not evaluar_aprobacion("aprobador-ejemplo", HEAD, [], [_com("otro", f"Aprobado {HEAD[:7]}")], APROB)[0]


def test_comentario_con_texto_extra_no_vale():
    c = [_com("aprobador-ejemplo", f"Aprobado {HEAD[:7]}, pero revisa X")]
    assert not evaluar_aprobacion("aprobador-ejemplo", HEAD, [], c, APROB)[0]


def test_comentario_mal_escrito_se_nombra_en_el_motivo():
    c = [_com("aprobador-ejemplo", f"Aprobado {HEAD[:7]}.")]
    ok, motivo = evaluar_aprobacion("aprobador-ejemplo", HEAD, [], c, APROB)
    assert not ok
    assert f"Aprobado {HEAD[:7]}." in motivo and "formato" in motivo


def test_comentario_con_sha_viejo_se_nombra_en_el_motivo():
    c = [_com("aprobador-ejemplo", "Aprobado 1111111")]
    ok, motivo = evaluar_aprobacion("aprobador-ejemplo", HEAD, [], c, APROB)
    assert not ok
    assert "1111111" in motivo and "último commit" in motivo


def test_comentario_ajeno_que_parece_aprobacion_no_se_nombra():
    c = [_com("otro", f"Aprobado {HEAD[:7]}."), _com("aprobador-ejemplo", "se ve bien")]
    ok, motivo = evaluar_aprobacion("aprobador-ejemplo", HEAD, [], c, APROB)
    assert not ok and "formato" not in motivo and "se ve bien" not in motivo


def test_sin_archivo_de_aprobadores_levanta(tmp_path):
    with pytest.raises(ValueError, match="aprobadores"):
        leer_aprobadores(tmp_path)


def test_aprobadores_vacios_levanta(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "aprobadores.json").write_text('{"aprobadores": []}')
    with pytest.raises(ValueError, match="vacía"):
        leer_aprobadores(tmp_path)


def test_aprobadores_de_la_carpeta(tmp_path):
    # La lista vive en la carpeta de trabajo, no en el kit.
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "aprobadores.json").write_text(json.dumps({"aprobadores": ["aprobador-ejemplo", " "]}))
    assert leer_aprobadores(tmp_path) == frozenset({"aprobador-ejemplo"})


def test_aprobacion_falla_de_gh_devuelve_motivo(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "aprobadores.json").write_text('{"aprobadores": ["x"]}')

    def roto(*a, **k):
        raise OSError("sin gh")
    monkeypatch.setattr(cambio.subprocess, "run", roto)
    ok, motivo, sha = cambio.aprobacion(1, tmp_path)
    assert not ok and "gh" in motivo and sha is None


# --- ronda de correcciones 1 ---

def test_fila_estilo_verificador_cuenta_en_la_plantilla(raiz):
    c = nuevo(raiz, "m", "c")
    _rellenar_propuesta(c)
    (c / "supuestos.md").write_text((_PLANT / "supuestos.md").read_text(encoding="utf-8"), encoding="utf-8")
    assert any("supuestos.md" in f for f in faltantes(c, "aprobado"))
    with (c / "supuestos.md").open("a", encoding="utf-8") as f:
        f.write("| 1 | La llave es única | `qvd unique x` | 715 filas, 581 distintos | **REFUTADO** |\n")
    assert not any("supuestos.md" in f for f in faltantes(c, "aprobado"))


_PLANT = RAIZ_REPO / "plantillas" / "cambio"


def _verificacion(c, comparacion, cifras="4.075"):
    ver = c / "verificacion.md"
    t = ver.read_text(encoding="utf-8")
    t = t.replace("## Comparación del script\n", f"## Comparación del script\n{comparacion}\n")
    ver.write_text(t.replace("## Cifras medidas\n", f"## Cifras medidas\n{cifras}\n"), encoding="utf-8")


def test_verificado_bloqueado_por_no_verificado(raiz):
    c = nuevo(raiz, "m", "c")
    _verificacion(c, "| Script | +8 | +8 | PASA |\n\n**Veredicto:** NO VERIFICADO")
    assert any("NO VERIFICADO" in f for f in faltantes(c, "verificado"))


def test_verificado_bloqueado_por_fila_falla(raiz):
    c = nuevo(raiz, "m", "c")
    _verificacion(c, "| Variables | sin cambios | 1 nueva | FALLA |\n\n**Veredicto:** VERIFICADO")
    assert any("FALLA" in f for f in faltantes(c, "verificado"))


def test_verificado_limpio_pasa(raiz):
    c = nuevo(raiz, "m", "c")
    _verificacion(c, "| Script | +8 | +8 | PASA |\n\n**Veredicto:** VERIFICADO")
    assert faltantes(c, "verificado") == []


def test_aprobacion_corre_gh_en_la_raiz(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "aprobadores.json").write_text('{"aprobadores": ["x"]}')
    cwds = []

    def falso(cmd, **k):
        cwds.append(k.get("cwd"))
        raise OSError("sin red")
    monkeypatch.setattr(cambio.subprocess, "run", falso)
    cambio.aprobacion(1, tmp_path)
    assert cwds == [tmp_path]


# --- revisión final: puertas de verificado ---

_COMPARACION_OK = "| Script | +8 | +8 | PASA |\n\n**Veredicto:** VERIFICADO"


def test_verificado_bloqueado_por_falla_en_cifras_medidas(raiz):
    c = nuevo(raiz, "m", "c")
    cifras = ("| Cifra de control | Esperada | Medida | Veredicto |\n|---|---|---|---|\n"
              "| KPI | 4.075 | 3.900 | FALLA |")
    _verificacion(c, _COMPARACION_OK, cifras=cifras)
    falta = faltantes(c, "verificado")
    assert any("Cifras medidas" in f and "FALLA" in f for f in falta), falta


def test_falla_en_comentario_de_cifras_no_bloquea(raiz):
    c = nuevo(raiz, "m", "c")
    _verificacion(c, _COMPARACION_OK, cifras="<!-- | ejemplo | 1 | 2 | FALLA | -->\n| KPI | 4.075 | 4.075 | PASA |")
    assert faltantes(c, "verificado") == []


def test_independiente_no_es_pendiente(raiz):
    c = nuevo(raiz, "m", "c")
    _verificacion(c, _COMPARACION_OK, cifras="4.075, independiente del filtro de semana")
    assert faltantes(c, "verificado") == []


def test_pendiente_con_mayuscula_bloquea(raiz):
    c = nuevo(raiz, "m", "c")
    _verificacion(c, _COMPARACION_OK, cifras="4.075\nPendiente: confirmar en el front")
    assert any("pendiente" in f for f in faltantes(c, "verificado"))


# "pendiente" también es palabra del negocio (el pendiente de un pedido, un campo `Pendiente`).
# Solo bloquea el marcador: una línea que empieza con "pendiente" o una celda que lo dice entera.
@pytest.mark.parametrize("texto", [
    "La subestimación del pendiente de Chile es 27,1 %",
    "60.014 filas nulas de pendiente, S1",
    "`Pendiente` (L671) existe y está escrito igual",
    "`Pendiente`: sin cambios",
    "Pendiente: 1.168.323",
    "Pendiente de Chile: 4.075",
    "| Cifra de control | Esperada | Medida | Veredicto |\n|---|---|---|---|\n| Pendiente | 4.075 | 4.075 | PASA |",
])
def test_pendiente_del_negocio_no_bloquea(raiz, texto):
    c = nuevo(raiz, "m", "c")
    _verificacion(c, _COMPARACION_OK, cifras=texto)
    assert faltantes(c, "verificado") == []


@pytest.mark.parametrize("texto", [
    "Pendiente",
    "pendiente: confirmar en el front",
    "- Pendiente: confirmar en el front",
    "**Pendiente:** confirmar en el front",
    "> PENDIENTE — falta la cifra de Perú",
    "| Cifra de control | Esperada | Medida | Veredicto |\n|---|---|---|---|\n| KPI | 4.075 | | PENDIENTE |",
])
def test_marcador_pendiente_bloquea(raiz, texto):
    c = nuevo(raiz, "m", "c")
    _verificacion(c, _COMPARACION_OK, cifras=texto)
    assert any("pendiente" in f for f in faltantes(c, "verificado"))


def test_marcador_pendiente_nombra_la_linea(raiz):
    c = nuevo(raiz, "m", "c")
    _verificacion(c, _COMPARACION_OK, cifras="4.075\nPendiente: confirmar en el front")
    assert any("Pendiente: confirmar en el front" in f for f in faltantes(c, "verificado"))


# --- revisión final: aprobación ligada al cambio y a un PR abierto ---

REPO = "org/kit"


def _gh_falso(monkeypatch, pr=None, archivos=None, revisiones=None, comentarios=None):
    """Simula gh: repo view, el PR, y listas paginadas como arreglos JSON concatenados."""
    datos_pr = {"state": "open", "base": {"ref": "main"}, "user": {"login": "analista"},
                "head": {"sha": HEAD}}
    datos_pr.update(pr or {})
    if archivos is None:
        archivos = [[{"filename": "README.md"}], [{"filename": "cambios/001-m-c/propuesta.md"}]]
    if revisiones is None:
        revisiones = [[_rev("aprobador-ejemplo", "COMMENTED")], [_rev("aprobador-ejemplo", "APPROVED")]]
    paginas = {"files": archivos, "reviews": revisiones, "comments": comentarios or [[]]}
    llamadas = []

    def run(cmd, **k):
        llamadas.append(cmd)
        args = cmd[1:]
        if args[:2] == ["repo", "view"]:
            out = REPO + "\n"
        else:
            ruta = args[1]
            assert ruta.startswith(f"repos/{REPO}/"), ruta
            final = ruta.rsplit("/", 1)[-1]
            if final in paginas:
                assert "--paginate" in args, cmd
                out = "".join(json.dumps(p) for p in paginas[final])  # gh pega las páginas: [..][..]
            else:
                out = json.dumps(datos_pr)
        return cambio.subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
    monkeypatch.setattr(cambio.subprocess, "run", run)
    return llamadas


def test_aprobacion_pr_cerrado_no_vale(raiz, monkeypatch):
    c = nuevo(raiz, "m", "c")
    _gh_falso(monkeypatch, pr={"state": "closed"})
    ok, motivo, sha = cambio.aprobacion(7, raiz, c)
    assert not ok and sha is None and "abierto" in motivo


def test_aprobacion_base_distinta_de_main_no_vale(raiz, monkeypatch):
    c = nuevo(raiz, "m", "c")
    _gh_falso(monkeypatch, pr={"base": {"ref": "desarrollo"}})
    ok, motivo, _ = cambio.aprobacion(7, raiz, c)
    assert not ok and "main" in motivo


def test_aprobacion_pr_que_no_toca_la_carpeta_no_vale(raiz, monkeypatch):
    c = nuevo(raiz, "m", "c")
    _gh_falso(monkeypatch, archivos=[[{"filename": "cambios/002-m-otro/propuesta.md"}], [{"filename": "README.md"}]])
    ok, motivo, _ = cambio.aprobacion(7, raiz, c)
    assert not ok and "cambios/001-m-c/" in motivo


def test_aprobacion_exito_con_listas_paginadas(raiz, monkeypatch):
    c = nuevo(raiz, "m", "c")
    llamadas = _gh_falso(monkeypatch)
    ok, motivo, sha = cambio.aprobacion(7, raiz, c)
    assert ok, motivo
    assert sha == HEAD
    assert ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"] in llamadas
    assert any(f"repos/{REPO}/pulls/7/files" in cmd for cmd in llamadas)


def test_avanzar_aprobado_pasa_la_carpeta_y_anota_el_sha(raiz, monkeypatch):
    c = _listo_para_aprobar(raiz)
    llamadas = _gh_falso(monkeypatch)
    avanzar(c, "aprobado")
    assert leer_estado(c) == "aprobado"
    assert any(f"repos/{REPO}/pulls/7/files" in cmd for cmd in llamadas)
    historial = (c / "propuesta.md").read_text(encoding="utf-8").split("## Historial")[-1]
    linea = [l for l in historial.splitlines() if " aprobado " in l]
    assert len(linea) == 1 and HEAD in linea[0], historial


def test_avanzar_aprobado_rechaza_pr_ajeno(raiz, monkeypatch):
    c = _listo_para_aprobar(raiz)
    _gh_falso(monkeypatch, archivos=[[{"filename": "cambios/009-m-otro/bloque.qvs"}]])
    with pytest.raises(ValueError, match="aprobación"):
        avanzar(c, "aprobado")
    assert leer_estado(c) == "borrador"


def test_cli_aprobacion_con_cambio(raiz, monkeypatch, capsys):
    c = nuevo(raiz, "m", "c")
    llamadas = _gh_falso(monkeypatch)
    monkeypatch.chdir(raiz)
    assert cambio.main(["aprobacion", "7", "--cambio", str(c)]) == 0
    assert any(f"repos/{REPO}/pulls/7/files" in cmd for cmd in llamadas)
    _gh_falso(monkeypatch, archivos=[[{"filename": "README.md"}]])
    assert cambio.main(["aprobacion", "7", "--cambio", str(c)]) == 1


def test_cli_aprobacion_sin_cambio_igual_exige_pr_abierto(raiz, monkeypatch):
    monkeypatch.chdir(raiz)
    _gh_falso(monkeypatch)
    assert cambio.main(["aprobacion", "7"]) == 0
    _gh_falso(monkeypatch, pr={"state": "closed"})
    assert cambio.main(["aprobacion", "7"]) == 1


def test_local_aprobado_exige_confirmado_por(raiz):
    c = _listo_para_aprobar(raiz, modo="local", con_pr=False)
    with pytest.raises(ValueError, match="--confirmado-por"):
        avanzar(c, "aprobado")


def test_local_aprobado_no_consulta_github(raiz):
    c = _listo_para_aprobar(raiz, modo="local", con_pr=False)
    avanzar(c, "aprobado", confirmado_por="Ana", aprobacion_pr=lambda n: pytest.fail("consultó GitHub"))
    texto = (c / "propuesta.md").read_text(encoding="utf-8")
    assert "Estado: aprobado" in texto and texto.rstrip().endswith("aprobado (Ana)")
    assert " sobre " not in texto.rstrip().splitlines()[-1]


def test_local_no_pide_linea_pr(raiz):
    c = _listo_para_aprobar(raiz, modo="local", con_pr=False)
    assert not any("PR:" in f for f in faltantes(c, "aprobado"))
    assert faltantes(c, "aprobado") == []


def test_pr_sigue_pidiendo_linea_pr(raiz):
    c = _listo_para_aprobar(raiz, con_pr=False)
    assert any("PR:" in f for f in faltantes(c, "aprobado"))


def test_local_conserva_puerta_de_revision(raiz):
    c = _listo_para_aprobar(raiz, modo="local", con_pr=False)
    _sin_revision(c)
    _revision(c, "| 1 | Resuelve | **FALLA** | no cubre |", "NO APLICAR")
    assert any("FALLA" in f for f in faltantes(c, "aprobado"))
    with pytest.raises(ValueError, match="FALLA"):
        avanzar(c, "aprobado", confirmado_por="Ana")


def test_sin_marcador_falla_con_mensaje(raiz):
    c = _listo_para_aprobar(raiz)
    (raiz / ".qlik-agents-kit" / "config.json").unlink()
    msg = "No es una carpeta de trabajo de qlik-agents-kit: corre /qlik-agents-kit:iniciar."
    with pytest.raises(ValueError, match="corre /qlik-agents-kit:iniciar"):
        faltantes(c, "aprobado")
    with pytest.raises(ValueError) as e:
        avanzar(c, "aprobado", confirmado_por="Ana")
    assert str(e.value) == msg


def test_marcador_invalido_muestra_el_mensaje_de_config(raiz):
    c = _listo_para_aprobar(raiz)
    (raiz / ".qlik-agents-kit" / "config.json").write_text("{", encoding="utf-8")
    with pytest.raises(ValueError, match="no es un JSON válido"):
        faltantes(c, "aprobado")


def test_cli_aprobacion_en_modo_local_sale_con_1(raiz, monkeypatch, capsys):
    _marcar(raiz, "local")
    monkeypatch.chdir(raiz)
    monkeypatch.setattr(cambio, "aprobacion", lambda *a, **k: pytest.fail("consultó GitHub"))
    assert cambio.main(["aprobacion", "7"]) == 1
    assert "Esta carpeta está en modo local: el paso a aprobado lo confirma una persona con --confirmado-por."         in capsys.readouterr().err


def test_modo_explicito_desconocido_falla(raiz):
    carpeta = nuevo(raiz, "m", "x")
    with pytest.raises(ValueError, match="otro"):
        faltantes(carpeta, "aprobado", modo="otro")
    with pytest.raises(ValueError, match="otro"):
        avanzar(carpeta, "aprobado", modo="otro")
    assert cambio._modo(carpeta, "local") == "local" and cambio._modo(carpeta, None) == "pr"
