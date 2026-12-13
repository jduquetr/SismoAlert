"""Versión que está corriendo: la rama y el commit del repositorio, leídos de .git.

Se lee el archivo directamente (sin el programa git, que no está en el contenedor del M920x).
Se calcula una vez al arrancar: el actualizador reinicia el servicio cuando cambia el código.
Con SISMOALERT_VERSION se puede fijar a mano (p. ej. en una copia sin .git).
"""
import os
from pathlib import Path

RAIZ = Path(__file__).parent


def _gitdir(raiz):
    g = raiz / ".git"
    if g.is_file():  # worktree: ".git" es un archivo con "gitdir: <ruta>"
        texto = g.read_text(encoding="utf-8").strip()
        if texto.startswith("gitdir:"):
            g = Path(texto.split(":", 1)[1].strip())
            if not g.is_absolute():
                g = (raiz / g).resolve()
    return g if g.is_dir() else None


def _ref(gitdir, ref):
    """Commit al que apunta una referencia (archivo suelto o packed-refs)."""
    comun = gitdir
    if (gitdir / "commondir").is_file():
        comun = (gitdir / (gitdir / "commondir").read_text(encoding="utf-8").strip()).resolve()
    for d in (gitdir, comun):
        f = d / ref
        if f.is_file():
            return f.read_text(encoding="utf-8").strip()
    packed = comun / "packed-refs"
    if packed.is_file():
        for linea in packed.read_text(encoding="utf-8").splitlines():
            partes = linea.split()
            if len(partes) == 2 and partes[1] == ref:
                return partes[0]
    return None


def leer(raiz=RAIZ):
    """{"rama": ..., "commit": ...}; None en lo que no se pueda saber."""
    fija = os.environ.get("SISMOALERT_VERSION")
    if fija:
        return {"rama": fija, "commit": None}
    try:
        gitdir = _gitdir(Path(raiz))
        if not gitdir:
            return {"rama": None, "commit": None}
        head = (gitdir / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref:"):
            ref = head.split(":", 1)[1].strip()
            commit = _ref(gitdir, ref)
            rama = ref.removeprefix("refs/heads/")
        else:  # HEAD suelto
            commit, rama = head, None
        return {"rama": rama, "commit": commit[:7] if commit else None}
    except OSError:
        return {"rama": None, "commit": None}


ACTUAL = leer()
