"""Copie sécurisée : fichier temporaire, SHA-256, reprise, pause et annulation.
Les fichiers sources sont uniquement ouverts en lecture."""
import hashlib
import os
import re
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .db import now
from .library import inside, sha256_file

CHUNK = 1 << 20
FAT32_MAX = 4 * 1024 ** 3 - 1
SUBTITLES = (".srt", ".ass", ".ssa", ".sub", ".vtt")
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10))}


class Cancelled(Exception):
    pass


@dataclass
class Item:
    src: str
    rel: str          # chemin relatif sous la destination, séparateur « / »
    size: int
    status: str = "EN ATTENTE"
    dst: str = ""
    error: str = ""
    sha256: str = ""
    row: int = 0


def safe_name(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .") or "Sans titre"
    return f"_{name}" if name.split(".")[0].upper() in RESERVED else name


def library_rel(f: dict, config) -> str:
    """Emplacement d'un fichier dans le dossier central, selon les modèles paramétrés."""
    title = safe_name(f["title"] + (f" ({f['year']})" if f["kind"] == "film" and f["year"] else ""))
    if f["kind"] == "serie":
        folder = config["series_template"].format(serie=title, saison=f["season"])
    else:
        folder = config["film_template"].format(titre=title)
    parts = [safe_name(p) for p in folder.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    return "/".join(parts + [os.path.basename(f["path"])])


def with_subtitles(items: list) -> list:
    out, seen = list(items), {i.src for i in items}
    for item in items:
        src = Path(item.src)
        try:
            siblings = list(src.parent.iterdir())
        except OSError:
            continue
        for s in siblings:
            if (s.suffix.lower() in SUBTITLES and str(s) not in seen
                    and (s.stem == src.stem or s.stem.startswith(src.stem + "."))):
                seen.add(str(s))
                rel = "/".join(item.rel.split("/")[:-1] + [s.name])
                out.append(Item(str(s), rel, s.stat().st_size))
    return out


def existing_parent(path) -> Path:
    path = Path(path).absolute()
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def preflight(items, dest, fstype="") -> dict:
    """Récapitulatif à confirmer avant toute écriture."""
    total = sum(i.size for i in items)
    free = shutil.disk_usage(existing_parent(dest)).free
    present = [i for i in items if os.path.exists(os.path.join(dest, *i.rel.split("/")))]
    needed = total - sum(i.size for i in present
                         if os.path.getsize(os.path.join(dest, *i.rel.split("/"))) == i.size)
    problems = []
    if needed > free:
        problems.append("Espace insuffisant sur la destination.")
    if fstype.upper() in ("FAT32", "FAT", "VFAT"):
        big = [i for i in items if i.size > FAT32_MAX]
        if big:
            problems.append(f"{len(big)} fichier(s) dépassent 4 Go : support FAT32 incompatible "
                            "(utilisez un support exFAT ou NTFS).")
    missing = [i for i in items if not os.path.isfile(i.src)]
    if missing:
        problems.append(f"{len(missing)} fichier(s) source introuvable(s).")
    return {"files": len(items), "total": total, "free": free, "conflicts": len(present),
            "problems": problems}


class TransferJob:
    def __init__(self, db, items, dest, workers=1, speed_limit_mb=0, on_progress=None):
        self.db, self.items, self.dest = db, items, os.path.abspath(dest)
        self.workers = max(1, min(int(workers), 4))
        self.limit = speed_limit_mb * 1024 * 1024
        self.on_progress = on_progress or (lambda snapshot: None)
        self.total = sum(i.size for i in items)
        self.done_bytes = self.moved = 0
        self.current = ""
        self.transfer_id = 0
        self.status = "EN ATTENTE"
        self._run = threading.Event()
        self._run.set()
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._claimed = set()
        self._active = self._paused_total = 0.0
        self._pause_at = None
        self._last_emit = 0.0

    # --- commandes ---
    def pause(self):
        if self._pause_at is None:
            self._pause_at = time.monotonic()
            self._run.clear()

    def resume(self):
        if self._pause_at is not None:
            self._paused_total += time.monotonic() - self._pause_at
            self._pause_at = None
        self._run.set()

    def cancel(self):
        self._cancel.set()
        self.resume()

    @property
    def paused(self):
        return not self._run.is_set()

    def elapsed(self):
        end = self._pause_at or time.monotonic()
        return max(end - self._active - self._paused_total, 0.001)

    def snapshot(self):
        speed = self.moved / self.elapsed()
        finished = sum(i.status in ("RÉUSSI", "DÉJÀ PRÉSENT", "ÉCHEC", "ANNULÉ") for i in self.items)
        return {"percent": 100 * self.done_bytes / self.total if self.total else 0,
                "done": self.done_bytes, "total": self.total, "speed": speed,
                "eta": (self.total - self.done_bytes) / speed if speed > 0 else None,
                "finished": finished, "remaining": len(self.items) - finished,
                "current": self.current, "paused": self.paused}

    def _tick(self, force=False):
        t = time.monotonic()
        if force or t - self._last_emit > 0.2:
            self._last_emit = t
            self.on_progress(self.snapshot())

    def _checkpoint(self):
        self._run.wait()
        if self._cancel.is_set():
            raise Cancelled

    def _add(self, count, moved=True):
        with self._lock:
            self.done_bytes += count
            if moved:
                self.moved += count
        if moved and self.limit:
            delay = self.moved / self.limit - self.elapsed()
            if delay > 0:
                time.sleep(min(delay, 1.0))
        self._tick()

    def _connected(self):
        try:
            return os.stat(self.dest).st_dev == self._device
        except OSError:
            return False

    # --- exécution ---
    def run(self):
        os.makedirs(self.dest, exist_ok=True)
        self._device = os.stat(self.dest).st_dev
        self._active = time.monotonic()
        self.status = "EN COURS"
        self.transfer_id = self.db.execute(
            "INSERT INTO transfers(ts,dest,total_bytes,duration,status,errors) VALUES(?,?,?,0,?,'')",
            (now(), self.dest, self.total, self.status))
        for item in self.items:
            item.row = self.db.execute(
                "INSERT INTO transfer_items(transfer_id,src,rel,size,status) VALUES(?,?,?,?,?)",
                (self.transfer_id, item.src, item.rel, item.size, item.status))
        with ThreadPoolExecutor(self.workers) as pool:
            list(pool.map(self._one, self.items))
        ok = sum(i.status in ("RÉUSSI", "DÉJÀ PRÉSENT") for i in self.items)
        if self._cancel.is_set():
            self.status = "ANNULÉ"
        elif ok == len(self.items):
            self.status = "RÉUSSI"
        elif not self._connected():
            self.status = "INTERROMPU"
        else:
            self.status = "PARTIEL" if ok else "ÉCHEC"
        errors = "\n".join(f"{os.path.basename(i.src)} : {i.error}" for i in self.items if i.error)
        self.db.execute("UPDATE transfers SET duration=?,status=?,errors=? WHERE id=?",
                        (self.elapsed(), self.status, errors, self.transfer_id))
        self.db.log(f"Transfert vers {self.dest} : {self.status} ({ok}/{len(self.items)})",
                    "INFO" if self.status == "RÉUSSI" else "ERREUR")
        self._tick(force=True)
        return self.status

    def _one(self, item):
        counted = [0]
        try:
            self._checkpoint()
            if not self._connected():
                raise OSError("Support de destination déconnecté")
            self.current = os.path.basename(item.src)
            self._copy(item, counted)
        except Cancelled:
            item.status = "ANNULÉ"
        except OSError as exc:
            item.status = "ÉCHEC"
            item.error = ("Support de destination déconnecté" if not self._connected()
                          else exc.strerror or str(exc))
        self.db.execute("UPDATE transfer_items SET status=?,dst=?,sha256=?,error=? WHERE id=?",
                        (item.status, item.dst, item.sha256, item.error, item.row))
        self._tick(force=True)

    def _target(self, item):
        """Choisit un nom libre ; un fichier existant n'est jamais écrasé."""
        wanted = Path(self.dest, *item.rel.split("/"))
        if not inside(wanted, self.dest):
            raise OSError("Chemin de destination non autorisé")
        source_hash = None
        candidate, n = wanted, 1
        while True:
            with self._lock:
                key = os.path.normcase(str(candidate)).lower()
                free = key not in self._claimed
                if free:
                    self._claimed.add(key)
            if free:
                if not candidate.exists():
                    return candidate, False
                if candidate.is_file() and candidate.stat().st_size == item.size:
                    source_hash = source_hash or sha256_file(item.src)
                    if sha256_file(candidate) == source_hash:
                        item.sha256 = source_hash
                        return candidate, True
            n += 1
            candidate = wanted.with_name(f"{wanted.stem} ({n}){wanted.suffix}")

    def _copy(self, item, counted):
        size = os.path.getsize(item.src)
        if size != item.size:
            raise OSError("Le fichier source a changé : actualisez l'index")
        dst, identical = self._target(item)
        item.dst = str(dst)
        if identical:
            item.status = "DÉJÀ PRÉSENT"
            self._add(item.size, moved=False)
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        tag = hashlib.sha1(os.path.abspath(item.src).encode("utf-8", "replace")).hexdigest()[:8]
        part = dst.with_name(f"{dst.name}.{tag}.c208part")
        try:
            digest = self._stream(item, part, counted)
            if self._verify(part) != digest:
                part.unlink()
                raise OSError("Vérification SHA-256 échouée")
            if dst.exists():
                raise OSError("Un fichier du même nom est apparu pendant la copie")
            os.rename(part, dst)
        except Cancelled:
            part.unlink(missing_ok=True)  # notre propre fichier temporaire
            raise
        item.sha256, item.status = digest, "RÉUSSI"
        try:
            st = os.stat(item.src)
            os.utime(dst, (st.st_atime, st.st_mtime))
        except OSError:
            pass

    def _stream(self, item, part, counted):
        """Copie avec reprise : le début déjà écrit est comparé octet par octet à la source."""
        h = hashlib.sha256()
        have = part.stat().st_size if part.exists() else 0
        if have > item.size:
            have = 0
        with open(item.src, "rb") as src, open(part, "r+b" if have else "wb") as out:
            offset = 0
            while offset < have:
                self._checkpoint()
                block = src.read(min(CHUNK, have - offset))
                if not block or out.read(len(block)) != block:
                    break
                h.update(block)
                offset += len(block)
                self._add(len(block), moved=False)
            src.seek(offset)
            out.seek(offset)
            out.truncate()
            while True:
                self._checkpoint()
                block = src.read(CHUNK)
                if not block:
                    break
                out.write(block)
                h.update(block)
                offset += len(block)
                self._add(len(block))
            out.flush()
            os.fsync(out.fileno())
        if offset != item.size:
            raise OSError("Lecture incomplète de la source")
        return h.hexdigest()

    def _verify(self, part):
        h = hashlib.sha256()
        with open(part, "rb") as f:
            while block := f.read(CHUNK):
                self._checkpoint()
                h.update(block)
        return h.hexdigest()


def retry_items(db, transfer_id):
    """Fichiers non réussis d'un transfert, pour les recommencer."""
    rows = db.query("SELECT src,rel,size FROM transfer_items WHERE transfer_id=? AND status NOT IN "
                    "('RÉUSSI','DÉJÀ PRÉSENT')", (transfer_id,))
    return [Item(r["src"], r["rel"], r["size"]) for r in rows]
