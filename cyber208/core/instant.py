"""Recherche instantanée en mémoire, avec la syntaxe d'« Everything ».

espace = ET · a|b = OU · !mot = SAUF · "deux mots" · * ? jokers
ext:mkv;mp4 · size:>1gb · size:<700mb · dossier: · fichier:
"""
import fnmatch
import os
import re
import unicodedata
from dataclasses import dataclass, field

UNITS = {"": 1, "b": 1, "o": 1, "kb": 1024, "ko": 1024, "mb": 1024 ** 2, "mo": 1024 ** 2,
         "gb": 1024 ** 3, "go": 1024 ** 3}


def fold(text: str) -> str:
    """Minuscules sans accents ; « \\ » et « / » sont équivalents."""
    text = text.lower().replace("\\", "/")
    if text.isascii():
        return text
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c))


@dataclass
class Entry:
    path: str
    name: str
    is_dir: bool
    size: int = 0
    mtime: float = 0.0
    count: int = 1                      # nombre de vidéos (dossiers)
    media: dict | None = None
    low_name: str = field(default="", repr=False)
    low_rel: str = field(default="", repr=False)   # chemin depuis le parent du dossier autorisé
    low_path: str = field(default="", repr=False)


def _entry(path, root, is_dir, **kw):
    name = os.path.basename(path) or path
    base = os.path.dirname(root.rstrip("\\/"))
    rel = path[len(base):] if base and path.startswith(base) else path
    return Entry(path, name, is_dir, low_name=fold(name), low_rel=fold(rel),
                 low_path=fold(path), **kw)


def build_index(files, roots) -> list:
    """files : lignes de l'index ; les dossiers sont déduits des chemins des vidéos."""
    roots = [os.path.abspath(r) for r in roots]
    prefixes = [(os.path.join(os.path.normcase(r), ""), r) for r in roots]
    entries, folders = [], {}
    for f in files:
        path = f["path"]
        low = os.path.normcase(path)
        root = next((r for prefix, r in prefixes if low.startswith(prefix)), None)
        if root is None:
            continue
        entries.append(_entry(path, root, False, size=f["size"], mtime=f["mtime"], media=f))
        folder, stop = os.path.dirname(path), len(os.path.normcase(root).rstrip("\\/"))
        while len(folder) >= stop:
            node = folders.get(folder)
            if node is None:
                node = folders[folder] = _entry(folder, root, True, count=0)
            node.size += f["size"]
            node.count += 1
            node.mtime = max(node.mtime, f["mtime"])
            parent = os.path.dirname(folder)
            if parent == folder:
                break
            folder = parent
    return list(folders.values()) + entries


def _matcher(term, match_path):
    """Retourne une fonction Entry -> bool pour un mot."""
    low = fold(term)
    if low.startswith("ext:"):
        exts = tuple("." + e.lstrip(".") for e in low[4:].split(";") if e)
        return lambda e: not e.is_dir and e.low_name.endswith(exts) if exts else True
    size = re.fullmatch(r"(?:size|taille):([<>])=?(\d+(?:[.,]\d+)?)([a-z]*)", low)
    if size and size[3] in UNITS:
        limit = float(size[2].replace(",", ".")) * UNITS[size[3]]
        return (lambda e: e.size > limit) if size[1] == ">" else (lambda e: e.size < limit)
    if "/" in low:
        attr = "low_path"
    else:
        attr = "low_rel" if match_path else "low_name"
    if "*" in low or "?" in low:
        # comme Everything : avec un joker, le motif porte sur le nom (ou le chemin) entier
        regex = re.compile(fnmatch.translate(low.replace("[", "[[]")))
        attr = "low_path" if "/" in low else "low_name"
        return lambda e: regex.match(getattr(e, attr)) is not None
    return lambda e: low in getattr(e, attr)


def compile_query(query: str, match_path=True) -> list:
    """Liste de tests : une entrée correspond si tous les tests sont vrais."""
    tests = []
    for negate, quoted, word in re.findall(r'(!?)(?:"([^"]*)"?|([^\s"]+))', query):
        if quoted:
            options = [_matcher(quoted, match_path)]
        else:
            low = word.lower()
            if low in ("dossier:", "folder:"):
                options = [lambda e: e.is_dir]
            elif low in ("fichier:", "file:"):
                options = [lambda e: not e.is_dir]
            else:
                options = [_matcher(p, match_path) for p in word.split("|") if p]
        if not options:
            continue
        if negate:
            tests.append(lambda e, o=options: not any(m(e) for m in o))
        elif len(options) == 1:
            tests.append(options[0])
        else:
            tests.append(lambda e, o=options: any(m(e) for m in o))
    return tests


def search(entries, query, match_path=True, kind="tout") -> list:
    """kind : « tout », « dossiers » ou « fichiers »."""
    if kind != "tout":
        wanted = kind == "dossiers"
        entries = [e for e in entries if e.is_dir == wanted]
    for test in compile_query(query, match_path):
        entries = [e for e in entries if test(e)]
    return entries
