"""NewsBot: 3D-लुक (template = "scenic_3d") और असली जैसा (template = "scenic_real") ढाँचा — glovis-in/gv-studio-worker के scenic.py से।

हर दृश्य की पंक्ति से एक पूरी-स्क्रीन (9:16) तस्वीर बनती है, उस पर धीमी हलचल (ज़ूम/पैन), ऊपर शीर्षक-कार्ड, नीचे बोले जा रहे
शब्दों के कैप्शन, और वही आवाज़ + संगीत जो फ्लैट 2D एक्सप्लेनर में है। सब मुफ़्त रास्तों से:

  दृश्य का अंग्रेज़ी विवरण (prompt): AI कुंजी (ANTHROPIC/GEMINI/GROQ) → Cloudflare Workers AI (मुफ़्त सीमा) → Pollinations (बिना कुंजी)
                                    → कुछ न मिले तो पंक्ति ही।
  तस्वीर: imgguard.py — Cloudflare FLUX.2 klein (CF_ACCOUNT_ID + CF_API_TOKEN, रोज़ 10,000 मुफ़्त neurons), हर चित्र की
         मुफ़्त AI जाँच (कटे सिर/गलत अंग/लिखावट), खराब हो तो दोबारा, फिर भी खराब तो ब्रांड रंग।
  असली क्लिप (सिर्फ़ realistic): Pexels (PEXELS_API_KEY, मुफ़्त) से खड़ा वीडियो; न मिले तो असली जैसी तस्वीर।

Pexels की क्लिप लगे तो कैप्शन में "वीडियो: Pexels" जुड़ता है (उनकी शर्त)।
"""
import crime_video
import base64, json, os, re, subprocess, time
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import flat2d_news as flat2d
import strips
import imgguard

W, H, FPS = 1080, 1920, 30
FONTS = flat2d.FONTS
UA = {"User-Agent": "GlobalVisionStudio/1.0"}

STYLE = {
    "3d": ("stylised 3D animated feature film still, high quality CGI, soft rounded shapes, friendly Indian characters with warm brown skin "
           "in everyday Indian clothes, smooth materials, warm cinematic lighting, vibrant colours, Indian setting"),
    "real": ("photorealistic documentary photograph, natural light, true colours, shallow depth of field, 35mm lens, "
             "everyday Indian setting and ordinary Indian people in everyday Indian clothes"),
    "flat": ("premium flat 2D vector illustration from a professional motion graphics studio, editorial explainer style, clean geometric "
             "shapes, smooth solid colours, soft long shadows, layered foreground and detailed background for depth, bold harmonious palette, "
             "expressive friendly Indian characters, Indian setting"),
}
# बनावट के नियम (कम और पूरे लोग, सादी सतहें) imgguard.py में हैं — तीनों वीडियो-मेकर में एक-से

PROMPT_SYSTEM = """You turn the scene lines of a short Hindi explainer reel into image prompts.
For EVERY scene index write:
- "prompt": one English sentence (max 45 words) describing a single concrete picture that shows exactly what that line is about
  (the real objects, place, people and action), set in everyday India (towns, villages, offices, shops, schools of India).
  People must be ordinary, generic, respectfully shown. Show at most one or two people, whole and clearly separated (never crowds,
  queues or groups); when the idea can be shown through a place or objects alone, show no people at all.
  Describe only what is visible; do not mention signs, writing, screens' content, flags or logos at all.
- "query": 2 to 4 plain English words to search a stock-video library for the same idea (e.g. "farmer using smartphone").
Different scenes must show different pictures. Return ONLY JSON: {"v":[{"i":0,"prompt":"...","query":"..."}, ...]}"""


# ------------------------------------------------------------------ दृश्य-विवरण (prompt)
def _cf_ok() -> bool:
    return bool(os.environ.get("CF_ACCOUNT_ID", "").strip() and os.environ.get("CF_API_TOKEN", "").strip())


def _cf_run(model: str, payload: dict, timeout=120) -> dict:
    acct, tok = os.environ["CF_ACCOUNT_ID"].strip(), os.environ["CF_API_TOKEN"].strip()
    r = requests.post(f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/{model}",
                      headers={"Authorization": "Bearer " + tok}, json=payload, timeout=timeout)
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
    j = r.json()
    if not j.get("success", True):
        raise RuntimeError(str(j.get("errors"))[:200])
    return j.get("result") or {}


def _json_from(txt: str) -> dict:
    txt = re.sub(r"^```(?:json)?|```$", "", (txt or "").strip(), flags=re.M).strip()
    a, b = txt.find("{"), txt.rfind("}")
    return json.loads(txt[a:b + 1]) if 0 <= a < b else {}


def _ask_free(system: str, prompt: str, log=print) -> dict:
    """पहले मौजूदा AI कुंजियाँ, फिर Cloudflare (मुफ़्त सीमा), फिर Pollinations (बिना कुंजी)।"""
    import illustrate
    if illustrate.has_key():
        raw = illustrate._ask(system, prompt, log)
        if raw:
            return raw
    if _cf_ok():
        # Mistral Small पहले: अच्छा JSON, और llama-3.3-70b से लगभग चौथाई खर्च
        for m in ("@cf/mistralai/mistral-small-3.1-24b-instruct", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"):
            try:
                res = _cf_run(m, {"messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}], "max_tokens": 3000})
                imgguard.STATS["units"] += float((res.get("usage") or {}).get("neurons") or 0)
                raw = res.get("response")
                raw = raw if isinstance(raw, dict) else _json_from(str(raw))
                if raw:
                    log("दृश्य-विवरण: Cloudflare " + m.split("/")[-1])
                    return raw
            except Exception as e:
                log(f"दृश्य-विवरण: Cloudflare {m} विफल ({str(e)[:120]})")
    try:
        r = requests.post("https://text.pollinations.ai/openai", headers=UA, timeout=120, json={
            "model": "openai", "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"}})
        r.raise_for_status()
        raw = _json_from(r.json()["choices"][0]["message"]["content"])
        if raw:
            log("दृश्य-विवरण: Pollinations")
            return raw
    except Exception as e:
        log(f"दृश्य-विवरण: Pollinations विफल ({str(e)[:120]})")
    return {}


def visual_prompts(lines: list, topic: str, log=print) -> list:
    """lines: हर दृश्य की पंक्ति (हिंदी) → [{"prompt":..., "query":...} या {}, ...]"""
    out = [{} for _ in lines]
    todo = [(i, t) for i, t in enumerate(lines) if t]
    if not todo:
        return out
    raw = _ask_free(PROMPT_SYSTEM, f"Video topic (Hindi): {topic or '-'}\n\nScenes (index: line):\n" +
                    "\n".join(f"{i}: {t}" for i, t in todo), log)
    for it in (raw.get("v") or raw.get("scenes") or []):
        try:
            i = int(it.get("i"))
        except Exception:
            continue
        if 0 <= i < len(out) and str(it.get("prompt") or "").strip():
            out[i] = {"prompt": str(it["prompt"]).strip()[:400], "query": str(it.get("query") or "").strip()[:60]}
    return out


# ------------------------------------------------------------------ तस्वीर और क्लिप
def _save_img(data: bytes, out: str) -> bool:
    try:
        from io import BytesIO
        im = Image.open(BytesIO(data)).convert("RGB")
        if min(im.size) < 256:
            return False
        im.save(out, "JPEG", quality=94)
        return True
    except Exception:
        return False


def gen_image(prompt: str, look: str, seed: int, out: str, log=print) -> str:
    """imgguard: अच्छा मॉडल + नियम + हर चित्र की जाँच + दोबारा। ठीक चित्र बने तो "cloudflare", वरना "" (तब ब्रांड रंग)।
    बिना जाँच वाली सेवा (Pollinations) अब नहीं — खराब चित्र से बेहतर सादी पृष्ठभूमि।"""
    r = imgguard.make(prompt, STYLE[look], seed, 720, 1280, log)
    if r["data"] and _save_img(r["data"], out):
        return "github-cpu" if r.get("local") else ("cloudflare" if r["checked"] else "cloudflare-unchecked")
    return ""


def pexels_clip(query: str, need: float, used: set, out: str, log=print) -> bool:
    key = os.environ.get("PEXELS_API_KEY", "").strip()
    if not key or not query:
        return False
    try:
        r = requests.get("https://api.pexels.com/videos/search", headers={"Authorization": key, **UA}, timeout=60,
                         params={"query": query, "orientation": "portrait", "size": "medium", "per_page": 10})
        r.raise_for_status()
        for v in r.json().get("videos", []):
            if v.get("id") in used or float(v.get("duration") or 0) < min(need, 4):
                continue
            files = [f for f in v.get("video_files", []) if f.get("height") and f.get("width") and f["height"] > f["width"]
                     and f.get("file_type") == "video/mp4" and f["height"] >= 1280]
            if not files:
                continue
            f = min(files, key=lambda f: abs(f["height"] - 1920))
            with requests.get(f["link"], headers=UA, timeout=180, stream=True) as d:
                d.raise_for_status()
                with open(out, "wb") as fh:
                    for chunk in d.iter_content(1 << 16):
                        fh.write(chunk)
            used.add(v.get("id"))
            return True
    except Exception as e:
        log(f"क्लिप: Pexels विफल ({str(e)[:120]})")
    return False


# ------------------------------------------------------------------ अक्षर (हिंदी + अंग्रेज़ी मिलाकर)
_FCACHE = {}


def _font(size: int, weight: int, script: str):
    name = {800: "bold", 700: "semi"}.get(weight, "reg") + ".ttf"   # render.ensure_fonts() वाले पूरे Mukta फ़ॉन्ट
    k = (name, size)
    if k not in _FCACHE:
        _FCACHE[k] = ImageFont.truetype(os.path.join(FONTS, name), size, layout_engine=ImageFont.Layout.RAQM)
    return _FCACHE[k]


def _runs(text: str):
    """देवनागरी और बाकी अक्षरों के टुकड़े (Mukta के दोनों फ़ॉन्ट अलग हैं)।"""
    out = []
    for ch in text:
        dev = "\u0900" <= ch <= "\u097F" or ch in "\u200c\u200d" or (ch == " " and out and out[-1][0] == "dev")
        s = "dev" if dev else "lat"
        if out and out[-1][0] == s:
            out[-1][1] += ch
        else:
            out.append([s, ch])
    return out


def text_w(text: str, size: int, weight: int) -> int:
    return int(sum(_font(size, weight, s).getlength(t) for s, t in _runs(text)))


def draw_text(d: ImageDraw.ImageDraw, x: float, y: float, text: str, size: int, weight: int, fill, anchor_center=False):
    if anchor_center:
        x -= text_w(text, size, weight) / 2
    for s, t in _runs(text):
        f = _font(size, weight, s)
        d.text((x, y), t, font=f, fill=fill)
        x += f.getlength(t)


def wrap(text: str, size: int, weight: int, maxw: int, maxlines: int = 3) -> list:
    words, lines, cur = (text or "").split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if text_w(t, size, weight) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > maxlines:
        lines = lines[:maxlines]
        lines[-1] = lines[-1].rstrip(" ,.।") + "…"
    return lines


def _hex(c: str, a: int = 255):
    c = c.lstrip("#")
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), a)


# ------------------------------------------------------------------ परतें
def overlay(brand: dict, sc: dict, logo: Image.Image) -> Image.Image:
    """एक दृश्य की स्थिर परत: ऊपर ब्रांड-पट्टी, शीर्षक-कार्ड, नीचे गहरी छाया।"""
    o = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(o)
    # ऊपर हल्की छाया + ब्रांड
    for y in range(0, 260):
        d.line([(0, y), (W, y)], fill=(0, 0, 0, int(120 * (1 - y / 260))))
    x = 48
    if logo:
        lg = logo.copy()
        lg.thumbnail((88, 88))
        o.alpha_composite(lg, (x, 46))
        x += lg.width + 20
    draw_text(d, x, 56, brand["name"], 40, 800, (255, 255, 255, 255))
    draw_text(d, x, 104, brand.get("tag", ""), 26, 400, (255, 255, 255, 220))
    # नीचे कैप्शन के लिए छाया
    for y in range(1240, H):
        d.line([(0, y), (W, y)], fill=(0, 0, 0, int(205 * min(1, (y - 1240) / 420))))
    draw_text(d, W / 2, H - 78, brand.get("site", ""), 30, 700, (255, 255, 255, 200), anchor_center=True)
    if brand.get("ai_tag"):   # असली जैसे AI चित्र को असली फ़ोटो न समझा जाए
        tw = text_w(brand["ai_tag"], 26, 700)
        d.rounded_rectangle([W - tw - 76, 50, W - 40, 96], radius=20, fill=(0, 0, 0, 150))
        draw_text(d, W - tw - 58, 54, brand["ai_tag"], 26, 700, (255, 255, 255, 235))
    return o


def headline_card(brand: dict, sc: dict) -> Image.Image:
    """शीर्षक-कार्ड (अलग परत, ताकि अंदर आते हुए हिल सके)।"""
    kind = sc.get("kind")
    big = kind == "title"
    size = 76 if big else 62
    lines = wrap(sc.get("headline", ""), size, 800, W - 200, 3)
    subs = []
    for b in (sc.get("bullets") or [])[:1]:
        subs = wrap(b, 38, 700, W - 200, 2)
    num = sc.get("num")
    hh = 56 + len(lines) * int(size * 1.32) + (16 + len(subs) * 52 if subs else 0) + 40
    card = Image.new("RGBA", (W - 96, hh), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle([0, 0, card.width - 1, hh - 1], radius=36, fill=(255, 255, 255, 236))
    d.rounded_rectangle([0, 0, 18, hh - 1], radius=9, fill=_hex(brand["accent"]))
    y = 46
    if kind == "myth":
        draw_text(d, 52, 14, "मिथक", 28, 800, _hex(brand["c2"]))
    if num:
        draw_text(d, 52, 10, f"{num}.", 32, 800, _hex(brand["accent"]))
    for ln in lines:
        draw_text(d, 52, y, ln, size, 800, _hex(brand["title"]))
        y += int(size * 1.32)
    if subs:
        y += 16
        for ln in subs:
            draw_text(d, 52, y, ln, 38, 700, _hex(brand["sub"]))
            y += 52
    return card


def caption_img(text: str) -> Image.Image:
    lines = wrap(text, 54, 800, W - 140, 2)
    im = Image.new("RGBA", (W, 170), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    y = 10 if len(lines) == 2 else 48
    for ln in lines:
        for dx, dy in ((3, 3), (0, 3), (3, 0)):
            draw_text(d, W / 2 + dx, y + dy, ln, 54, 800, (0, 0, 0, 170), anchor_center=True)
        draw_text(d, W / 2, y, ln, 54, 800, (255, 255, 255, 255), anchor_center=True)
        y += 74
    return im


def end_card(brand: dict, bg: Image.Image, logo: Image.Image) -> Image.Image:
    base = (bg.resize((W, H)).filter(ImageFilter.GaussianBlur(28)) if bg else Image.new("RGB", (W, H), brand["endbg"])).convert("RGBA")
    base.alpha_composite(Image.new("RGBA", (W, H), _hex(brand["endbg"], 215)))
    d = ImageDraw.Draw(base)
    y = 560
    if logo:
        lg = logo.copy()
        lg.thumbnail((300, 300))
        base.alpha_composite(lg, ((W - lg.width) // 2, y))
        y += lg.height + 50
    draw_text(d, W / 2, y, brand["full"], 72, 800, (255, 255, 255, 255), anchor_center=True); y += 110
    draw_text(d, W / 2, y, brand.get("line", ""), 40, 700, _hex(brand["accent"]), anchor_center=True); y += 90
    draw_text(d, W / 2, y, brand.get("endline", ""), 34, 400, (255, 255, 255, 230), anchor_center=True); y += 140
    draw_text(d, W / 2, y, brand.get("site", ""), 50, 800, (255, 255, 255, 255), anchor_center=True); y += 80
    draw_text(d, W / 2, y, brand.get("follow", ""), 34, 400, (255, 255, 255, 220), anchor_center=True)
    return base


def _cover_fit(im: Image.Image, w: int, h: int) -> Image.Image:
    s = max(w / im.width, h / im.height)
    im = im.resize((max(w, int(im.width * s + .5)), max(h, int(im.height * s + .5))), Image.LANCZOS)
    x, y = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((x, y, x + w, y + h))


# ------------------------------------------------------------------ प्रो एनीमेशन (फ़्लैट 2D चित्रों के लिए)
def _ease_back(a: float) -> float:
    a = min(1.0, max(0.0, a)) - 1
    return 1 + 2.7 * a ** 3 + 1.7 * a ** 2


def _paste(img: Image.Image, card: Image.Image, x: int, y: int) -> None:
    lay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    lay.paste(card, (x, y))
    img.alpha_composite(lay)


def decorate(img: Image.Image, brand: dict, t: float, p: float, i: int) -> None:
    """तैरते गोले-बिंदु, ऊपर प्रगति-रेखा और दृश्य के शुरू में तिरछा रंगीन 'वाइप'।"""
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    acc, c2 = brand["accent"], brand["c2"]
    for k in range(7):
        x = (137 * (k + 1) * (i + 2)) % W
        y = 620 + ((211 * (k + 3) * (i + 1)) % 820) - int(t * (18 + 7 * k))
        r = 8 + (k * 5) % 17
        if k % 2:
            d.ellipse([x - r, y - r, x + r, y + r], outline=(255, 255, 255, 150), width=4)
        else:
            d.ellipse([x - r // 2, y - r // 2, x + r // 2, y + r // 2], fill=_hex(acc, 190))
    d.rectangle([0, 0, int(W * p), 10], fill=_hex(acc))
    if i and t < 0.5:
        for k, col in enumerate((acc, c2)):
            q = min(1.0, max(0.0, (t - 0.06 * k) / 0.42))
            e = 1 - (1 - q) ** 3
            x0 = int(-500 + (W + 900) * e) + k * 90
            d.polygon([(x0, 0), (x0 + W + 500, 0), (x0 + W + 100, H), (x0 - 400, H)], fill=_hex(col))
    img.alpha_composite(lay)


# ------------------------------------------------------------------ एक दृश्य रेंडर
def _clip_frames(path: str, dur: float):
    """क्लिप को W×H, 30fps पर कच्चे फ़्रेम में (छोटी हो तो दोहराकर)।"""
    p = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-stream_loop", "-1", "-i", path, "-t", f"{dur:.3f}",
                          "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS}",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    n = W * H * 3
    while True:
        b = p.stdout.read(n)
        if len(b) < n:
            break
        yield Image.frombuffer("RGB", (W, H), b, "raw", "RGB", 0, 1)
    p.wait()


def render_scene(brand, sc, i, lead, dur, out, bg_img=None, clip=None, logo=None, still_at=None):
    n = max(1, int(round(dur * FPS)))
    caps = [(t, caption_img(" ".join(ln))) for t, ln in flat2d.caption_pages(sc.get("narration") or "", lead, dur)]
    is_end = sc.get("kind") == "outro"
    if is_end:
        endimg = end_card(brand, bg_img, logo)
        ov, card = None, None
    else:
        ov, card = overlay(brand, sc, logo), headline_card(brand, sc)
        card_y = 220 if sc.get("kind") != "title" else 300
        if bg_img is not None:
            base = _cover_fit(bg_img, int(W * 1.18), int(H * 1.18))
        else:
            base = Image.new("RGB", (int(W * 1.18), int(H * 1.18)), brand["bar"])
    zin = (i % 2 == 0)
    pan = [(-1, 0), (1, 0), (0, -1), (0, 1)][i % 4]
    frames = _clip_frames(clip, dur) if clip else None

    def frame(k):
        t = k / FPS
        if is_end:
            z = 1.0 + 0.04 * (t / max(dur, .1))
            f = endimg.resize((int(W * z), int(H * z)), Image.BILINEAR)
            x, y = (f.width - W) // 2, (f.height - H) // 2
            return f.crop((x, y, x + W, y + H)).convert("RGB")
        p = min(1.0, t / max(dur, .1))
        if frames is not None:
            fr = next(frames, None)
            img = (fr if fr is not None else base.resize((W, H))).convert("RGBA")
        else:
            z = (1.0 + 0.14 * p) if zin else (1.14 - 0.14 * p)
            close = brand.get("pro") and dur >= 3.6 and t >= dur * 0.55   # दृश्य के बीच 'कैमरा कट': पास का शॉट
            if close:
                z = 1.38 + 0.10 * (t - dur * 0.55) / max(dur * 0.45, .1)
            cw, ch = W * 1.18 / z, H * 1.18 / z
            mx, my = (W * 1.18 - cw) / 2, (H * 1.18 - ch) / 2
            cx = mx + pan[0] * mx * 0.6 * (p - .5)
            cy = my + pan[1] * my * 0.6 * (p - .5)
            if close:
                cx, cy = mx + mx * (0.35 if i % 2 else -0.35), my + my * 0.2
            img = base.transform((W, H), Image.EXTENT, (cx, cy, cx + cw, cy + ch), Image.BILINEAR).convert("RGBA")
        img.alpha_composite(ov)
        a = min(1.0, max(0.0, (t - 0.15) / 0.45))
        if a > 0:
            c = card if a >= 1 else Image.blend(Image.new("RGBA", card.size, (0, 0, 0, 0)), card, a)
            if brand.get("pro"):   # शीर्षक-कार्ड बाएँ से उछलकर आए
                img.alpha_composite(c, (48, card_y), (0, 0)) if a >= 1 else _paste(img, c, int(48 - (W) * (1 - _ease_back((t - 0.15) / 0.55))), card_y)
            else:
                img.alpha_composite(c, (48, int(card_y + 40 * (1 - a) ** 2)))
        cur = None
        for st, ci in caps:
            if t >= st:
                cur = ci
        if cur is not None:
            img.alpha_composite(cur, (0, 1560))
        if brand.get("pro"):
            decorate(img, brand, t, p, i)
        return img.convert("RGB")

    if still_at is not None:
        if frames is not None:
            for _ in range(int(still_at * FPS)):
                next(frames, None)
        frame(int(still_at * FPS)).save(out, "JPEG", quality=92)
        return
    tmp = out[:-4] + ".tmp.mp4"
    pr = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", *strips.scene_args(n / FPS), "-c:v", "libx264", "-crf", "19", "-preset", "veryfast",
                           "-pix_fmt", "yuv420p", tmp], stdin=subprocess.PIPE)
    try:
        for k in range(n):
            pr.stdin.write(frame(k).tobytes())
        pr.stdin.close()
        if pr.wait() != 0:
            raise RuntimeError("ffmpeg विफल (scenic दृश्य)")
    except BrokenPipeError:
        raise RuntimeError("ffmpeg बीच में बंद हुआ (scenic दृश्य)")
    os.replace(tmp, out)


# ------------------------------------------------------------------ ख़बर का वीडियो
class NoImages(RuntimeError):
    """एक भी चित्र नहीं बना — बुलाने वाला वेक्टर (आइकन वाला) रूप बनाए।"""


NEWS_NOTE = ("These are NEWS lines: draw a symbolic, generic illustration of the topic (the kind of place, object or activity), "
             "never a depiction of the actual event, of real named people, victims, officials or politicians, and nothing violent or gory.")


def render_news(job: dict, brand: dict, out_path: str, audio_path, music_path, durs: list, look: str) -> float:
    """ख़बर (hook + lines) → हर पंक्ति पर AI चित्र + हलचल। durs = [शीर्षक, हर पंक्ति..., अंतिम कार्ड]।"""
    import tempfile
    look = look if look in ("real", "flat") else "3d"
    tpl = str(job.get("template") or "")
    lines = [l for l in job.get("lines", []) if l.strip()][:6]
    b = flat2d.brand_from(brand)
    b["ai_tag"] = "AI चित्र"     # ख़बर में हर AI तस्वीर पर निशान, ताकि कोई इसे घटना की असली फ़ोटो न समझे
    b["pro"] = look == "flat"
    logo = None
    if b.get("logo_abs"):
        try:
            logo = Image.open(b["logo_abs"]).convert("RGBA")
        except Exception:
            logo = None
    meta = " · ".join(x for x in (str(job.get("tag") or "").strip(), str(job.get("date") or "").strip()) if x)
    scenes = [{"kind": "title", "headline": str(job.get("hook") or ""), "bullets": [meta] if meta else [], "narration": ""}]
    for k, l in enumerate(lines):
        sc_ = {"kind": "point", "headline": l, "bullets": [], "narration": ""}
        if tpl == "flat2d_myth" and "|" in l:   # "मिथक | सच"
            a, z = (x.strip() for x in l.split("|", 1))
            sc_ = {"kind": "myth", "headline": a, "bullets": ["सच: " + z], "narration": ""}
        elif tpl == "flat2d_list3" and k < 3:
            sc_["num"] = k + 1
        scenes.append(sc_)
    scenes.append({"kind": "outro", "headline": "", "bullets": [], "narration": ""})
    if lines and crime_video.is_crime(job):
        scenes = crime_video.scenes(job, scenes)
        b["endline"] = crime_video.NOTE
    assert len(durs) == len(scenes), f"durations {len(durs)} != scenes {len(scenes)}"
    texts = ["" if sc["kind"] == "outro" else sc["headline"] for sc in scenes]
    global PROMPT_SYSTEM
    base_sys = PROMPT_SYSTEM
    crime = crime_video.is_crime(job)
    PROMPT_SYSTEM = base_sys + "\n" + NEWS_NOTE + ("\n" + crime_video.IMAGE_RULE if crime else "")
    imgguard.reset()
    body = [i for i, sc in enumerate(scenes) if sc["kind"] != "outro"]
    cap = max(imgguard.per_video(), 5) if look == "flat" else 0   # फ़्लैट में ज़्यादा अलग-अलग चित्र
    fresh = {body[k] for k in imgguard.slots(len(body), cap)}   # किन दृश्यों को नया चित्र (बाक़ी पिछले का नया रूप)
    try:
        vis = visual_prompts([t if i in fresh else "" for i, t in enumerate(texts)], str(job.get("hook") or ""), print)
    finally:
        PROMPT_SYSTEM = base_sys
    with tempfile.TemporaryDirectory() as tmp:
        bgs, last, src = [], None, {}
        for i, sc in enumerate(scenes):
            img = None
            if sc["kind"] != "outro":
                ip = os.path.join(tmp, f"b{i}.jpg")
                if i in fresh or last is None:
                    s = gen_image((vis[i] or {}).get("prompt") or (crime_video.FALLBACK_PROMPT if crime else texts[i]), look, 1000 + i * 37, ip, print)
                    if s:
                        img = Image.open(ip).convert("RGB")
                        src[s] = src.get(s, 0) + 1
                        last = img
                if img is None and last is not None:
                    img = imgguard.variant(last, i)   # खर्च बचाने/सुरक्षा के लिए: पिछला जाँचा चित्र नए रूप में
            bgs.append(img if sc["kind"] != "outro" else last)
        if crime and last is not None:   # शुरू के दृश्य का चित्र न बना हो तो खाली पर्दा नहीं
            first = next(x for x in bgs if x is not None)
            bgs = [x if x is not None else imgguard.variant(first, k) for k, x in enumerate(bgs)]
        print("चित्र-स्रोत: " + (", ".join(f"{k} {v}" for k, v in src.items()) or "कोई नहीं — ब्रांड रंग"), flush=True)
        print(imgguard.summary(), flush=True)
        if look == "flat" and not src:
            raise NoImages("आज AI चित्र नहीं बन पाए")
        files = []
        for i, sc in enumerate(scenes):
            f = os.path.join(tmp, f"s{i}.mp4")
            render_scene(b, sc, i, 0.0, float(durs[i]), f, bgs[i], None, logo)
            files.append(f)
        lst = os.path.join(tmp, "l.txt")
        with open(lst, "w") as fh:
            fh.write("".join(f"file '{x}'\n" for x in files))
        return join_mux(files, tmp, out_path, audio_path, music_path, durs)


def join_mux(files: list, tmp: str, out_path: str, audio_path, music_path, durs: list) -> float:
    """दृश्यों के टुकड़े जोड़कर आवाज़ + संगीत मिलाएँ।"""
    lst = os.path.join(tmp, "l.txt")
    with open(lst, "w") as fh:
        fh.write("".join(f"file '{x}'\n" for x in files))
    vid = os.path.join(tmp, "v.mp4")
    flat2d._ff("-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", vid)
    total = float(sum(durs))
    cmd, fc, ins, n = ["-i", vid], [], [], 1
    if audio_path:
        cmd += ["-i", audio_path]
        fc.append(f"[{n}:a]aformat=sample_rates=44100:channel_layouts=stereo,adelay=300:all=1[v]")
        ins.append("[v]"); n += 1
    if music_path and os.path.exists(music_path):
        cmd += ["-stream_loop", "-1", "-i", music_path]
        fc.append(f"[{n}:a]aformat=sample_rates=44100:channel_layouts=stereo,volume={0.10 if audio_path else 0.5}[m]")
        ins.append("[m]"); n += 1
    tmpo = out_path[:-4] + ".tmp.mp4"
    if ins:
        mix = "".join(ins) + f"amix=inputs={len(ins)}:duration=longest:normalize=0,afade=t=out:st={max(0.0, total - 1.2):.2f}:d=1.2[a]"
        flat2d._ff(*cmd, "-filter_complex", ";".join(fc + [mix]), "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac",
                   "-b:a", "160k", "-t", f"{total:.3f}", "-movflags", "+faststart", tmpo)
    else:
        flat2d._ff("-i", vid, "-c", "copy", "-movflags", "+faststart", tmpo)
    os.replace(tmpo, out_path)
    return total
