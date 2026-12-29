"""Paramètres persistants et protection par mot de passe administrateur."""
import hashlib
import hmac
import json
import os
from pathlib import Path

DEFAULTS = {
    "roots": [],
    "central": str(Path.home() / "Cyber 208 - Films Et Séries"),
    "extensions": [".mp4", ".mkv", ".avi", ".mov", ".wmv", ".m4v", ".mpeg", ".mpg", ".ts",
                   ".webm", ".flv", ".m2ts", ".3gp"],
    "film_template": "Films/{titre}",
    "series_template": "Séries/{serie}/Saison {saison:02d}",
    "aliases": {},              # {"titre recherché": "autre nom du fichier"}
    "duplicate_rule": "titre",  # "titre" ou "contenu" (SHA-256)
    "workers": 1,
    "speed_limit_mb": 0,        # 0 = illimité
    "subtitles": True,
    "notifications": True,
    "device_folder": "Cyber 208",
    "admin_hash": "",
}


class Config:
    def __init__(self, db):
        self.db = db
        self.values = json.loads(json.dumps(DEFAULTS))
        for row in db.query("SELECT name,value FROM settings"):
            self.values[row["name"]] = json.loads(row["value"])

    def __getitem__(self, name):
        return self.values[name]

    def __setitem__(self, name, value):
        self.values[name] = value
        self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (name, json.dumps(value)))

    def set_password(self, password: str):
        if not password:
            self["admin_hash"] = ""
            return
        salt = os.urandom(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
        self["admin_hash"] = f"{salt.hex()}${digest.hex()}"

    def check_password(self, password: str) -> bool:
        if not self["admin_hash"]:
            return True
        salt, digest = self["admin_hash"].split("$")
        test = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000)
        return hmac.compare_digest(test.hex(), digest)
