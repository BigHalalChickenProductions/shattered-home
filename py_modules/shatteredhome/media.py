"""Shattered Home's Media page, from the files: your screenshots (when Steam's own list is not there) and game recordings.

Screenshots: ~/.local/share/Steam/userdata/<account>/760/remote/<appid>/screenshots/*.jpg (thumbnails/ beside them).
Recordings (clips you saved): .../userdata/<account>/gamerecordings/clips/clip_<appid>_<YYYYMMDD>_<HHMMSS>/, with a
thumbnail picture in the folder. Pictures go to the page as data: URLs (thumbnails small; one full picture at a time).
"""
from __future__ import annotations

import base64
import datetime
import glob
import os
import re

MAX_ITEMS = 600
MAX_FULL_BYTES = 12 * 1024 * 1024


def _userdata(home: str) -> list[str]:
    roots = [os.path.join(home, ".local", "share", "Steam", "userdata"), os.path.join(home, ".steam", "steam", "userdata")]
    seen, out = set(), []
    for root in roots:
        for d in glob.glob(os.path.join(root, "*")):
            real = os.path.realpath(d)
            if real not in seen and os.path.isdir(d) and os.path.basename(d).isdigit() and os.path.basename(d) != "0":
                seen.add(real)
                out.append(d)
    return out


def _data_url(path: str, limit: int) -> str | None:
    try:
        if os.path.getsize(path) > limit:
            return None
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    kind = "image/png" if path.lower().endswith(".png") else "image/jpeg"
    return f"data:{kind};base64,{base64.b64encode(data).decode()}"


def screenshots(home: str) -> list[dict]:
    items = []
    for user in _userdata(home):
        for shot in glob.glob(os.path.join(user, "760", "remote", "*", "screenshots", "*.jpg")):
            app = os.path.basename(os.path.dirname(os.path.dirname(shot)))
            try:
                created = int(os.path.getmtime(shot))
            except OSError:
                continue
            items.append({"kind": "shot", "appId": int(app) if app.isdigit() else 0, "created": created, "path": shot})
    items.sort(key=lambda i: i["created"], reverse=True)
    items = items[:MAX_ITEMS]
    for item in items:
        thumb = os.path.join(os.path.dirname(item["path"]), "thumbnails", os.path.basename(item["path"]))
        item["thumb"] = _data_url(thumb, 400_000) if os.path.isfile(thumb) else None
    return items


_CLIP = re.compile(r"^clip_(\d+)_(\d{8})_(\d{6})$")


def recordings(home: str) -> list[dict]:
    items = []
    for user in _userdata(home):
        for folder in glob.glob(os.path.join(user, "gamerecordings", "clips", "clip_*")):
            m = _CLIP.match(os.path.basename(folder))
            if not m or not os.path.isdir(folder):
                continue
            try:
                created = int(datetime.datetime.strptime(m.group(2) + m.group(3), "%Y%m%d%H%M%S").timestamp())
            except ValueError:
                created = int(os.path.getmtime(folder))
            pictures = sorted(glob.glob(os.path.join(folder, "*.jpg")) + glob.glob(os.path.join(folder, "*.png"))
                              + glob.glob(os.path.join(folder, "*", "*.jpg")), key=lambda p: ("thumb" not in p.lower(), p))
            items.append({"kind": "clip", "appId": int(m.group(1)), "created": created, "path": folder,
                          "thumb": _data_url(pictures[0], 600_000) if pictures else None})
    items.sort(key=lambda i: i["created"], reverse=True)
    return items[:MAX_ITEMS]


def full_picture(home: str, path: str) -> str | None:
    """One screenshot, whole, for the viewer (only files under the Steam userdata folders)."""
    real = os.path.realpath(path)
    if not any(real.startswith(os.path.realpath(u) + os.sep) for u in _userdata(home)):
        return None
    return _data_url(real, MAX_FULL_BYTES)


def delete_screenshot(home: str, path: str) -> bool:
    """Deletes one screenshot file and its thumbnail (only a .jpg/.png in a Steam screenshots folder)."""
    real = os.path.realpath(path)
    inside = any(real.startswith(os.path.realpath(os.path.join(u, "760", "remote")) + os.sep) for u in _userdata(home))
    if not inside or os.path.basename(os.path.dirname(real)) != "screenshots" or not real.lower().endswith((".jpg", ".png")):
        return False
    try:
        os.remove(real)
    except OSError:
        return False
    thumb = os.path.join(os.path.dirname(real), "thumbnails", os.path.basename(real))
    try:
        if os.path.isfile(thumb):
            os.remove(thumb)
    except OSError:
        pass
    return True
