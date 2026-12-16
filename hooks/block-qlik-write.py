#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Hook PreToolUse del plugin qlik-agents-kit: solo lectura sobre Qlik.

El plugin se instala por usuario, asi que el hook corre en todos sus proyectos.
Por eso actua en dos partes.

Siempre, en cualquier carpeta:
- Write/Edit/MultiEdit/NotebookEdit sobre aplicaciones Qlik (.qvf / .qvw).
- Bash o PowerShell que escriba, borre, mueva o copie una .qvw / .qvf (el verbo
  y la ruta en el mismo segmento o en una cadena de tuberias, o una redireccion
  cuyo destino es una ruta Qlik). Fuera de una carpeta de trabajo, un verbo
  dentro de un texto entre comillas no cuenta; dentro, cuenta en todo el segmento,
  salvo cuando el segmento es un Python que corre una herramienta del kit
  (python -m herramientas.<modulo>) y no trae &, $( ni backtick, que recibe el
  trato de fuera.

Solo dentro de una carpeta de trabajo (la que tiene .qlik-agents-kit/config.json,
buscado hacia arriba desde el cwd del evento, desde CLAUDE_PROJECT_DIR y, en
herramientas de escritura, desde la carpeta del archivo destino):
- Contenido (content / new_string / new_source) que nombre un metodo de escritura de la API
  de Qlik, como palabra completa. Las dos rutas de excepcion son este hook y
  su test, que necesitan nombrarlos.
- Bash o PowerShell que nombre un metodo de escritura de la API de Qlik.
- Bash o PowerShell con un comando gh que registre una aprobacion: 'Aprobado',
  'pr review', '--approve', o un gh api que escriba (POST, PATCH, PUT o campos)
  en /comments o /reviews. La aprobacion la registra a mano el aprobador.

Que no cubre: el hook es una lista de verbos y de metodos prohibidos, no es un sandbox.
Un interprete que borra o escribe por su cuenta (por ejemplo, python -c con os.remove
sobre una .qvw) no nombra ningun verbo de la lista y pasa. La garantia real es otra:
las escrituras en Qlik las hace una persona a mano, y el codigo del kit solo lee.

Solo usa la biblioteca estandar: no importa nada del kit.

Contrato de hook (Claude Code):
- Lee el evento como JSON en UTF-8 por stdin.
- Para bloquear: exit code 2 + motivo por stderr (UTF-8).
- Para permitir: exit code 0 sin salida.
"""

import json
import os
import re
import sys

BLOCKED_EXT = {".qvf", ".qvw"}

WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}

METODOS_ESCRITURA = {
    "SetScript", "DoSave", "DoReload", "DoReloadEx", "Publish",
    "UnPublish", "ReplaceApp", "SetProperties", "ApplyPatches",
}

PATRON_METODOS = re.compile(r"\b(" + "|".join(sorted(METODOS_ESCRITURA)) + r")\b")

VERBOS_ESCRITURA = {
    "rm", "del", "Remove-Item", "mv", "move", "Move-Item", "cp", "copy", "Copy-Item",
    "ren", "Rename-Item", "Set-Content", "Add-Content", "Out-File", "tee",
}

PATRON_VERBOS = re.compile(
    r"(?<![\w.-])(" + "|".join(sorted(VERBOS_ESCRITURA)) + r")(?![\w.-])", re.IGNORECASE
)
# Una ruta .qvw / .qvf (o un glob .qv? / .qv*), con o sin comillas, coma, parentesis o llaves
# alrededor (a.qvw.txt no cuenta).
SUFIJO_QLIK = r"\.qv(?:[wf]|[?*])(?![\w.-])"
PATRON_RUTA_QLIK = re.compile(SUFIJO_QLIK, re.IGNORECASE)
# Una redireccion solo cuenta si su DESTINO (lo que sigue a > o >>) es una ruta Qlik.
PATRON_REDIR_QLIK = re.compile(r">>?\s*(?:\"[^\"]*|'[^']*|[^\s\"'<>|;&]*)" + SUFIJO_QLIK, re.IGNORECASE)
PATRON_SEGMENTOS = re.compile(r";|&&|\|\||\||\r?\n")
PATRON_COMILLAS = re.compile(r"\"[^\"]*\"|'[^']*'")
# Un segmento que lanza otro interprete con un comando entre comillas.
PATRON_LANZADOR = re.compile(
    r"(?<![\w.-])(?:ba|z)?sh(?:\.exe)?\s+-\w*c|(?<![\w.-])cmd(?:\.exe)?\s+/[ck]"
    r"|(?<![\w.-])(?:powershell|pwsh)(?:\.exe)?\b|(?<![\w.-])eval\b",
    re.IGNORECASE,
)
# Un texto entre comillas que empieza con un verbo de escritura es un comando.
PATRON_VERBO_INICIAL = re.compile(
    r"\s*(?:" + "|".join(sorted(VERBOS_ESCRITURA)) + r")(?![\w.-])", re.IGNORECASE
)
# Un segmento que corre una herramienta del kit: empieza con un Python (cualquier ruta que
# termine en python, python.exe o python3, con o sin comillas, con o sin el & de PowerShell)
# seguido de -m herramientas.<modulo>.
PATRON_PYTHON_HERRAMIENTAS = re.compile(
    r"\s*(?:&\s*)?"
    r"(?:\"(?:[^\"$`&]*[\\/])?python3?(?:\.exe)?\"|'(?:[^'$`&]*[\\/])?python3?(?:\.exe)?'"
    r"|(?:[^\s\"'$`&]*[\\/])?python3?(?:\.exe)?)"
    r"\s+-m\s+herramientas\.[\w.]*",
    re.IGNORECASE,
)
# Lo que en el resto del segmento puede ejecutar otro comando aun entre comillas: un & simple
# (cmd y PowerShell), la sustitucion $( de Bash y PowerShell, y el backtick de Bash.
PATRON_EJECUCION_ESCONDIDA = re.compile(r"&|\$\(|`")


def _es_herramienta_del_kit(seg: str) -> bool:
    """Si el segmento solo corre una herramienta del kit: empieza con el prefijo y el resto
    no trae &, $( ni backtick, dentro ni fuera de comillas."""
    m = PATRON_PYTHON_HERRAMIENTAS.match(seg)
    return bool(m) and not PATRON_EJECUCION_ESCONDIDA.search(seg[m.end():])
HERRAMIENTAS_COMANDO = {"Bash", "PowerShell"}

# Aprobaciones en GitHub: ningun agente las registra, ni con gh pr ni con gh api.
PATRON_GH = re.compile(r"(?<![\w.-])gh(?:\.exe)?(?![\w.-])", re.IGNORECASE)
PATRON_GH_APROBACION = re.compile(r"Aprobado|\bpr\s+review\b|--approve\b")
PATRON_GH_DESTINO = re.compile(r"/(?:comments|reviews)(?![\w-])")
PATRON_GH_METODO = re.compile(r"(?:-X|--method)(?:\s+|=)?[\"']?(?:POST|PATCH|PUT)\b", re.IGNORECASE)
# gh api con campos (-f, -F, --field, --raw-field, --input) manda POST aunque no lo diga.
PATRON_GH_CAMPOS = re.compile(r"(?<!\S)(?:-f|-F|--field|--raw-field|--input)(?=\s|=|$)")
PATRON_GH_GET = re.compile(r"(?:-X|--method)(?:\s+|=)?[\"']?GET\b", re.IGNORECASE)

RUTAS_EXCEPCION = ("hooks/block-qlik-write.py", "herramientas/tests/test_hooks.py")

# El marcador de una carpeta de trabajo (el mismo de herramientas/config_kit.py).
MARCADOR = os.path.join(".qlik-agents-kit", "config.json")


def _es_excepcion(path: str) -> bool:
    norm = path.replace("\\", "/")
    return any(norm == r or norm.endswith("/" + r) for r in RUTAS_EXCEPCION)


def _ruta_destino(ti: dict) -> str:
    ruta = ti.get("file_path") or ti.get("notebook_path") or ""
    return ruta if isinstance(ruta, str) else ""


def _tiene_marcador(desde: str, es_archivo: bool = False) -> bool:
    """Si alguna carpeta, desde `desde` hacia arriba, tiene el marcador como archivo.

    Normaliza con realpath: Claude Code entrega rutas con barras invertidas, con
    barras normales o con nombres cortos 8.3. Si `desde` es un archivo (o el
    destino de una escritura, que puede no existir aun), parte de su carpeta.
    """
    try:
        carpeta = os.path.realpath(desde)
        if es_archivo or os.path.isfile(carpeta):
            carpeta = os.path.dirname(carpeta)
        while True:
            if os.path.isfile(os.path.join(carpeta, MARCADOR)):
                return True
            padre = os.path.dirname(carpeta)
            if padre == carpeta:
                return False
            carpeta = padre
    except (OSError, ValueError):
        return False


def dentro_de_trabajo(evento: dict) -> bool:
    """Si el evento ocurre dentro de una carpeta de trabajo del kit.

    Busca el marcador hacia arriba desde el cwd del evento, desde
    CLAUDE_PROJECT_DIR y, en herramientas de escritura, desde la carpeta del
    archivo destino (una ruta relativa se toma desde el cwd del evento).
    """
    cwd = evento.get("cwd")
    cwd = cwd if isinstance(cwd, str) and cwd else ""
    if cwd and _tiene_marcador(cwd):
        return True
    proyecto = os.environ.get("CLAUDE_PROJECT_DIR", "")
    if proyecto and _tiene_marcador(proyecto):
        return True
    if evento.get("tool_name") in WRITE_TOOLS:
        ti = evento.get("tool_input")
        ruta = _ruta_destino(ti) if isinstance(ti, dict) else ""
        if ruta:
            if cwd and not os.path.isabs(ruta):
                ruta = os.path.join(cwd, ruta)
            if _tiene_marcador(ruta, es_archivo=True):
                return True
    return False


def _textos(ti: dict):
    for clave in ("content", "new_string", "new_source"):
        valor = ti.get(clave)
        if isinstance(valor, str):
            yield valor
    for edit in ti.get("edits") or []:
        if isinstance(edit, dict) and isinstance(edit.get("new_string"), str):
            yield edit["new_string"]


def _cortar(comando: str):
    """Segmentos y, por cada uno, si lo une al anterior una tuberia (|)."""
    salida, pos, tuberia = [], 0, False
    for m in PATRON_SEGMENTOS.finditer(comando):
        seg = comando[pos:m.start()].strip()
        if seg:
            salida.append((seg, tuberia))
        pos, tuberia = m.end(), m.group(0) == "|"
    seg = comando[pos:].strip()
    if seg:
        salida.append((seg, tuberia))
    return salida


def segmentos(comando: str) -> list[str]:
    """Corta un comando en ;, &&, ||, | y salto de linea."""
    return [seg for seg, _ in _cortar(comando)]


def _bloqueo_app(seg: str):
    return [
        "BLOQUEADO por hook: este kit es de solo lectura sobre Qlik.",
        f"Segmento: {seg}",
        "El comando escribe, borra, mueve o copia una aplicacion Qlik (.qvf / .qvw).",
        "Entrega el cambio en la respuesta; aplicarlo en la app es trabajo manual.",
    ]


def _registra_aprobacion(seg: str) -> bool:
    """Un segmento gh que aprueba, revisa o escribe un comentario o una revision en un PR."""
    if not PATRON_GH.search(seg):
        return False
    if PATRON_GH_APROBACION.search(seg):
        return True
    if PATRON_GH_DESTINO.search(seg):
        if PATRON_GH_METODO.search(seg):
            return True
        if PATRON_GH_CAMPOS.search(seg) and not PATRON_GH_GET.search(seg):
            return True
    return False


def _sin_comillas(seg: str) -> str:
    """El segmento con el contenido de cada texto entre comillas (cerradas) en blanco.

    No blanquea nada si el segmento lanza otro interprete (bash -c, cmd /c,
    powershell, eval): ahi el texto entre comillas es un comando. Tampoco
    blanquea un texto entre comillas cuya primera palabra es un verbo de
    escritura (Invoke-Expression "Remove-Item a.qvw").
    """
    if PATRON_LANZADOR.search(seg):
        return seg

    def blanquear(m):
        texto = m.group(0)
        if PATRON_VERBO_INICIAL.match(texto[1:-1]):
            return texto
        return texto[0] + " " * (len(texto) - 2) + texto[-1]

    return PATRON_COMILLAS.sub(blanquear, seg)


def _motivo_bash(comando: str, dentro: bool = True):
    """Motivo de bloqueo de un comando Bash o PowerShell, o None si pasa.

    Escribir sobre una app Qlik se bloquea siempre; los metodos de escritura y
    las aprobaciones con gh, solo si `dentro` (carpeta de trabajo).
    """
    cadena = []  # segmentos conectados por tuberia, hasta el actual
    for seg, tuberia in _cortar(comando):
        cadena = cadena + [seg] if tuberia else [seg]
        if dentro and _registra_aprobacion(seg):
            return [
                "BLOQUEADO por hook: el comando registraria una aprobacion o una revision en GitHub.",
                f"Segmento: {seg}",
                "La aprobacion de un PR la registra a mano el aprobador en GitHub (review o comentario 'Aprobado <sha>').",
                "Ningun agente comenta 'Aprobado', aprueba, pide cambios ni escribe comentarios o revisiones con gh.",
            ]
        m = PATRON_METODOS.search(seg) if dentro else None
        if m:
            return [
                "BLOQUEADO por hook: el comando nombra un metodo de escritura de Qlik.",
                f"Metodo: {m.group(1)}",
                "El kit solo lee: ningun metodo de escritura de la API de Qlik se ejecuta desde aqui.",
            ]
        if PATRON_REDIR_QLIK.search(seg):
            return _bloqueo_app(seg)
        # Fuera de una carpeta de trabajo el verbo no cuenta entre comillas: "del" es
        # tambien una palabra en espanol ("Tablero del Comercial.qvw"). Dentro se
        # busca en todo el segmento, salvo en un Python que corre una herramienta del
        # kit (-m herramientas.), que recibe el trato de fuera. La ruta Qlik se busca
        # siempre en el segmento entero.
        estricto = dentro and not _es_herramienta_del_kit(seg)
        if PATRON_VERBOS.search(seg if estricto else _sin_comillas(seg)):
            # el verbo y la ruta, en el mismo segmento o en uno conectado por tuberia
            if any(PATRON_RUTA_QLIK.search(c) for c in cadena):
                return _bloqueo_app(" | ".join(cadena))
    return None


def _bloquear(lineas):
    # En UTF-8 y por el buffer: con la consola en cp1252, una ruta no ASCII
    # romperia el print o llegaria ilegible.
    sys.stderr.buffer.write(("\n".join(lineas) + "\n").encode("utf-8", "backslashreplace"))
    sys.stderr.flush()
    sys.exit(2)


PATRON_APP_EN_EVENTO = re.compile(r"\.qv[wf]\b", re.IGNORECASE)


def main():
    # Claude Code manda el evento en UTF-8; leerlo con la codificacion de la
    # consola (cp1252) deformaria una ruta con tildes y el marcador no se
    # encontraria.
    try:
        crudo = sys.stdin.buffer.read().decode("utf-8-sig", "replace")
    except Exception:
        sys.exit(0)
    try:
        _evaluar(crudo)
    except Exception:
        # Una caida imprevista: fuera de una carpeta de trabajo, hooks.json deja pasar
        # cualquier codigo distinto de 2, asi que si el evento nombra una app Qlik se
        # bloquea aqui. Si no la nombra, sale con 1 como cualquier caida.
        import traceback
        if PATRON_APP_EN_EVENTO.search(crudo):
            _bloquear([
                "BLOQUEADO por hook: el hook de solo lectura fallo y el evento nombra una aplicacion Qlik (.qvf / .qvw).",
                f"Error: {traceback.format_exc(limit=1).strip().splitlines()[-1]}",
                "Por seguridad no se deja pasar. Entrega el cambio en la respuesta.",
            ])
        sys.stderr.buffer.write(traceback.format_exc().encode("utf-8", "backslashreplace"))
        sys.stderr.flush()
        sys.exit(1)


def _evaluar(crudo: str):
    try:
        event = json.loads(crudo)
    except Exception:
        sys.exit(0)

    if not isinstance(event, dict):
        sys.exit(0)
    tool = event.get("tool_name", "")
    ti = event.get("tool_input") or {}
    if not isinstance(ti, dict):
        ti = {}
    if tool in HERRAMIENTAS_COMANDO:
        comando = ti.get("command")
        motivo = _motivo_bash(comando, dentro_de_trabajo(event)) if isinstance(comando, str) else None
        if motivo:
            _bloquear(motivo)
        sys.exit(0)
    if tool not in WRITE_TOOLS:
        sys.exit(0)

    path = _ruta_destino(ti)

    ext = os.path.splitext(path)[1].lower()
    if ext in BLOCKED_EXT:
        _bloquear([
            "BLOQUEADO por hook: este kit es de solo lectura sobre Qlik.",
            f"Archivo destino: {path}",
            f"Extension protegida: {ext}",
            "Entrega el codigo corregido en la respuesta; aplicar el cambio en la app es trabajo manual.",
        ])

    if path and _es_excepcion(path):
        sys.exit(0)

    for texto in _textos(ti):
        m = PATRON_METODOS.search(texto)
        if m and dentro_de_trabajo(event):
            _bloquear([
                "BLOQUEADO por hook: el contenido nombra un metodo de escritura de Qlik.",
                f"Metodo: {m.group(1)}",
                f"Archivo destino: {path or '(sin ruta)'}",
                "El kit solo lee: ningun metodo de escritura de la API de Qlik entra al repo.",
            ])

    sys.exit(0)


if __name__ == "__main__":
    main()
