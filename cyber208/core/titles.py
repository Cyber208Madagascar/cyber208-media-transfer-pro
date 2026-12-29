"""Reconnaissance des titres, années, saisons et épisodes à partir des noms de fichiers."""
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

NOISE = set("""480p 576p 720p 1080p 2160p 4k uhd hdr bluray brrip bdrip webrip webdl web dl
hdtv dvdrip dvdscr hdrip x264 x265 h264 h265 hevc avc aac ac3 dts xvid divx vf vff vfq vostfr
truefrench french multi subfrench proper repack remux""".split())
ROMAN = {"ii": "2", "iii": "3", "iv": "4", "vi": "6", "vii": "7", "viii": "8", "ix": "9"}
LINKERS = {"and", "et"}

EPISODE = [
    re.compile(r"(?i)(?<![a-z0-9])s(\d{1,2})[ ._-]?e(\d{1,3})(?:-?e(\d{1,3}))?(?![0-9])"),
    re.compile(r"(?i)(?<![a-z0-9])(\d{1,2})x(\d{2,3})(?![0-9])"),
]
SEASON_DIR = re.compile(r"(?i)^(?:saison|season|s)[ ._-]*(\d{1,2})$")
EPISODE_ONLY = re.compile(r"(?i)^(?:(?:episode|épisode|ep|e)[ ._-]*)?(\d{1,3})(?![0-9])")


@dataclass
class Media:
    kind: str                 # "film" ou "serie"
    title: str
    key: str
    year: int | None = None
    season: int | None = None
    episode: int | None = None
    episode_end: int | None = None


def normalize(text: str) -> str:
    """Forme de comparaison : sans accents, casse ni ponctuation ; II == 2 ; & == et == and."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"['’]", "", text).replace("&", " and ")
    words = re.findall(r"[^\W_]+", text)
    return " ".join(ROMAN.get(w, w) for w in words if w not in LINKERS)


def split_year(text: str):
    """Sépare le titre lisible de l'année et des mentions techniques."""
    text = re.sub(r"[._]+", " ", text)
    text = re.sub(r"\[[^\]]*\]", " ", text)
    words = text.split()
    year = None
    for i in range(len(words) - 1, 0, -1):  # jamais le 1er mot : « 1917 », « 2012 »
        m = re.fullmatch(r"[(\[]?((?:19|20)\d{2})[)\]]?", words[i])
        if m:
            year, words = int(m.group(1)), words[:i]
            break
    for i, word in enumerate(words):
        if i and word.lower().strip("()-") in NOISE:
            words = words[:i]
            break
    return " ".join(words).strip(" -()"), year


def parse(path) -> Media:
    path = Path(path)
    stem = path.stem
    parents = [p.name for p in list(path.parents)[:3]]
    season_dir = SEASON_DIR.match(parents[0]) if parents else None

    for pattern in EPISODE:
        m = pattern.search(stem)
        if m:
            title, year = split_year(stem[: m.start()].rstrip(" ._-"))
            if not title:
                title, year = _title_from_parents(parents)
            end = m.group(3) if pattern is EPISODE[0] else None
            return Media("serie", title or stem, normalize(title or stem), year,
                         int(m.group(1)), int(m.group(2)), int(end) if end else None)

    if season_dir:
        m = EPISODE_ONLY.match(stem)
        title, year = _title_from_parents(parents)
        if m and title:
            return Media("serie", title, normalize(title), year,
                         int(season_dir.group(1)), int(m.group(1)))

    title, year = split_year(stem)
    title = title or stem
    return Media("film", title, normalize(title), year)


def _title_from_parents(parents):
    for name in parents:
        if name and not SEASON_DIR.match(name):
            return split_year(name)
    return "", None


def parse_query(query: str):
    """« Avatar 2 (2022) » -> (clé, année)."""
    title, year = split_year(query.strip())
    return normalize(title or query), year
