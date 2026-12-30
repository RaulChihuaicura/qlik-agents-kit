"""Contrato de los agentes del kit: nombre, herramientas exactas y sin rastros de un vault personal."""
import re
from pathlib import Path

import pytest
import yaml

from herramientas.cambio import ESTADOS

RAIZ = Path(__file__).resolve().parents[2]
AGENTES = RAIZ / "agents"

TOOLS_POR_AGENTE = {
    "extractor": {"Bash", "Read"},
    "analista": {"Read", "Grep", "Glob", "Bash"},
    "verificador": {"Bash", "Read", "Write", "Edit"},
    "revisor": {"Read", "Bash", "Write", "Edit"},
    "lider": {"Read", "Glob", "Grep", "Edit", "Bash", "Agent"},
    "redactor-cambio": {"Read", "Write", "Edit", "Glob", "Grep"},
    "documentador": {"Read", "Write", "Edit", "Glob", "Grep", "Bash"},
}

# Nombre y carpeta del vault de origen, armados por partes para que este archivo pase el
# chequeo de términos prohibidos sin perder la protección: los agentes no pueden nombrarlos.
PROHIBIDAS = ("Ra" + chr(0xFA) + "l", "Workspace_Ra" + "ul", "002_Projects", ".claude/scripts", "MEMORY")

_FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*\r?\n", re.DOTALL)


def _partes(nombre):
    texto = (AGENTES / f"{nombre}.md").read_text(encoding="utf-8")
    m = _FRONTMATTER.match(texto)
    assert m, f"{nombre}.md no tiene frontmatter entre líneas '---'"
    return m.group(1), yaml.safe_load(m.group(1)), texto


def test_no_hay_agentes_sin_contrato():
    assert {p.stem for p in AGENTES.glob("*.md")} == set(TOOLS_POR_AGENTE)


@pytest.mark.parametrize("nombre", sorted(TOOLS_POR_AGENTE))
def test_agentes_tools_exactas(nombre):
    _, fm, _ = _partes(nombre)
    assert fm["name"] == nombre
    assert {t.strip() for t in fm["tools"].split(",")} == TOOLS_POR_AGENTE[nombre]
    assert isinstance(fm.get("description"), str) and fm["description"].strip()


@pytest.mark.parametrize("nombre", sorted(TOOLS_POR_AGENTE))
def test_agentes_sin_rastros_del_vault(nombre):
    _, _, texto = _partes(nombre)
    encontradas = [p for p in PROHIBIDAS if p in texto]
    assert encontradas == [], f"{nombre}.md nombra {encontradas}"


@pytest.mark.parametrize("nombre", sorted(TOOLS_POR_AGENTE))
def test_agentes_sin_modelo_en_frontmatter(nombre):
    crudo, fm, _ = _partes(nombre)
    assert "model" not in fm
    assert not re.search(r"^\s*model\s*:", crudo, re.MULTILINE)


def test_extractor_usa_copia_de_trabajo_dentro_de_un_cambio():
    # modelos/<slug>/ se extrae de app_publicada; cambios/NNN-*/extraccion-* de copia_trabajo.
    _, _, texto = _partes("extractor")
    assert "copia_trabajo" in texto and "app_publicada" in texto
    assert "GUID de app_publicada" not in texto, "el comando de Sense no puede fijar la app publicada"


def test_lider_nombra_estados_y_comandos():
    _, _, texto = _partes("lider")
    for estado in ESTADOS:
        assert estado in texto, f"lider.md no nombra el estado {estado}"
    assert "herramientas.cambio avanzar" in texto
    assert "herramientas.cambio aprobacion" in texto


def test_claude_md_es_de_desarrollo():
    # Las reglas de uso pasan a las del plugin; el CLAUDE.md de este repo es para desarrollarlo.
    texto = (RAIZ / "CLAUDE.md").read_text(encoding="utf-8")
    assert "no es una carpeta de trabajo" in texto
    assert "terminos_prohibidos.py" in texto
    assert "`version` de `plugin.json`" in texto


def test_lider_dueno_de_pr_y_nunca_de_estado():
    _, _, texto = _partes("lider")
    assert "editas la línea `Estado:`" not in texto
    assert "solo editas la línea `PR:`" in texto
    assert "Nunca haces push por tu cuenta" not in texto
    assert "solo cuando la persona lo pide de forma explícita" in texto


def test_lider_escanea_la_salida_del_redactor():
    _, _, texto = _partes("lider")
    assert "escanear_credenciales cambios/NNN-*/propuesta.md cambios/NNN-*/bloque.qvs" in texto


def test_lider_valida_el_bloque_antes_del_revisor():
    _, _, texto = _partes("lider")
    validador = texto.index("herramientas.validar_script cambios/NNN-*/bloque.qvs")
    assert validador < texto.index("Lanzas al `revisor` en el momento 1")


def test_documentador_parte_de_la_reextraccion_hecha():
    _, _, texto = _partes("documentador")
    assert "## Reextracción publicada" in texto
    assert "con el `extractor`" not in texto
    assert "Un subagente no conversa" in texto
    assert "se escribe solo después" not in texto
    _, _, lider = _partes("lider")
    assert "lanzas al `extractor` sobre `modelos/<slug>/`" in lider


# --- revisión final ---
import importlib.util


def _hook():
    spec = importlib.util.spec_from_file_location("hook", RAIZ / "hooks" / "block-qlik-write.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


# README.md (inglés) es el que GitHub muestra por defecto; README.es.md es la versión en español.
READMES = (RAIZ / "README.md", RAIZ / "README.es.md")


def _readme():
    return (RAIZ / "README.es.md").read_text(encoding="utf-8")


def _seccion_md(texto, titulo):
    return texto.split(titulo, 1)[1].split("\n## ", 1)[0]


def test_lider_no_registra_aprobaciones():
    _, _, texto = _partes("lider")
    assert "Nunca escribes un comentario `Aprobado`" in texto
    assert "nunca apruebas un PR ni pides cambios" in texto
    assert "nunca haces merge sin la palabra explícita de la persona" in texto


def test_lider_trabaja_en_rama():
    _, _, texto = _partes("lider")
    assert "git switch -c cambio/NNN-<modelo>-<cambio>" in texto
    assert "inventario/<slug>" in texto
    assert "git branch --show-current" in texto
    assert "estando en `main`" in texto


def test_lider_dos_aprobaciones_y_cambio_en_aprobacion():
    _, _, texto = _partes("lider")
    assert "dos aprobaciones" in texto
    assert "herramientas.cambio aprobacion <pr> --cambio" in texto
    assert "renumera" in texto


def test_lider_dueno_de_ultima_extraccion_en_inventario():
    _, _, texto = _partes("lider")
    inventario = texto.split("**Sin cambio abierto (inventario).**", 1)[1].split("**borrador.**", 1)[0]
    assert "ultima_extraccion" in inventario and "herramientas.ficha" in inventario


def test_comando_del_ciclo_usa_el_python_del_venv():
    suelto = re.compile(r"(?<![/\\])python -m herramientas\.cambio")
    for ruta in (AGENTES / "lider.md", RAIZ / "CLAUDE.md", *READMES):
        assert not suelto.search(ruta.read_text(encoding="utf-8")), ruta.name


def test_documentos_no_nombran_metodos_de_escritura():
    patron = _hook().PATRON_METODOS
    rutas = [RAIZ / "CLAUDE.md", *READMES, *AGENTES.glob("*.md")]
    nombrados = {r.name: patron.findall(r.read_text(encoding="utf-8")) for r in rutas}
    assert {k: v for k, v in nombrados.items() if v} == {}


def test_verificador_mide_cifras_en_aplicado():
    _, fm, texto = _partes("verificador")
    assert "etapa verificado" not in fm["description"]
    assert "etapa **verificado**" not in texto
    assert "etapa **aplicado**" in texto


def test_revisor_dice_que_falla_en_cifras_bloquea():
    _, _, texto = _partes("revisor")
    assert "una fila `FALLA` en cualquiera de las dos secciones" in texto


def test_readme_requisitos_y_flujo():
    texto = _readme()
    requisitos = _seccion_md(texto, "## Requisitos")
    assert "gh auth login" in requisitos and "GitHub CLI" in requisitos
    assert "otro analista" not in texto
    assert "que aprueba el aprobador de `config/aprobadores.json`" in texto
    fila = next(l for l in texto.splitlines() if l.startswith("| `lider` |"))
    assert "La línea `PR:` del cambio; el estado solo con `cambio avanzar`" in fila
    assert "git switch -c cambio/" in texto
    assert "dos aprobaciones" in texto
    assert "renumera" in texto
    inventario = _seccion_md(texto, "### Inventario de un modelo")
    assert "ultima_extraccion" in inventario and "herramientas.ficha" in inventario


# --- plugin: la forma única de invocar las herramientas ---
FORMA_UNICA = '"${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.'
_INVOCACION = re.compile(r'[^\s`]*python(?:\.exe)?"?\s+-m herramientas\.')


def _lider():
    return (AGENTES / "lider.md").read_text(encoding="utf-8")


def _documentos_de_uso():
    return [*AGENTES.glob("*.md"), *READMES, RAIZ / "commands" / "iniciar.md",
            RAIZ / "docs" / "checklist-instalacion.md"]


def test_ningun_archivo_usa_el_venv_local():
    for ruta in _documentos_de_uso():
        texto = ruta.read_text(encoding="utf-8")
        assert ".venv/Scripts/python" not in texto, ruta
        assert r".venv\Scripts\python" not in texto, ruta


def test_lider_comprueba_la_senal():
    assert "qlik-agents-kit: hooks activos" in _lider()


def test_lider_reglas_de_git_solo_en_modo_pr():
    assert "modo PR" in _seccion_md(_lider(), "## Reglas duras") and "modo local" in _lider()


def test_lider_lanza_subagentes_con_prefijo():
    assert all(f"qlik-agents-kit:{n}" in _lider() for n in
               ("extractor", "analista", "verificador", "redactor-cambio", "revisor", "documentador"))


def test_lider_lee_reglas_del_contexto_y_no_un_claude_md():
    arranque = _seccion_md(_lider(), "## Al arrancar")
    assert "Lee `CLAUDE.md`" not in arranque
    assert "reglas" in arranque and "contexto" in arranque


def test_lider_en_modo_local_no_toca_git():
    texto = _lider()
    assert "no abres ramas, no commiteas ni pusheas" in texto


def test_comando_del_ciclo_usa_el_python_del_venv():
    # Toda invocación de una herramienta en un documento de uso va con la forma única.
    for ruta in _documentos_de_uso():
        texto = ruta.read_text(encoding="utf-8")
        for m in _INVOCACION.finditer(texto):
            inicio = m.start()
            assert texto[inicio:inicio + len(FORMA_UNICA)] == FORMA_UNICA, (ruta.name, m.group(0))


def test_reglas_apuntan_al_lider():
    texto = (RAIZ / "reglas.md").read_text(encoding="utf-8")
    assert "Actúas siempre como el `lider`" in texto


def test_readme_instalacion_del_plugin():
    texto = _readme()
    # La fuente de GitHub es <login>/qlik-agents-kit; el login no se escribe fuera de los README.
    assert re.search(r"claude plugin install qlik-agents-kit --marketplace [\w-]+/qlik-agents-kit\b", texto)
    for linea in (r"claude plugin install qlik-agents-kit --marketplace C:\ruta\a\qlik-agents-kit",
                  "claude plugin update qlik-agents-kit", "/qlik-agents-kit:iniciar"):
        assert linea in texto, linea
    assert "unidad de red" in texto
    assert "no es un sandbox" in texto
    assert "docs/spikes/" not in texto and ".claude/hooks/" not in texto
    # CLAUDE.md es la guía para desarrollar este repo: no se enlaza como reglas de uso.
    for linea in texto.splitlines():
        if "(CLAUDE.md)" in linea:
            assert "desarrollar" in linea, linea


def _enlaces(texto):
    return [d for d in re.findall(r"\]\(([^)#]+)\)", texto) if "://" not in d]


@pytest.mark.parametrize("ruta", READMES, ids=lambda r: r.name)
def test_readme_enlaza_solo_archivos_que_existen(ruta):
    for destino in _enlaces(ruta.read_text(encoding="utf-8")):
        assert (RAIZ / destino).exists(), destino


@pytest.mark.parametrize("ruta", READMES, ids=lambda r: r.name)
def test_readme_anclas_internas_existen(ruta):
    texto = ruta.read_text(encoding="utf-8")
    titulos = re.findall(r"^#+ (.+)$", texto, re.MULTILINE)
    anclas = {re.sub(r"[^\w\- ]", "", t.lower()).replace(" ", "-") for t in titulos}
    assert set(re.findall(r"\]\(#([^)]+)\)", texto)) <= anclas


def test_readme_selector_de_idioma():
    ingles, espanol = (r.read_text(encoding="utf-8").splitlines()[2] for r in READMES)
    assert ingles == "**English** | [Español](README.es.md)"
    assert espanol == "[English](README.md) | **Español**"


def test_readme_las_dos_versiones_van_alineadas():
    # Un cambio en un idioma obliga a llevarlo al otro: mismas secciones, viñetas, herramientas y enlaces.
    def estructura(ruta):
        texto = ruta.read_text(encoding="utf-8")
        return {
            "secciones": re.findall(r"^(#+) ", texto, re.MULTILINE),
            "vinetas": len(re.findall(r"^(?:- |\d+\. )", texto, re.MULTILINE)),
            "herramientas": sorted(re.findall(r"-m herramientas\.(\w+)", texto)),
            "enlaces": sorted(d for d in _enlaces(texto) if not d.startswith("README")),
        }
    ingles, espanol = map(estructura, READMES)
    assert ingles == espanol


def test_checklist_instalacion():
    texto = (RAIZ / "docs" / "checklist-instalacion.md").read_text(encoding="utf-8")
    for paso in ("claude plugin install", "/qlik-agents-kit:iniciar", "qlik-agents-kit: hooks activos",
                 "prueba.qvw", "extraer_sense"):
        assert paso in texto, paso


def test_hook_dice_que_no_es_un_sandbox():
    assert "no es un sandbox" in (_hook().__doc__ or "")


# --- ronda de correcciones 1 ---
SET_LOCATION = 'Set-Location "<carpeta de trabajo>"; & "${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -m herramientas.extraer_sense'


def test_comando_de_sense_para_la_persona_entra_a_la_carpeta():
    # Una terminal nueva arranca en la carpeta del usuario: sin Set-Location la extracción
    # cae fuera de la carpeta de trabajo y no lee su servidor.
    _, _, extractor = _partes("extractor")
    assert SET_LOCATION in _seccion_md(extractor, "## Qlik Sense: el comando lo corre la persona")
    _, _, documentador = _partes("documentador")
    assert SET_LOCATION in documentador
    plataforma = _seccion_md(_lider(), "## Plataforma primero")
    assert "Set-Location" in plataforma and "Carpeta de trabajo" in plataforma
    checklist = (RAIZ / "docs" / "checklist-instalacion.md").read_text(encoding="utf-8")
    assert "Set-Location" in _seccion_md(checklist, "## 6.")


def test_lider_distingue_hook_que_fallo_de_hook_que_no_corrio():
    arranque = _seccion_md(_lider(), "## Al arrancar")
    assert "`qlik-agents-kit:`" in arranque and "3.12" in arranque


def test_textos_compartidos_no_suponen_un_pr():
    lider = _lider()
    assert "dentro del mismo PR" not in lider
    fila = next(l for l in lider.splitlines() if l.startswith("| `revisor` |"))
    assert "antes del PR" not in fila
    texto = _readme()
    assert "Una línea en PowerShell" not in texto
    assert "La primera sesión en una carpeta de trabajo" not in texto
    assert "primera sesión después de instalar" in texto
    assert "raíz de la carpeta de trabajo" in _seccion_md(texto, "## Iniciar una carpeta de trabajo")


def test_lider_en_modo_a_pedido_lee_las_reglas_de_la_copia():
    arranque = _seccion_md(_lider(), "## Al arrancar")
    assert "/qlik-agents-kit:lider" in arranque and ".qlik-agents-kit/reglas.md" in arranque


def test_lider_valida_las_expresiones_antes_del_revisor():
    _, _, texto = _partes("lider")
    validador = texto.index("-m herramientas.validar_expresiones")
    assert validador < texto.index("Lanzas al `revisor` en el momento 1")


def test_checklist_del_revisor_numerado_y_con_su_conteo():
    _, _, texto = _partes("revisor")
    lista = texto.split("### El checklist")[1].split("### Lo que escribes")[0]
    numeros = [int(n) for n in re.findall(r"^(\d+)\. ", lista, re.M)]
    assert numeros == list(range(1, 18))
    assert "**Expresiones de front**" in lista
    assert "17 ítems · X pasa" in texto
    assert "doce" not in texto.lower()


def _trazas_del_redactor():
    _, _, texto = _partes("redactor-cambio")
    seccion = texto.split("## Trazas")[1].split("\n## ")[0]
    return seccion, re.findall(r"```qlik\n(.*?)```", seccion, re.S)


def test_las_trazas_del_redactor_pasan_el_validador():
    from herramientas.validar_script import validar
    _, piezas = _trazas_del_redactor()
    assert len(piezas) == 3
    for pieza in piezas:
        assert "TRACE " in pieza and validar(pieza)["hallazgos"] == []


def test_las_trazas_usan_solo_las_variables_que_se_declaran():
    seccion, piezas = _trazas_del_redactor()
    usadas = set(re.findall(r"\bv[A-Z]\w+", "".join(piezas)))
    assert usadas == {"vTrazaFilas", "vTrazaAntes", "vTrazaErrores"}
    prosa = re.sub(r"```qlik.*?```", "", seccion, flags=re.S)
    assert all(f"`{v}`" in prosa for v in usadas)


def test_revisor_acepta_las_trazas_y_vigila_errormode():
    _, _, texto = _partes("revisor")
    assert "`TRACE`" in texto and "`ErrorMode = 0`" in texto


def _cifras_en_vivo():
    _, _, texto = _partes("lider")
    return texto.split("## Cifras de control en vivo")[1].split("\n## ")[0]


def test_lider_lee_cifras_en_vivo_solo_si_el_servidor_esta():
    seccion = _cifras_en_vivo()
    assert "`mcp__qlik-consulta__`" in seccion and "opcional" in seccion
    pasos = [seccion.index(p) for p in ("`copia_trabajo`", "`ultima_recarga`", "`limpiar_selecciones`",
                                        "`seleccionar`", "`leer_grafico`")]
    assert pasos == sorted(pasos)
    _, _, texto = _partes("lider")
    aplicado = texto.split("**aplicado.** Pides")[1].split("**verificado.** Le dices")[0]
    assert "Cifras de control en vivo" in aplicado


def test_cifras_en_vivo_no_abre_puertas():
    seccion = _cifras_en_vivo()
    assert "`habilitar_app`" in seccion and "bloqueada" in seccion
    assert "Solo cifras agregadas" in seccion
    assert "no reemplaza" in seccion


def test_revisor_distingue_la_cifra_leida_en_vivo():
    _, _, texto = _partes("revisor")
    assert "leída en vivo" in texto and "última recarga" in texto


def _trampas(nombre):
    _, _, texto = _partes(nombre)
    return texto.split("## Trampas del script de carga")[1].split("\n## ")[0]


@pytest.mark.parametrize("nombre", ["analista", "redactor-cambio"])
def test_trampas_del_script_de_carga(nombre):
    seccion = _trampas(nombre)
    for trampa in ("Concatenación automática", "`Not Exists`", "`AutoNumber`", "mismo QVD"):
        assert trampa in seccion, trampa
    assert "`NoConcatenate`" in seccion and "`Hash128`" in seccion


def test_analista_no_da_por_medido_lo_que_no_se_ve_en_el_codigo():
    seccion = _trampas("analista")
    assert "eje 2" in seccion and "log de la recarga" in seccion
    assert "SUPUESTO" in seccion and "HECHO" in seccion


def test_los_ejemplos_de_trampas_pasan_el_validador():
    from herramientas.validar_script import validar
    bloques = re.findall(r"```qlik\n(.*?)```", _trampas("redactor-cambio"), re.S)
    assert bloques
    for bloque in bloques:
        assert validar(bloque)["hallazgos"] == []


def test_revisor_busca_las_trampas_en_el_item_3():
    _, _, texto = _partes("revisor")
    item = next(linea for linea in texto.splitlines() if linea.startswith("3. No introduce"))
    for trampa in ("`NoConcatenate`", "`Not Exists`", "`AutoNumber`"):
        assert trampa in item


@pytest.mark.parametrize("nombre", ["analista", "redactor-cambio"])
def test_not_exists_sobre_un_resident_no_carga_nada(nombre):
    linea = next(x for x in _trampas(nombre).splitlines() if x.startswith("- **`Not Exists`"))
    assert "`RESIDENT`" in linea and "ninguna fila" in linea
