"""
NewsBot वीडियो-वर्कर (GitHub Actions पर चलता है)

1. लाइसेंस पैनल से उन ग्राहकों की सूची लेता है जिनके प्लान में वीडियो है
   (PANEL_URL + PANEL_WORKER_KEY), साथ में EXTRA_INSTANCES (जैसे आपका अपना पोर्टल)
2. हर इंस्टॉल के videos.php से बनाने वाले वीडियो लेता है
3. render.py से वीडियो बनाकर वापस उसी इंस्टॉल पर भेजता है → वहाँ से Telegram पर

लॉग में ग्राहकों के URL या टोकन नहीं छपते।
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

import requests

from render import ensure_fonts, render

ROOT = Path(__file__).resolve().parent
UA = {"User-Agent": "NewsBot-VideoWorker/1.0"}
MAX_PER_INSTANCE = int(os.environ.get("MAX_PER_INSTANCE", "3"))
MAX_TOTAL = int(os.environ.get("MAX_TOTAL", "12"))
MUSIC = str(ROOT / "assets" / "music.mp3")


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def instances() -> list[dict]:
    out: list[dict] = []
    panel, key = os.environ.get("PANEL_URL", "").rstrip("/"), os.environ.get("PANEL_WORKER_KEY", "")
    if panel and key:
        try:
            r = requests.post(f"{panel}/api.php", data={"action": "video_jobs", "worker_key": key}, headers=UA, timeout=30)
            r.raise_for_status()
            out += r.json().get("jobs", [])
        except Exception as e:  # noqa: BLE001
            log(f"पैनल से सूची नहीं मिली: {type(e).__name__}")
    extra = os.environ.get("EXTRA_INSTANCES", "").strip()
    if extra:
        try:
            out += json.loads(extra)
        except json.JSONDecodeError:
            log("EXTRA_INSTANCES सही JSON नहीं है")
    seen, uniq = set(), []
    for i in out:
        u = str(i.get("bot_url", "")).rstrip("/")
        if u and i.get("token") and u not in seen:
            seen.add(u)
            uniq.append({**i, "bot_url": u})
    return uniq


def download(url: str, path: str, max_mb: int = 25) -> bool:
    if not url:
        return False
    try:
        with requests.get(url, headers=UA, timeout=60, stream=True) as r:
            r.raise_for_status()
            size = 0
            with open(path, "wb") as f:
                for chunk in r.iter_content(65536):
                    size += len(chunk)
                    if size > max_mb * 1024 * 1024:
                        return False
                    f.write(chunk)
        return size > 1000
    except Exception:  # noqa: BLE001
        return False


def call(inst: dict, action: str, data: dict | None = None, files=None, timeout: int = 240) -> dict:
    r = requests.post(f"{inst['bot_url']}/videos.php", data={"action": action, "token": inst["token"], **(data or {})},
                      files=files, headers=UA, timeout=timeout)
    try:
        j = r.json()
    except ValueError:
        j = {"ok": False, "error": f"HTTP {r.status_code}"}
    if r.status_code != 200 or not j.get("ok"):
        raise RuntimeError(j.get("error") or f"HTTP {r.status_code}")
    return j


def main() -> int:
    ensure_fonts()
    insts = instances()
    log(f"{len(insts)} इंस्टॉल में वीडियो सुविधा")
    made = failed = 0
    for n, inst in enumerate(insts, 1):
        name = inst.get("name") or f"#{n}"
        if made >= MAX_TOTAL:
            log("इस बार की कुल सीमा पूरी, बाकी अगली बार")
            break
        try:
            j = call(inst, "list", {"limit": str(MAX_PER_INSTANCE)})
        except Exception as e:  # noqa: BLE001
            log(f"[{name}] सूची नहीं मिली: {e}")
            continue
        items, brand = j.get("items", []), j.get("brand", {})
        if not items:
            continue
        log(f"[{name}] {len(items)} वीडियो बनाने हैं")
        with tempfile.TemporaryDirectory() as tmp:
            logo = os.path.join(tmp, "logo.png")
            if brand.get("logo") and download(brand["logo"], logo, 5):
                brand["logo_path"] = logo
            # संगीत: डैशबोर्ड से चुना (URL), 'none' = बिना संगीत, नहीं तो वर्कर का assets/music.mp3
            music = MUSIC
            if brand.get("music") == "none":
                music = None
            elif brand.get("music"):
                mpath = os.path.join(tmp, "music.mp3")
                music = mpath if download(brand["music"], mpath, 15) else MUSIC
            for it in items:
                if made >= MAX_TOTAL:
                    break
                vid = it["id"]
                try:
                    photo = os.path.join(tmp, f"p{vid}")
                    audio = os.path.join(tmp, f"a{vid}.mp3")
                    out = os.path.join(tmp, f"v{vid}.mp4")
                    has_photo = download(it.get("image", ""), photo)
                    has_audio = download(it.get("audio", ""), audio)
                    # कई फ़ोटो/क्लिप (नए इंस्टॉल भेजते हैं); पुराने इंस्टॉल में सिर्फ़ 'image'
                    media = []
                    for k, m in enumerate((it.get("media") or [])[:8]):
                        kind = "video" if m.get("type") == "video" else "image"
                        mp = os.path.join(tmp, f"m{vid}_{k}" + (".mp4" if kind == "video" else ""))
                        if download(m.get("url", ""), mp, 50 if kind == "video" else 15):
                            media.append({"type": kind, "path": mp})
                    secs = render(it, brand, out, photo if has_photo else None, audio if has_audio else None, music,
                                  media=media or None)
                    with open(out, "rb") as f:
                        call(inst, "upload", {"id": str(vid)}, files={"video": (f"news-{vid}.mp4", f, "video/mp4")}, timeout=600)
                    made += 1
                    log(f"[{name}] ✔ #{vid} ({secs:.0f} सेकंड{', आवाज़' if has_audio else ''})")
                except Exception as e:  # noqa: BLE001
                    failed += 1
                    log(f"[{name}] ✘ #{vid}: {e}")
                    traceback.print_exc(limit=1)
                    try:
                        call(inst, "fail", {"id": str(vid), "msg": str(e)[:250]}, timeout=30)
                    except Exception:  # noqa: BLE001
                        pass
    log(f"पूरा: {made} बने, {failed} नहीं बने")
    return 0


if __name__ == "__main__":
    sys.exit(main())
