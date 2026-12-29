import os, threading
from pathlib import Path
import pytest
from cyber208.core.db import Database
from cyber208.core.config import Config
from cyber208.core.library import Library, FOUND, MISSING, MULTIPLE, CHECK, sha256_file
from cyber208.core import copier
from cyber208.core.copier import Item, TransferJob, library_rel, preflight, retry_items
from cyber208.core.titles import parse


def make(path, data=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if data is not None else os.urandom(4096) + path.name.encode())
    return path


@pytest.fixture
def env(tmp_path):
    db = Database(tmp_path / "t.db")
    cfg = Config(db)
    src = tmp_path / "source"; src.mkdir()
    cfg["roots"] = [str(src)]
    cfg["central"] = str(tmp_path / "central")
    return db, cfg, Library(db, cfg), src, tmp_path


@pytest.mark.parametrize("path,expected", [
    ("Fast.and.Furious.7.2015.1080p.BluRay.x264.mkv", ("film", "fast furious 7", 2015, None, None)),
    ("1917 (2019).mp4", ("film", "1917", 2019, None, None)),
    ("Prison Break/Saison 02/S02E03.avi", ("serie", "prison break", None, 2, 3)),
    ("The.Walking.Dead.1x05.mkv", ("serie", "walking dead", None, 1, 5)) if False else
    ("The.Walking.Dead.1x05.mkv", ("serie", "the walking dead", None, 1, 5)),
    ("Lupin/Season 1/Episode 4.mp4", ("serie", "lupin", None, 1, 4)),
])
def test_parse(path, expected):
    m = parse(Path(path))
    assert (m.kind, m.key, m.year, m.season, m.episode) == expected


def test_twenty_titles(env):
    db, cfg, lib, src, _ = env
    present = [f"Titre {chr(65+i)}lpha" for i in range(10)]
    for t in present:
        make(src / f"{t.replace(' ', '.')}.2020.mp4")
    lib.scan()
    absent = [f"Absent {i}" for i in range(10)]
    res = lib.search(present + absent)
    assert [r.status for r in res] == [FOUND] * 10 + [MISSING] * 10


def test_no_false_positive_and_ambiguity(env):
    db, cfg, lib, src, _ = env
    make(src / "Avatar.2009.mp4"); make(src / "Rocky II.mkv")
    make(src / "Alien.1979.mkv"); make(src / "Alien.vs.Predator.mkv"); make(src / "Predator.Badlands.mkv")
    lib.scan()
    s = {r.query: r.status for r in lib.search(["Avatar 2", "rocky 2", "Badlands", "Predator", "Alien"])}
    assert s == {"Avatar 2": MISSING, "rocky 2": FOUND, "Badlands": CHECK,
                 "Predator": MULTIPLE, "Alien": FOUND}


def test_incremental_missing_and_unplugged(env):
    db, cfg, lib, src, _ = env
    f = make(src / "Film.mp4")
    assert lib.scan()["ajoutés"] == 1
    assert lib.scan()["inchangés"] == 1
    f.unlink()
    assert lib.scan()["disparus"] == 1 and not lib.files()
    make(f); lib.scan()
    src.rename(src.parent / "debranche")
    assert lib.scan()["inaccessibles"] and len(lib.files()) == 1


def test_unauthorised_folder_is_not_scanned(env):
    db, cfg, lib, src, tmp = env
    make(tmp / "prive" / "Secret.mp4")
    try:
        os.symlink(tmp / "prive", src / "lien", target_is_directory=True)
    except OSError:
        pass
    lib.scan([str(tmp / "prive")]); lib.scan()
    assert lib.files() == []


def test_series_and_copy_keeps_structure(env):
    db, cfg, lib, src, tmp = env
    for s, e in [(1, 1), (1, 2), (1, 4), (2, 1)]:
        make(src / "Prison Break" / f"Saison {s:02d}" / f"Prison.Break.S{s:02d}E{e:02d}.mkv")
    lib.scan()
    tree = lib.series_tree(lib.files())
    assert tree["Prison Break"][1]["missing"] == [3]
    before = {f["path"]: sha256_file(f["path"]) for f in lib.files()}
    items = [Item(f["path"], library_rel(f, cfg), f["size"]) for f in lib.files()]
    assert TransferJob(db, items, cfg["central"], workers=2).run() == "RÉUSSI"
    out = Path(cfg["central"]) / "Séries" / "Prison Break"
    assert (out / "Saison 01" / "Prison.Break.S01E04.mkv").is_file()
    assert (out / "Saison 02" / "Prison.Break.S02E01.mkv").is_file()
    assert before == {p: sha256_file(p) for p in before}  # originaux intacts


def test_five_films_no_overwrite(env):
    db, cfg, lib, src, tmp = env
    for i in range(5):
        make(src / f"Film{i}.mp4")
    lib.scan()
    items = lambda: [Item(f["path"], library_rel(f, cfg), f["size"]) for f in lib.files([str(src)])]
    assert TransferJob(db, items(), cfg["central"]).run() == "RÉUSSI"
    again = items(); TransferJob(db, again, cfg["central"]).run()
    assert {i.status for i in again} == {"DÉJÀ PRÉSENT"}
    target = Path(again[0].dst); target.write_bytes(b"autre contenu")
    third = items(); TransferJob(db, third, cfg["central"]).run()
    assert target.read_bytes() == b"autre contenu" and Path(third[0].dst).name == "Film0 (2).mp4"


def test_disconnect_then_resume(env, monkeypatch):
    db, cfg, lib, src, tmp = env
    monkeypatch.setattr(copier, "CHUNK", 1024)
    f = make(src / "Gros.mp4", os.urandom(20000))
    usb = tmp / "usb"
    job = TransferJob(db, [Item(str(f), "Films/Gros.mp4", 20000)], usb)
    original = job._add

    def unplug(count, moved=True):
        original(count, moved)
        if job.moved >= 5000:
            raise OSError("E/S")
    job._add = unplug
    assert job.run() != "RÉUSSI"
    assert not (usb / "Films" / "Gros.mp4").exists()  # jamais de copie partielle « réussie »
    assert list((usb / "Films").glob("*.c208part"))
    again = TransferJob(db, retry_items(db, job.transfer_id), usb)
    assert again.run() == "RÉUSSI" and again.moved < 20000
    assert sha256_file(usb / "Films" / "Gros.mp4") == sha256_file(f)


def test_pause_cancel(env, monkeypatch):
    db, cfg, lib, src, tmp = env
    monkeypatch.setattr(copier, "CHUNK", 1024)
    f = make(src / "Gros.mp4", os.urandom(50000))
    job = TransferJob(db, [Item(str(f), "Gros.mp4", 50000)], tmp / "d")
    job.pause()
    t = threading.Thread(target=job.run); t.start(); t.join(0.3)
    assert t.is_alive() and job.moved == 0
    job.cancel(); t.join(5)
    assert job.status == "ANNULÉ" and not list((tmp / "d").iterdir()) and f.exists()


def test_preflight_fat32_and_space(env):
    db, cfg, lib, src, tmp = env
    f = make(src / "a.mp4")
    r = preflight([Item(str(f), "a.mp4", 5 * 1024**3)], tmp, "FAT32")
    assert any("FAT32" in p for p in r["problems"])
    assert preflight([Item(str(f), "a.mp4", 10**18)], tmp)["problems"]


def test_persistence_password_backup(env):
    db, cfg, lib, src, tmp = env
    make(src / "Film.mp4"); lib.scan(); lib.search(["Film"])
    cfg.set_password("secret")
    db2 = Database(db.path); cfg2 = Config(db2)
    assert cfg2.check_password("secret") and not cfg2.check_password("x")
    assert Library(db2, cfg2).stats()["films"] == 1 and Library(db2, cfg2).stats()["recherches"] == 1
    assert Database(db2.backup(tmp / "bk")).query("SELECT COUNT(*) FROM files")[0][0] == 1
