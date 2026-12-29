"""Transfert d'un dossier complet (saison, série, film) en conservant son nom."""
import os

from .library import inside
from .titles import SEASON_DIR, parse

# jamais remis à un client : programmes, scripts, raccourcis, fichiers système
BLOCKED = (".exe", ".bat", ".cmd", ".com", ".scr", ".pif", ".msi", ".vbs", ".js", ".jse", ".wsf",
           ".ps1", ".lnk", ".hta", ".jar", ".reg", ".dll", ".sys", ".c208part")
SYSTEM = {"thumbs.db", "desktop.ini", ".ds_store", "autorun.inf"}
SKIP_DIRS = {"$recycle.bin", "system volume information"}


def folder_payload(folder, roots, extensions):
    """(fichiers, nombre d'exclus). Chaque fichier : path, name, size, rel."""
    folder = os.path.abspath(folder)
    if not any(inside(folder, r) for r in roots):
        raise ValueError("Ce dossier ne fait pas partie des emplacements autorisés.")
    name = os.path.basename(folder)
    if not name:
        raise ValueError("Impossible de transférer un lecteur entier : choisissez un dossier.")
    if not os.path.isdir(folder):
        raise ValueError("Dossier introuvable (lecteur débranché ?).")
    found, excluded, unreadable = [], 0, []
    for base, dirs, names in os.walk(folder, onerror=unreadable.append):
        dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP_DIRS
                         and not _is_link(os.path.join(base, d)))
        for n in sorted(names):
            path = os.path.join(base, n)
            if n.lower() in SYSTEM or n.lower().endswith(BLOCKED) or os.path.islink(path):
                excluded += 1
                continue
            found.append((path, os.path.getsize(path)))
    if unreadable:
        raise ValueError(f"Lecture impossible : {unreadable[0].filename}")

    head = [name]
    season = SEASON_DIR.match(name)
    if season and os.path.basename(os.path.dirname(folder)):
        head = [os.path.basename(os.path.dirname(folder)), name]
    kinds = {parse(p).kind for p, _ in found if p.lower().endswith(tuple(extensions))}
    if kinds == {"serie"}:
        head.insert(0, "Séries")
    elif kinds == {"film"}:
        head.insert(0, "Films")
    files = [{"path": p, "name": os.path.basename(p), "size": s,
              "rel": "/".join(head + os.path.relpath(p, folder).split(os.sep))}
             for p, s in found]
    return files, excluded


def _is_link(path):
    return os.path.islink(path) or getattr(os.path, "isjunction", lambda p: False)(path)


def season_folder(episodes, library_files):
    """Dossier contenant toute la saison et rien d'autre, sinon None.
    S'il en existe plusieurs copies, une seule est retenue."""
    wanted = {(e["key"], e["season"]) for e in episodes}
    numbers = {e["episode"] for e in episodes}
    for folder in sorted({os.path.dirname(e["path"]) for e in episodes}):
        content = [f for f in library_files if inside(f["path"], folder)]
        if ({f["episode"] for f in content} >= numbers and all(
                f["kind"] == "serie" and (f["key"], f["season"]) in wanted for f in content)):
            return folder
    return None
