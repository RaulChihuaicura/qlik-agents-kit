"""Ciclo de cambio de un modelo Qlik: carpeta por cambio, estados y puertas verificables.

Uso: python -m herramientas.cambio nuevo|estado|faltantes|avanzar|aprobacion ...
Sale con 0, o con 1 y el motivo.
"""
import argparse
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

from herramientas.config_kit import MARCADOR, MODOS, modo_aprobacion
from herramientas.consola import preparar_salida
from herramientas.ficha import leer_ficha

ESTADOS = ("borrador", "aprobado", "aplicado", "verificado", "publicado", "archivado")
HUMANOS = frozenset({"aplicado", "publicado"})

_SLUG = re.compile(r"^[a-z0-9-]+$")
_ESTADO = re.compile(r"^Estado:.*$", re.MULTILINE)
_PR = re.compile(r"^PR:\s*#?(\d+)\s*$", re.MULTILINE)
_APROBADO = re.compile(r"^Aprobado ([0-9a-f]{7,40})$")
# "pendiente" también es palabra del negocio (el pendiente de un pedido, un campo `Pendiente`), así
# que solo cuenta el marcador: una línea que empieza con la palabra, sola o seguida de ":", "-" o "—"
# y un texto que no es una cifra, o una celda de tabla que la dice entera fuera de la primera columna.
_MARCADOR_PENDIENTE = re.compile(
    r"^(?:[>*+\-]\s*|\d+[.)]\s*)*\**pendiente\**(?:\s*$|\s*[:—–\-]\**\s*(?:$|[^\d\s]))", re.IGNORECASE)
_CODIGO = re.compile(r"`[^`]*`")
_PLANTILLAS = Path(__file__).resolve().parent.parent / "plantillas" / "cambio"
_SECCIONES_PROPUESTA = ("Qué", "Por qué", "Dónde va", "Cifras de control esperadas")


def _sin_comentarios(texto: str) -> str:
    return re.sub(r"<!--.*?-->", "", texto, flags=re.DOTALL)


def _seccion_con_texto(texto: str, titulo: str) -> bool:
    """Hay texto si, tras el encabezado, queda una línea no vacía y que no es comentario HTML."""
    dentro = False
    for linea in _sin_comentarios(texto).splitlines():
        if linea.startswith("## "):
            if dentro:
                return False
            dentro = linea[3:].strip() == titulo
            continue
        if dentro and linea.strip():
            return True
    return False


def _marcadores_pendiente(texto: str) -> list[str]:
    """Líneas que marcan algo como pendiente; el código entre backticks no cuenta."""
    marcadas = []
    for linea in _sin_comentarios(texto).splitlines():
        limpia = _CODIGO.sub("", linea).strip()
        if limpia.startswith("|"):
            celdas = [c.strip(" *").lower() for c in limpia.strip("|").split("|")]
            marca = "pendiente" in celdas[1:]
        else:
            marca = bool(_MARCADOR_PENDIENTE.match(limpia))
        if marca:
            marcadas.append(linea.strip())
    return marcadas


def _seccion(texto: str, titulo: str) -> str:
    """Cuerpo de una sección '## titulo', sin comentarios HTML."""
    cuerpo, dentro = [], False
    for linea in _sin_comentarios(texto).splitlines():
        if linea.startswith("## "):
            dentro = linea[3:].strip() == titulo
            continue
        if dentro:
            cuerpo.append(linea)
    return "\n".join(cuerpo)


def nuevo(raiz: Path, modelo: str, cambio: str) -> Path:
    raiz = Path(raiz)
    for nombre, valor in (("modelo", modelo), ("cambio", cambio)):
        if not _SLUG.match(valor):
            raise ValueError(f"El {nombre} {valor!r} no es un slug válido (minúsculas, dígitos y guiones).")
    ficha = raiz / "modelos" / modelo / "ficha.md"
    if not ficha.is_file():
        raise ValueError(f"No existe modelos/{modelo}/ficha.md: el modelo no tiene ficha.")
    leer_ficha(ficha)
    cambios = raiz / "cambios"
    cambios.mkdir(exist_ok=True)
    numeros = [int(m.group(1)) for d in cambios.iterdir()
               if d.is_dir() and (m := re.match(r"^(\d+)-", d.name))]
    carpeta = cambios / f"{max(numeros, default=0) + 1:03d}-{modelo}-{cambio}"
    carpeta.mkdir()
    for nombre in ("propuesta.md", "supuestos.md", "verificacion.md"):
        texto = (_PLANTILLAS / nombre).read_text(encoding="utf-8")
        if nombre == "propuesta.md":
            texto = texto.replace("Modelo: <slug>", f"Modelo: {modelo}")
            texto = texto.rstrip("\n") + f"\n- {datetime.date.today().isoformat()} borrador (kit)\n"
        (carpeta / nombre).write_text(texto, encoding="utf-8")
    (carpeta / "bloque.qvs").write_text("", encoding="utf-8")
    return carpeta


def leer_estado(carpeta: Path) -> str:
    texto = (Path(carpeta) / "propuesta.md").read_text(encoding="utf-8")
    m = re.search(r"^Estado:\s*(\S+)\s*$", texto, re.MULTILINE)
    if not m or m.group(1) not in ESTADOS:
        raise ValueError(f"{carpeta}: la propuesta no tiene una línea 'Estado:' con un estado válido.")
    return m.group(1)


def _leer(carpeta: Path, nombre: str) -> str:
    ruta = Path(carpeta) / nombre
    return ruta.read_text(encoding="utf-8") if ruta.is_file() else ""


def _filas_medidas(texto: str) -> int:
    """Filas de la tabla de supuestos con cifra y veredicto VERIFICADO o REFUTADO."""
    cifra = veredicto = None
    n = 0
    for linea in texto.splitlines():
        if not linea.strip().startswith("|"):
            continue
        celdas = [c.strip() for c in linea.strip().strip("|").split("|")]
        minus = [c.lower() for c in celdas]
        if cifra is None:
            if "veredicto" in minus and any(c.startswith("cifra") for c in minus):
                veredicto = minus.index("veredicto")
                cifra = next(i for i, c in enumerate(minus) if c.startswith("cifra"))
            continue
        if len(celdas) <= max(cifra, veredicto) or set("".join(celdas)) <= set("-: "):
            continue
        valor = celdas[cifra]
        texto_veredicto = celdas[veredicto].replace("*", "").strip().upper()
        if valor and valor not in ("-", "—") and texto_veredicto in ("VERIFICADO", "REFUTADO"):
            n += 1
    return n


_NO_APLICAR = re.compile(r"Veredicto:\**\s*NO APLICAR\b", re.IGNORECASE)


def _fila_con_veredicto(texto: str, veredicto: str) -> bool:
    """Una fila de tabla con una celda que es exactamente el veredicto, con o sin negrita. La
    evidencia puede nombrar la palabra ("la regla marcaría FALLA") sin que la fila falle."""
    for linea in texto.splitlines():
        if linea.lstrip().startswith("|"):
            celdas = [c.replace("*", "").strip().upper() for c in linea.strip().strip("|").split("|")]
            if veredicto in celdas:
                return True
    return False


def _modo(carpeta: Path, modo: str | None) -> str:
    """Modo de aprobación: el dado, o el del marcador de la carpeta de trabajo (carpeta.parents[1])."""
    if modo is not None:
        if modo not in MODOS:
            raise ValueError(f"Modo desconocido: {modo!r}. Usa uno de {MODOS}.")
        return modo
    return _modo_de_raiz(Path(carpeta).resolve().parents[1])


def _modo_de_raiz(raiz: Path) -> str:
    if not (Path(raiz) / MARCADOR).is_file():
        raise ValueError("No es una carpeta de trabajo de qlik-agents-kit: corre /qlik-agents-kit:iniciar.")
    return modo_aprobacion(raiz)


def faltantes(carpeta: Path, destino: str, modo: str | None = None) -> list[str]:
    carpeta = Path(carpeta)
    modo = _modo(carpeta, modo)
    falta = []
    if destino == "aprobado":
        propuesta = _leer(carpeta, "propuesta.md")
        for s in _SECCIONES_PROPUESTA:
            if not _seccion_con_texto(propuesta, s):
                falta.append(f"La sección '## {s}' de propuesta.md no tiene texto.")
        if not _leer(carpeta, "bloque.qvs").strip():
            falta.append("bloque.qvs está vacío.")
        if modo == "pr" and not _PR.search(propuesta):
            falta.append("La línea 'PR:' de propuesta.md no trae un número de PR.")
        if _filas_medidas(_leer(carpeta, "supuestos.md")) == 0:
            falta.append("supuestos.md no tiene ninguna fila con cifra medida y veredicto VERIFICADO o REFUTADO.")
        ver = _leer(carpeta, "verificacion.md")
        if not _seccion_con_texto(ver, "Revisión antes del PR"):
            falta.append("La sección '## Revisión antes del PR' de verificacion.md no tiene texto: "
                         "el revisor no corrió el checklist.")
        else:
            revision = _seccion(ver, "Revisión antes del PR")
            if _fila_con_veredicto(revision, "FALLA"):
                falta.append("La '## Revisión antes del PR' tiene al menos un ítem con FALLA.")
            if _NO_APLICAR.search(revision):
                falta.append("La '## Revisión antes del PR' termina con el veredicto NO APLICAR.")
    elif destino == "verificado":
        ver = _leer(carpeta, "verificacion.md")
        for s in ("Comparación del script", "Cifras medidas"):
            if not _seccion_con_texto(ver, s):
                falta.append(f"La sección '## {s}' de verificacion.md no tiene texto.")
        comparacion = _seccion(ver, "Comparación del script")
        if "NO VERIFICADO" in comparacion:
            falta.append("La '## Comparación del script' dice NO VERIFICADO: el revisor no dio por verificado el cambio.")
        for s in ("Comparación del script", "Cifras medidas"):
            if any(l.lstrip().startswith("|") and "FALLA" in l for l in _seccion(ver, s).splitlines()):
                falta.append(f"La '## {s}' tiene al menos una fila con FALLA.")
        for linea in _marcadores_pendiente(ver):
            falta.append(f"verificacion.md todavía marca algo como pendiente: «{linea}».")
    elif destino == "archivado":
        if not _seccion_con_texto(_leer(carpeta, "verificacion.md"), "Reextracción publicada"):
            falta.append("La sección '## Reextracción publicada' de verificacion.md no tiene texto.")
    return falta


def leer_aprobadores(raiz: Path) -> frozenset:
    ruta = Path(raiz) / "config" / "aprobadores.json"
    if not ruta.is_file():
        raise ValueError(f"Falta {ruta}: no hay lista de aprobadores.")
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        logins = frozenset(x for x in datos["aprobadores"] if isinstance(x, str) and x.strip())
    except (ValueError, KeyError, TypeError) as e:
        raise ValueError(f"{ruta} no tiene el formato {{\"aprobadores\": [...]}}: {e}") from e
    if not logins:
        raise ValueError(f"{ruta}: la lista de aprobadores está vacía.")
    return logins


def _casi_aprobaciones(comentarios: list, aprobadores: frozenset) -> list[str]:
    """Comentarios de un aprobador que empiezan con 'Aprobado' y no abren la puerta, con el
    motivo de cada uno. Sin esto, un punto final o un sha viejo se leen como "no comentó"."""
    salida = []
    for c in comentarios:
        if (c.get("user") or {}).get("login") not in aprobadores:
            continue
        cuerpo = " ".join((c.get("body") or "").split())
        if not cuerpo.lower().startswith("aprobado"):
            continue
        m = _APROBADO.match(cuerpo)
        corto = cuerpo if len(cuerpo) <= 60 else cuerpo[:57] + "..."
        if m:
            salida.append(f"'{corto}' aprueba {m.group(1)}, que no es el último commit")
        else:
            salida.append(f"'{corto}' no tiene el formato exacto 'Aprobado <sha>', sin nada antes ni después")
    return salida


def evaluar_aprobacion(autor: str, head_sha: str, revisiones: list, comentarios: list,
                       aprobadores: frozenset) -> tuple[bool, str]:
    if autor in aprobadores:
        for c in comentarios:
            login = (c.get("user") or {}).get("login")
            if login not in aprobadores:
                continue
            m = _APROBADO.match((c.get("body") or "").strip())
            if m and head_sha.startswith(m.group(1)):
                return True, f"Aprobado por comentario de {login} sobre {m.group(1)}."
        motivo = (f"El autor {autor} es aprobador: hace falta su comentario "
                  f"'Aprobado <sha>' sobre el commit {head_sha[:7]} y no hay ninguno vigente.")
        casi = _casi_aprobaciones(comentarios, aprobadores)
        if casi:
            motivo += " Comentarios del aprobador que no valen: " + "; ".join(casi) + "."
        return False, motivo
    ultimas = {}
    for r in revisiones:
        login = (r.get("user") or {}).get("login")
        if login in aprobadores and r.get("state") != "COMMENTED":
            ultimas[login] = r
    if any(r.get("state") == "CHANGES_REQUESTED" for r in ultimas.values()):
        return False, "Un aprobador pidió cambios y no los retiró."
    for login, r in ultimas.items():
        if r.get("state") == "APPROVED" and r.get("commit_id") == head_sha:
            return True, f"Aprobado por {login} sobre {head_sha[:7]}."
    if any(r.get("state") == "APPROVED" for r in ultimas.values()):
        return False, "La aprobación es de un commit anterior al último del PR."
    return False, "Ningún aprobador ha aprobado el PR."


def _gh(raiz: Path, *args: str) -> str:
    """Corre gh dentro de la raíz del kit, para que lea el repo del kit y no el del directorio actual."""
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True,
                           encoding="utf-8", timeout=60, cwd=raiz)
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError(f"No se pudo ejecutar gh: {e}") from e
    if r.returncode != 0:
        raise ValueError(f"gh falló: {(r.stderr or r.stdout).strip()[:200]}")
    return r.stdout


def _lista(raiz: Path, ruta: str) -> list:
    """Une las páginas de --paginate, que gh entrega como arreglos JSON concatenados."""
    texto = _gh(raiz, "api", ruta, "--paginate").strip()
    dec, i, out = json.JSONDecoder(), 0, []
    while i < len(texto):
        obj, i = dec.raw_decode(texto, i)
        out.extend(obj if isinstance(obj, list) else [obj])
        while i < len(texto) and texto[i].isspace():
            i += 1
    return out


def aprobacion(pr: int, raiz: Path, carpeta: Path | None = None) -> tuple[bool, str, str | None]:
    """Aprobación vigente de un PR abierto contra main: (ok, motivo, sha aprobado o None).

    Con la carpeta de un cambio exige además que el PR toque cambios/<carpeta>/, para que la
    aprobación de otro PR no abra la puerta de este cambio.
    """
    try:
        aprobadores = leer_aprobadores(raiz)
        repo = _gh(raiz, "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner").strip()
        if not repo:
            return False, "gh no devolvió el nombre del repositorio.", None
        base = f"repos/{repo}"
        datos = json.loads(_gh(raiz, "api", f"{base}/pulls/{pr}"))
        if datos.get("state") != "open":
            return False, f"El PR {pr} no está abierto (estado: {datos.get('state')}).", None
        rama_base = (datos.get("base") or {}).get("ref")
        if rama_base != "main":
            return False, f"El PR {pr} apunta a {rama_base!r} y no a main.", None
        if carpeta is not None:
            prefijo = f"cambios/{Path(carpeta).name}/"
            archivos = _lista(raiz, f"{base}/pulls/{pr}/files")
            if not any(str(a.get("filename", "")).startswith(prefijo) for a in archivos):
                return False, f"El PR {pr} no toca ningún archivo de {prefijo}: no es el PR de este cambio.", None
        autor = datos["user"]["login"]
        head = datos["head"]["sha"]
        revisiones = _lista(raiz, f"{base}/pulls/{pr}/reviews")
        comentarios = _lista(raiz, f"{base}/issues/{pr}/comments")
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return False, f"No se pudo leer la aprobación del PR {pr}: {e}", None
    ok, motivo = evaluar_aprobacion(autor, head, revisiones, comentarios, aprobadores)
    return ok, motivo, head if ok else None


def avanzar(carpeta: Path, destino: str, confirmado_por: str | None = None,
            aprobacion_pr=None, modo: str | None = None) -> None:
    carpeta = Path(carpeta)
    modo = _modo(carpeta, modo)
    if destino not in ESTADOS:
        raise ValueError(f"El estado {destino!r} no existe. Estados: {', '.join(ESTADOS)}.")
    actual = leer_estado(carpeta)
    if destino != "borrador" and ESTADOS.index(destino) != ESTADOS.index(actual) + 1:
        siguiente = ESTADOS[ESTADOS.index(actual) + 1] if actual != ESTADOS[-1] else "ninguno"
        raise ValueError(f"No se puede pasar de {actual} a {destino}: "
                         f"solo se avanza a {siguiente} o se vuelve a borrador.")
    falta = faltantes(carpeta, destino, modo)
    if falta:
        raise ValueError(f"Faltan requisitos para pasar a {destino}:\n- " + "\n- ".join(falta))
    if (destino in HUMANOS or (destino == "aprobado" and modo == "local")) and not confirmado_por:
        raise ValueError(f"El paso a {destino} lo confirma una persona: indica quién con --confirmado-por.")
    detalle = ""
    if destino == "aprobado" and modo == "pr":
        pr = int(_PR.search(_leer(carpeta, "propuesta.md")).group(1))
        consulta = aprobacion_pr or (lambda n: aprobacion(n, carpeta.parents[1], carpeta))
        ok, motivo, sha = consulta(pr)
        if not ok:
            raise ValueError(f"El PR {pr} no tiene aprobación vigente: {motivo}")
        if not sha:
            raise ValueError(f"El PR {pr} salió aprobado sin sha: no se puede anotar qué commit se aprobó.")
        detalle = f" sobre {sha}"
    ruta = carpeta / "propuesta.md"
    texto = _ESTADO.sub(f"Estado: {destino}", ruta.read_text(encoding="utf-8"), count=1)
    texto = (texto.rstrip("\n")
             + f"\n- {datetime.date.today().isoformat()} {destino} ({confirmado_por or 'kit'}){detalle}\n")
    ruta.write_text(texto, encoding="utf-8")


def main(argv=None) -> int:
    preparar_salida()
    p = argparse.ArgumentParser(prog="python -m herramientas.cambio", description=__doc__)
    sub = p.add_subparsers(dest="orden", required=True)
    s = sub.add_parser("nuevo")
    s.add_argument("modelo")
    s.add_argument("cambio")
    for nombre in ("estado", "faltantes", "avanzar"):
        s = sub.add_parser(nombre)
        s.add_argument("carpeta", type=Path)
        if nombre in ("faltantes", "avanzar"):
            s.add_argument("destino")
        if nombre == "avanzar":
            s.add_argument("--confirmado-por")
    s = sub.add_parser("aprobacion")
    s.add_argument("pr", type=int)
    s.add_argument("--cambio", type=Path, help="carpeta del cambio: exige que el PR la toque")
    a = p.parse_args(argv)
    raiz = Path.cwd()
    try:
        if a.orden == "nuevo":
            print(nuevo(raiz, a.modelo, a.cambio))
        elif a.orden == "estado":
            print(leer_estado(a.carpeta))
        elif a.orden == "faltantes":
            falta = faltantes(a.carpeta, a.destino)
            for f in falta:
                print(f)
            return 1 if falta else 0
        elif a.orden == "avanzar":
            avanzar(a.carpeta, a.destino, a.confirmado_por)
            print(f"{a.carpeta.name}: {a.destino}")
        else:
            if _modo_de_raiz(raiz) == "local":
                print("Esta carpeta está en modo local: el paso a aprobado lo confirma una persona "
                      "con --confirmado-por.", file=sys.stderr)
                return 1
            ok, motivo, _ = aprobacion(a.pr, raiz, a.cambio)
            print(motivo, file=sys.stdout if ok else sys.stderr)
            return 0 if ok else 1
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
