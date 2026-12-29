"""Détection des volumes. Les téléphones MTP n'ont pas de lettre de lecteur : non gérés."""
import os
import sys

import psutil


def _label(mount):
    if sys.platform == "win32":
        import ctypes
        buf = ctypes.create_unicode_buffer(261)
        if ctypes.windll.kernel32.GetVolumeInformationW(mount, buf, 261, None, None, None, None, 0):
            return buf.value
    return os.path.basename(mount.rstrip("\\/"))


def list_volumes() -> list:
    out = []
    for p in psutil.disk_partitions(all=False):
        if "cdrom" in p.opts or not p.fstype or p.fstype == "squashfs" or p.mountpoint.startswith(("/snap", "/boot")):
            continue
        try:
            usage = psutil.disk_usage(p.mountpoint)
        except OSError:
            continue  # lecteur de cartes vide, etc.
        removable = "removable" in p.opts or p.mountpoint.startswith(("/media", "/run/media"))
        out.append({"mount": p.mountpoint, "name": _label(p.mountpoint) or
                    ("Clé / carte amovible" if removable else "Disque local"),
                    "fstype": p.fstype, "total": usage.total, "free": usage.free,
                    "used": usage.used, "removable": removable})
    return sorted(out, key=lambda v: (not v["removable"], v["mount"]))
