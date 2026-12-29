"""Indexation incrémentale, recherche, séries, doublons et statistiques."""
import hashlib
import os
import threading
from collections import defaultdict
from dataclasses import dataclass, field

from .db import now
from .titles import normalize, parse, parse_query

FOUND, MISSING, MULTIPLE, CHECK = "TROUVÉ", "INTROUVABLE", "PLUSIEURS", "À VÉRIFIER"


@dataclass
class SearchResult:
    query: str
    status: str
    files: list = field(default_factory=list)

    @property
    def location(self) -> str:
        folders = sorted({os.path.dirname(f["path"]) for f in self.files})
        if not folders:
            return "—"
        return folders[0] if len(folders) == 1 else f"{folders[0]}  (+{len(folders) - 1})"


def inside(path, root) -> bool:
    try:
        path = os.path.normcase(os.path.abspath(path))
        root = os.path.normcase(os.path.abspath(root))
        return os.path.commonpath([path, root]) == root
    except ValueError:
        return False


def sha256_file(path, chunk=1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


class Library:
    def __init__(self, db, config):
        self.db, self.config = db, config
        self._scan_lock = threading.Lock()

    def roots(self):
        roots = list(self.config["roots"])
        if os.path.isdir(self.config["central"]):
            roots.append(self.config["central"])
        unique = []
        for r in sorted({os.path.abspath(r) for r in roots}, key=len):
            if not any(inside(r, u) for u in unique):
                unique.append(r)
        return unique

    def scan(self, roots=None, progress=None, cancelled=lambda: False) -> dict:
        with self._scan_lock:
            return self._scan(roots, progress, cancelled)

    def _scan(self, roots, progress, cancelled) -> dict:
        """Parcourt uniquement les dossiers autorisés. Lecture seule."""
        allowed = self.roots()
        roots = allowed if roots is None else [r for r in roots
                                               if any(inside(r, a) for a in allowed)]
        extensions = {e.lower() for e in self.config["extensions"]}
        stats = {"ajoutés": 0, "modifiés": 0, "inchangés": 0, "disparus": 0, "inaccessibles": []}
        for root in roots:
            if not os.path.isdir(root):
                stats["inaccessibles"].append(root)  # lecteur débranché : index conservé
                continue
            known = {r["path"]: r for r in self.db.query("SELECT path,size,mtime,present FROM files")
                     if inside(r["path"], root)}
            seen, rows, unreadable = set(), [], []
            stack = [root]
            while stack:
                if cancelled():
                    return stats
                folder = stack.pop()
                try:
                    entries = list(os.scandir(folder))
                except OSError:
                    unreadable.append(folder)
                    stats["inaccessibles"].append(folder)
                    continue
                for entry in entries:
                    try:
                        # liens et jonctions ignorés : ils pourraient sortir du dossier autorisé
                        if entry.is_symlink() or getattr(entry, "is_junction", lambda: False)():
                            continue
                        if entry.is_dir():
                            if entry.name.lower() in ("$recycle.bin", "system volume information"):
                                continue
                            stack.append(entry.path)
                            continue
                        if os.path.splitext(entry.name)[1].lower() not in extensions:
                            continue
                        st = entry.stat()
                    except OSError:
                        continue
                    seen.add(entry.path)
                    old = known.get(entry.path)
                    if old and old["size"] == st.st_size and old["mtime"] == st.st_mtime:
                        stats["inchangés"] += 1
                        if not old["present"]:
                            self.db.execute("UPDATE files SET present=1 WHERE path=?", (entry.path,))
                        continue
                    stats["modifiés" if old else "ajoutés"] += 1
                    m = parse(entry.path)
                    rows.append((entry.path, root, entry.name, st.st_size, st.st_mtime, now(),
                                 m.kind, m.title, m.key, m.year, m.season, m.episode,
                                 m.episode_end))
                if progress:
                    progress(len(seen), folder)
            gone = [(p,) for p, r in known.items() if p not in seen and r["present"]
                    and not any(inside(p, u) for u in unreadable)]
            stats["disparus"] += len(gone)
            with self.db.connect() as c:
                c.executemany(
                    "INSERT OR REPLACE INTO files(path,root,name,size,mtime,added,kind,title,key,"
                    "year,season,episode,episode_end,present) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,1)",
                    rows)
                c.executemany("UPDATE files SET present=0 WHERE path=?", gone)
        return stats

    def files(self, roots=None, present=True):
        """Fichiers indexés situés dans les dossiers actuellement autorisés."""
        roots = self.roots() if roots is None else roots
        rows = self.db.query(
            "SELECT * FROM files WHERE present=? ORDER BY key,season,episode,path", (int(present),))
        # préfixes précalculés : bien plus rapide que commonpath sur un gros index
        prefixes = tuple(os.path.join(os.path.normcase(os.path.abspath(x)), "") for x in roots)
        return [dict(r) for r in rows if os.path.normcase(r["path"]).startswith(prefixes)]

    def search(self, queries, roots=None, record=True) -> list:
        files = self.files(roots)
        aliases = {parse_query(k)[0]: parse_query(v)[0] for k, v in self.config["aliases"].items()}
        results = []
        for query in (q.strip() for q in queries):
            if not query:
                continue
            key, year = parse_query(query)
            keys = {key, aliases.get(key, key)} - {""}
            def year_ok(f):
                return not year or not f["year"] or f["year"] == year
            exact = [f for f in files if f["key"] in keys and year_ok(f)]
            if exact:
                works = {(f["kind"], f["year"]) for f in exact if f["kind"] == "film"}
                copies = {f["size"] for f in exact if f["kind"] == "film"}
                status = MULTIPLE if len(works) > 1 or len(copies) > 1 else FOUND
                results.append(SearchResult(query, status, exact))
                continue
            # correspondance partielle : mots entiers et consécutifs, jamais annoncée « trouvé »
            partial = [f for f in files if year_ok(f)
                       and any(f" {k} " in f" {f['key']} " for k in keys)]
            if partial:
                status = CHECK if len({f["key"] for f in partial}) == 1 else MULTIPLE
                results.append(SearchResult(query, status, partial))
            else:
                results.append(SearchResult(query, MISSING))
        if record and results:
            self.db.execute("INSERT INTO searches(ts,query,found,total) VALUES(?,?,?,?)",
                            (now(), " | ".join(r.query for r in results),
                             sum(r.status != MISSING for r in results), len(results)))
        return results

    @staticmethod
    def series_tree(files) -> dict:
        """{série: {saison: {"episodes": [...], "missing": [...]}}}"""
        tree = defaultdict(lambda: defaultdict(list))
        names = {}
        for f in files:
            if f["kind"] == "serie":
                names.setdefault(f["key"], f["title"])
                tree[f["key"]][f["season"]].append(f)
        out = {}
        for key, seasons in sorted(tree.items()):
            out[names[key]] = {}
            for season, eps in sorted(seasons.items()):
                numbers = set()
                for e in eps:
                    numbers.update(range(e["episode"], (e["episode_end"] or e["episode"]) + 1))
                missing = sorted(set(range(1, max(numbers) + 1)) - numbers)
                out[names[key]][season] = {
                    "episodes": sorted(eps, key=lambda e: (e["episode"], e["path"])),
                    "missing": missing}
        return out

    @staticmethod
    def unique_episodes(files) -> list:
        """Une seule copie par film/épisode de même taille (évite les doublons à la sélection)."""
        seen, out = set(), []
        for f in files:
            ident = (f["kind"], f["key"], f["year"], f["season"], f["episode"], f["size"])
            if ident not in seen:
                seen.add(ident)
                out.append(f)
        return out

    def duplicates(self, progress=None) -> list:
        files = self.files()
        groups = defaultdict(list)
        if self.config["duplicate_rule"] == "contenu":
            by_size = defaultdict(list)
            for f in files:
                by_size[f["size"]].append(f)
            todo = [f for g in by_size.values() if len(g) > 1 for f in g]
            for i, f in enumerate(todo):
                try:
                    f["sha256"] = f["sha256"] or sha256_file(f["path"])
                except OSError:
                    continue
                self.db.execute("UPDATE files SET sha256=? WHERE path=?", (f["sha256"], f["path"]))
                groups[f["sha256"]].append(f)
                if progress:
                    progress(i + 1, f["name"])
        else:
            for f in files:
                groups[(f["kind"], f["key"], f["year"], f["season"], f["episode"])].append(f)
        return [g for g in groups.values() if len(g) > 1]

    def stats(self) -> dict:
        files = self.files()
        series = [f for f in files if f["kind"] == "serie"]
        one = lambda sql: self.db.query(sql)[0][0]
        return {
            "films": len({(f["key"], f["year"]) for f in files if f["kind"] == "film"}),
            "series": len({f["key"] for f in series}),
            "saisons": len({(f["key"], f["season"]) for f in series}),
            "episodes": len({(f["key"], f["season"], f["episode"]) for f in series}),
            "fichiers": len(files),
            "taille": sum(f["size"] for f in files),
            "recherches": one("SELECT COUNT(*) FROM searches"),
            "transferts": one("SELECT COUNT(*) FROM transfers"),
        }
