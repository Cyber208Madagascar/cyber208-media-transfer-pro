"""Base SQLite locale. Une connexion par opération : sûr entre threads."""
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS files(
  path TEXT PRIMARY KEY, root TEXT, name TEXT, size INTEGER, mtime REAL, added TEXT,
  kind TEXT, title TEXT, key TEXT, year INTEGER, season INTEGER, episode INTEGER,
  episode_end INTEGER, sha256 TEXT, present INTEGER DEFAULT 1);
CREATE INDEX IF NOT EXISTS ix_files_key ON files(key);
CREATE INDEX IF NOT EXISTS ix_files_size ON files(size);
CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS searches(id INTEGER PRIMARY KEY, ts TEXT, query TEXT,
  found INTEGER, total INTEGER);
CREATE TABLE IF NOT EXISTS transfers(id INTEGER PRIMARY KEY, ts TEXT, dest TEXT,
  total_bytes INTEGER, duration REAL, status TEXT, errors TEXT);
CREATE TABLE IF NOT EXISTS transfer_items(id INTEGER PRIMARY KEY, transfer_id INTEGER,
  src TEXT, rel TEXT, dst TEXT, size INTEGER, status TEXT, sha256 TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS oplog(id INTEGER PRIMARY KEY, ts TEXT, level TEXT, message TEXT);
"""


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def data_dir() -> Path:
    base = os.environ.get("CYBER208_DATA")
    if not base:
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
        base = str(Path(local) / "CYBER208" / "MediaTransferPro")
    path = Path(base)
    path.mkdir(parents=True, exist_ok=True)
    return path


class Database:
    def __init__(self, path=None):
        self.path = Path(path) if path else data_dir() / "cyber208.db"
        with self.connect() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        try:
            with c:
                yield c
        finally:
            c.close()

    def query(self, sql, args=()):
        with self.connect() as c:
            return c.execute(sql, args).fetchall()

    def execute(self, sql, args=()):
        with self.connect() as c:
            return c.execute(sql, args).lastrowid

    def log(self, message, level="INFO"):
        self.execute("INSERT INTO oplog(ts,level,message) VALUES(?,?,?)", (now(), level, message))

    def recover(self):
        """Au démarrage : un transfert resté 'EN COURS' a été interrompu."""
        self.execute("UPDATE transfers SET status='INTERROMPU' WHERE status='EN COURS'")
        self.execute("UPDATE transfer_items SET status='INTERROMPU' WHERE status='EN ATTENTE'")

    def backup(self, folder=None, keep=10) -> Path:
        folder = Path(folder) if folder else self.path.parent / "sauvegardes"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"cyber208_{datetime.now():%Y%m%d_%H%M%S_%f}.db"
        source, dest = sqlite3.connect(self.path), sqlite3.connect(target)
        try:
            source.backup(dest)
        finally:
            source.close()
            dest.close()
        for old in sorted(folder.glob("cyber208_*.db"))[:-keep]:
            old.unlink()  # uniquement nos anciennes sauvegardes
        return target
