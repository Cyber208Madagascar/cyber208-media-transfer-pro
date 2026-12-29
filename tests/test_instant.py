import os
import pytest
from cyber208.core import instant
from cyber208.core.folders import folder_payload, season_folder
from cyber208.core.copier import Item, TransferJob
from test_core import env, make  # noqa: F401


@pytest.fixture
def media(env):
    db, cfg, lib, src, tmp = env
    for n in (1, 2):
        make(src / "Prison Break" / "Saison 01" / f"Prison.Break.S01E{n:02d}.mkv")
    make(src / "Prison Break" / "Saison 01" / "Prison.Break.S01E01.srt")
    make(src / "Prison Break" / "Saison 01" / "virus.exe")
    make(src / "Prison Break" / "Saison 02" / "Prison.Break.S02E01.mkv")
    make(src / "Films" / "Éternité.2016.mp4")
    lib.scan()
    return db, cfg, lib, src, tmp, instant.build_index(lib.files(), lib.roots())


def names(result):
    return sorted(e.name for e in result)


def test_everything_syntax(media):
    index = media[-1]
    s = lambda q, **k: names(instant.search(index, q, **k))
    assert s("prison saison 01", kind="dossiers") == ["Saison 01"]
    assert s("eternite") == ["Éternité.2016.mp4"]
    assert s("ext:mp4") == ["Éternité.2016.mp4"]
    assert len(s("s01e01|s02e01")) == 2
    assert s("fichier: break !s01") == ["Prison.Break.S02E01.mkv"]
    assert len(s("*.mkv")) == 3
    assert s("dossier: saison", match_path=False) == ["Saison 01", "Saison 02"]
    assert s("break", match_path=False, kind="dossiers") == ["Prison Break"]
    assert s('"prison break"', kind="dossiers") == ["Prison Break", "Saison 01", "Saison 02"]
    assert s("size:>1gb") == [] and len(s("size:<1mb", kind="fichiers")) == 4
    assert s("break\\saison", kind="dossiers") == ["Saison 01", "Saison 02"]
    assert len(s("")) == len(index)


def test_season_folder_transfer(media):
    db, cfg, lib, src, tmp, index = media
    folder = src / "Prison Break" / "Saison 01"
    files, excluded = folder_payload(folder, lib.roots(), cfg["extensions"])
    assert excluded == 1
    assert [f["rel"] for f in files] == [f"Séries/Prison Break/Saison 01/{n}" for n in
        ("Prison.Break.S01E01.mkv", "Prison.Break.S01E01.srt", "Prison.Break.S01E02.mkv")]
    job = TransferJob(db, [Item(f["path"], f["rel"], f["size"]) for f in files], tmp / "usb")
    assert job.run() == "RÉUSSI"
    assert (tmp / "usb" / "Séries" / "Prison Break" / "Saison 01" / "Prison.Break.S01E02.mkv").is_file()


def test_folder_guards(media):
    db, cfg, lib, src, tmp, index = media
    with pytest.raises(ValueError):
        folder_payload(tmp, lib.roots(), cfg["extensions"])
    eps = [f for f in lib.files() if f["season"] == 1]
    assert season_folder(eps, lib.files()) == str(src / "Prison Break" / "Saison 01")
    make(src / "Prison Break" / "Saison 01" / "Autre.Film.mp4"); lib.scan()
    assert season_folder(eps, lib.files()) is None


def test_speed_large_index():
    root = os.path.abspath("/videos")
    files = [{"path": os.path.join(root, f"Serie {i//200}", f"Saison {i//20%10:02d}", f"ep{i}.mkv"),
              "size": 1, "mtime": 0} for i in range(100_000)]
    index = instant.build_index(files, [root])
    import time
    t = time.perf_counter()
    assert instant.search(index, "serie ep99999")
    elapsed = time.perf_counter() - t
    print(f"\nrecherche sur {len(index)} entrées : {elapsed*1000:.0f} ms")
    assert elapsed < 1.0


def test_season_with_two_copies_keeps_one(media):
    db, cfg, lib, src, tmp, index = media
    make(tmp / "central" / "Saison 01" / "Prison.Break.S01E01.mkv"); lib.scan()
    eps = [f for f in lib.files() if f["season"] == 1]
    assert season_folder(eps, lib.files()) == str(src / "Prison Break" / "Saison 01")
