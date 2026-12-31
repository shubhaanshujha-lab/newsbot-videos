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
import re
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

import requests

import freevoice

from render import ensure_fonts, prepend_intro, render
from render_long import make_thumbnail, render_bulletin, render_join

ROOT = Path(__file__).resolve().parent
UA = {"User-Agent": "NewsBot-VideoWorker/1.0"}
MAX_PER_INSTANCE = int(os.environ.get("MAX_PER_INSTANCE", "6"))  # एक रन में ज़्यादा Shorts = कम रन, कम सेटअप-मिनट
MAX_TOTAL = int(os.environ.get("MAX_TOTAL", "14"))
MUSIC = str(ROOT / "assets" / "music.mp3")
CHUNK = 8 * 1024 * 1024  # लॉन्ग वीडियो 8 MB के टुकड़ों में (होस्टिंग की अपलोड-सीमा से बचने के लिए)


# 🔒 सार्वजनिक लॉग: इंस्टॉल के पते, नाम, टोकन और कोई भी key लॉग में कभी न छपे (repo public है)
_REDACT: list[tuple[str, str]] = []


def _add_redact(val: str, label: str) -> None:
    val = str(val or "").strip()
    if len(val) >= 4 and all(val != v for v, _ in _REDACT):
        _REDACT.append((val, label))
        _REDACT.sort(key=lambda x: -len(x[0]))


def redact(text: str) -> str:
    text = str(text)
    for v, lab in _REDACT:
        if v in text:
            text = text.replace(v, lab)
    text = re.sub(r"(?i)\b(token|key|worker_key|secret|password|api_key)=([^&\s'\"]+)", r"\1=***", text)
    text = re.sub(r"(?i)\b(AIza[0-9A-Za-z_-]{20,}|AQ\.[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z_-]{16,}|gh[pous]_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,})", "***", text)
    return text


class _RedactStream:
    def __init__(self, s):
        self._s = s

    def write(self, t):
        return self._s.write(redact(t))

    def flush(self):
        return self._s.flush()

    def __getattr__(self, k):
        return getattr(self._s, k)


for _k in ("PANEL_URL", "PANEL_WORKER_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "CF_ACCOUNT_ID", "CF_API_TOKEN", "PEXELS_API_KEY"):
    _add_redact(os.environ.get(_k, ""), "***")
sys.stdout = _RedactStream(sys.stdout)
sys.stderr = _RedactStream(sys.stderr)


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), redact(msg), flush=True)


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
            n = len(uniq) + 1
            _add_redact(str(i["token"]), "***")
            _add_redact(u, f"[इंस्टॉल {n}]")
            host = re.sub(r"^https?://", "", u).split("/")[0]
            _add_redact(host, f"[इंस्टॉल {n}]")
            if i.get("name"):
                _add_redact(str(i["name"]), f"इंस्टॉल {n}")
            uniq.append({**i, "bot_url": u, "name": f"इंस्टॉल {n}"})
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


def make_long(inst: dict, job: dict, brand: dict, music: str | None, tmp: str) -> float:
    lid = job["id"]
    out = os.path.join(tmp, f"long{lid}.mp4")
    if job.get("mode") == "join":
        clips = []
        for k, c in enumerate(job.get("clips") or []):
            p = os.path.join(tmp, f"L{lid}_c{k}.mp4")
            if download(c.get("url", ""), p, 80):
                clips.append((p, c.get("headline", "")))
        secs, chapters = render_join(job, brand, out, clips)
    else:
        def fetch_audio(part: dict | None, key: str) -> None:
            if part and part.get("audio"):
                p = os.path.join(tmp, f"L{lid}_{key}.mp3")
                if download(part["audio"], p, 20):
                    part["audio_path"] = p
        fetch_audio(job.get("intro"), "intro")
        bn = job.get("banner") if isinstance(job.get("banner"), dict) else None
        if bn and bn.get("kind") in ("image", "video"):  # नीचे की पट्टी (बैनर)
            bp = os.path.join(tmp, f"L{lid}_banner" + (".mp4" if bn["kind"] == "video" else ""))
            bn["path"] = bp if download(str(bn.get("url", "")), bp, 30 if bn["kind"] == "video" else 10) else ""
        fetch_audio(job.get("outro"), "outro")
        for n, st in enumerate(job.get("stories") or []):
            fetch_audio(st, f"s{n}")
            media = []
            for k, m in enumerate((st.get("media") or [])[:6]):
                kind = "video" if m.get("type") == "video" else "image"
                mp = os.path.join(tmp, f"L{lid}_{n}_{k}" + (".mp4" if kind == "video" else ""))
                if download(m.get("url", ""), mp, 50 if kind == "video" else 15):
                    media.append({"type": kind, "path": mp})
            st["media"] = media
        secs, chapters = render_bulletin(job, brand, out, music)
    try:  # YouTube थंबनेल (नए इंस्टॉल में) — पहली ख़बर की पहली फ़ोटो पर बड़े अक्षर
        photo = None
        for st in job.get("stories") or []:
            photo = next((m["path"] for m in st.get("media") or [] if m.get("type") == "image"), None)
            if photo:
                break
        if not photo and job.get("mode") == "join" and job.get("clips"):
            fr = os.path.join(tmp, f"L{lid}_fr.jpg")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "3", "-i", out, "-frames:v", "1", fr], check=True, timeout=60)
            photo = fr
        th = os.path.join(tmp, f"L{lid}_thumb.jpg")
        make_thumbnail(brand, job.get("thumb_text") or job.get("title", ""), photo, job.get("date", ""), th)
        with open(th, "rb") as f:
            call(inst, "long_thumb", {"id": str(lid)}, files={"thumb": (f"thumb-{lid}.jpg", f, "image/jpeg")}, timeout=60)
    except Exception as e:  # noqa: BLE001  (पुराना इंस्टॉल या फ़ोटो नहीं — वीडियो फिर भी जाए)
        log(f"थंबनेल नहीं बना #{lid}: {e}")
    upload_chunks(inst, lid, out, chapters)
    return secs


def make_epaper(inst: dict, ej: dict) -> int:
    from epaper import render_epaper  # Chrome/Playwright सिर्फ़ ई-पेपर के लिए
    eid, job = ej["id"], ej["job"]
    with tempfile.TemporaryDirectory() as tmp:
        imgs = {}
        for st in job.get("stories") or []:
            if st.get("image"):
                p = os.path.join(tmp, f"e{st['id']}")
                if download(st["image"], p, 15):
                    imgs[str(st["id"])] = p
        for k, ad in enumerate(job.get("ads") or []):
            p = os.path.join(tmp, f"ad{k}")
            if ad.get("image") and download(ad["image"], p, 10):
                ad["path"] = p
        logo = None
        lu = (job.get("brand") or {}).get("logo")
        if lu and download(lu, os.path.join(tmp, "logo"), 5):
            logo = os.path.join(tmp, "logo")
        pdf, thumb = os.path.join(tmp, "ep.pdf"), os.path.join(tmp, "ep.jpg")
        mast = None
        mu = job.get("mast_logo")
        if mu and download(mu, os.path.join(tmp, "mast"), 8):
            mast = os.path.join(tmp, "mast")
        pages = render_epaper(job, pdf, imgs, logo, thumb, mast)
        upload_chunks(inst, eid, pdf, "", action="ep_chunk", field="pdf", extra={"pages": str(pages)})
        files = None
        if os.path.exists(thumb):
            files = {"thumb": ("thumb.jpg", open(thumb, "rb").read(), "image/jpeg")}
        call(inst, "ep_done", {"id": str(eid)}, files=files, timeout=280)
        return pages


def upload_chunks(inst: dict, lid: int, path: str, chapters: str, action: str = "long_chunk", field: str = "video",
                  extra: dict | None = None) -> None:
    """टुकड़ों में भेजें; सर्वर बड़ा टुकड़ा न ले (अपलोड-सीमा) तो टुकड़ा छोटा करते जाएँ"""
    size = os.path.getsize(path)
    chunk, offset, part, tries = CHUNK, 0, 0, 0
    with open(path, "rb") as f:
        while offset < size:
            f.seek(offset)
            data = f.read(chunk)
            last = offset + len(data) >= size
            try:
                call(inst, action, {"id": str(lid), "part": str(part), "offset": str(offset), "last": "1" if last else "",
                                    "chapters": chapters if last else "", **(extra or {})},
                     files={field: (f"{field}-{lid}-{part}.bin", data, "application/octet-stream")}, timeout=600)
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                if chunk > 512 * 1024 and ("upload failed (1)" in msg or "upload failed (2)" in msg or "HTTP 413" in msg or "forbidden" in msg):
                    chunk //= 2
                    continue
                tries += 1
                if tries >= 3:
                    raise
                time.sleep(5)
                continue
            offset += len(data)
            part += 1
            tries = 0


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
        try:
            longs = call(inst, "long_list", timeout=280).get("items", [])
        except Exception as e:  # noqa: BLE001  (पुराने इंस्टॉल में लॉन्ग वीडियो नहीं)
            log(f"[{name}] लॉन्ग वीडियो सूची नहीं मिली: {e}")
            longs = []
        try:
            eps = call(inst, "ep_list", timeout=120).get("items", [])
        except Exception:  # noqa: BLE001  (पुराने इंस्टॉल में ई-पेपर नहीं)
            eps = []
        if not items and not longs and not eps:
            continue
        log(f"[{name}] {len(items)} शॉर्ट, {len(longs)} लॉन्ग वीडियो, {len(eps)} ई-पेपर बनाने हैं")
        for ej in eps:  # ई-पेपर पहले (समय पर पहुँचना ज़रूरी)
            try:
                pages = make_epaper(inst, ej)
                made += 1
                log(f"[{name}] ✔ ई-पेपर #{ej['id']} ({pages} पृष्ठ)")
            except Exception as e:  # noqa: BLE001
                failed += 1
                log(f"[{name}] ✘ ई-पेपर #{ej['id']}: {e}")
                traceback.print_exc(limit=2)
                try:
                    call(inst, "ep_fail", {"id": str(ej["id"]), "msg": str(e)[:250]}, timeout=30)
                except Exception:  # noqa: BLE001
                    pass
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
            banner_cache: dict[str, str] = {}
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
                    if not has_audio and it.get("tts_fallback"):   # Google आवाज़ नहीं बनी → मुफ़्त edge-tts
                        has_audio = freevoice.make(it.get("narration", ""), it.get("tts_fallback"), audio,
                                                   log=lambda m: log(f"[{name}] #{vid} {m}"))
                    # कई फ़ोटो/क्लिप (नए इंस्टॉल भेजते हैं); पुराने इंस्टॉल में सिर्फ़ 'image'
                    media = []
                    for k, m in enumerate((it.get("media") or [])[:8]):
                        kind = "video" if m.get("type") == "video" else "image"
                        mp = os.path.join(tmp, f"m{vid}_{k}" + (".mp4" if kind == "video" else ""))
                        if download(m.get("url", ""), mp, 50 if kind == "video" else 15):
                            media.append({"type": kind, "path": mp, "sym": bool(m.get("symbolic"))})
                    # नीचे की पट्टी (बैनर) — एक ही बैनर कई Shorts में हो तो एक बार ही डाउनलोड
                    bl_ = it.get("banners") if isinstance(it.get("banners"), list) and it.get("banners") else [it.get("banner")]
                    for bn in bl_[:3]:  # कई पट्टियाँ हों तो सब (बारी-बारी लगेंगी)
                        if not (isinstance(bn, dict) and bn.get("kind") in ("image", "video")):
                            continue
                        u = str(bn.get("url", ""))
                        if u not in banner_cache:
                            bp = os.path.join(tmp, f"banner{len(banner_cache)}" + (".mp4" if bn["kind"] == "video" else ""))
                            banner_cache[u] = bp if download(u, bp, 30 if bn["kind"] == "video" else 10) else ""
                        bn["path"] = banner_cache[u]
                        if not bn["path"]:
                            log(f"[{name}] #{vid} बैनर फ़ाइल नहीं मिली — उसके बिना")
                    secs = render(it, brand, out, photo if has_photo else None, audio if has_audio else None, music,
                                  media=media or None)
                    intro = it.get("intro") or {}
                    ip = os.path.join(tmp, f"i{vid}.mp4")
                    if intro.get("url") and download(intro["url"], ip, 25):
                        try:  # संवाददाता की क्लिप शुरुआत में
                            out2 = os.path.join(tmp, f"v{vid}_i.mp4")
                            secs = prepend_intro(ip, out, out2, brand, intro.get("by", ""))
                            out = out2
                        except Exception as e:  # noqa: BLE001
                            log(f"[{name}] #{vid} क्लिप नहीं जुड़ी: {e}")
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
            for lj in longs:
                try:
                    secs = make_long(inst, lj, brand, music, tmp)
                    made += 1
                    log(f"[{name}] ✔ लॉन्ग #{lj['id']} ({secs / 60:.1f} मिनट)")
                except Exception as e:  # noqa: BLE001
                    failed += 1
                    log(f"[{name}] ✘ लॉन्ग #{lj['id']}: {e}")
                    traceback.print_exc(limit=1)
                    try:
                        call(inst, "long_fail", {"id": str(lj["id"]), "msg": str(e)[:250]}, timeout=30)
                    except Exception:  # noqa: BLE001
                        pass
    log(f"पूरा: {made} बने, {failed} नहीं बने")
    return 0


if __name__ == "__main__":
    sys.exit(main())
