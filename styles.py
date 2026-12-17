"""
Short के नए ढाँचे (render.py इन्हें इस्तेमाल करता है)
  story    — बड़ी फ़ोटो ऊपर से, पीली पट्टियों पर शीर्षक, बोले जा रहे शब्दों के साथ बड़े सबटाइटल (कराओके जैसे)
  breaking — न्यूज़-चैनल जैसा: "ब्रेकिंग" निशान (टिमटिमाता), लाल लोअर-थर्ड, नीचे चलती टिकर-पट्टी
  data     — बड़ा अंक सबसे आगे ("1,703 पद", "₹85 करोड़"), बाकी पुराने ढाँचे जैसा
  classic  — पुराना ढाँचा (render.Slides)
job["template"]: auto | classic | story | breaking | data   (auto = ख़बर देखकर अपने-आप)
"""
from __future__ import annotations

import os
import re

from PIL import Image, ImageDraw

STYLES = ("classic", "story", "breaking", "data", "anchor")   # (flat2d: render.py में अलग से)
YELLOW = (255, 214, 0)

# ब्रेकिंग वाली ख़बरें: कार्रवाई, अपराध, हादसा
ACTION_RE = re.compile(
    "गिरफ्तार|गिरफ़्तार|ज़ब्त|जब्त|छापा|छापे|छापेमारी|हादसा|हादसे|दुर्घटना|मौत|हत्या|आगजनी|भीषण आग|मुठभेड़|मुठभेड|नक्सली|"
    "फरार|बरामद|तस्कर|घायल|लूट|ठगी|धोखाधड़ी|कुर्क|सील|निलंबित|बर्खास्त|रिश्वत|एसीबी|ACB|ईडी|ED ने"
)
UNITS = ("करोड़|लाख|हज़ार|हजार|पदों|पद|मीटर|किमी|किलोमीटर|किलो|क्विंटल|टन|%|प्रतिशत|रुपये|रुपए|गांवों|गांव|गाँव|"
         "किसानों|किसान|छात्रों|छात्र|लोगों|लोग|परिवारों|परिवार|स्कूलों|स्कूल|बच्चों|बच्चे|मरीज़|मरीज|हेक्टेयर|एकड़|सीटों|सीट")
NUM_RE = re.compile(r"(₹\s?)?(\d[\d,]*(?:\.\d+)?)\s*(" + UNITS + r")?")


def pick_number(text: str) -> tuple[str, str] | None:
    """शीर्षक का सबसे "बड़ा" अंक: (अंक, इकाई) — साल (2026) और 1 अंक वाले छोड़कर"""
    best = None
    for m in NUM_RE.finditer(text or ""):
        rupee, num, unit = m.group(1) or "", m.group(2).rstrip(",."), m.group(3) or ""
        digits = num.replace(",", "").split(".")[0]
        if not digits:
            continue
        val = int(digits)
        if 1900 <= val <= 2100 and not unit and not rupee:
            continue  # साल
        if len(digits) < 2 and not (rupee or unit in ("करोड़", "लाख", "हज़ार", "हजार", "%", "प्रतिशत")):
            continue
        score = (2 if (unit or rupee) else 0) + min(len(digits), 6) / 6
        if best is None or score > best[0]:
            best = (score, rupee.strip() + num, unit)
    return (best[1], best[2]) if best else None


def choose_style(job: dict, has_media: bool) -> str:
    want = str(job.get("template") or "auto")
    if want in STYLES:
        return want if (has_media or want in ("classic", "data", "anchor")) else "classic"
    hook = str(job.get("hook", ""))
    if has_media and ACTION_RE.search(hook + " " + " ".join(job.get("lines", [])[:1])):
        return "breaking"
    if pick_number(hook):
        return "data"
    return "story" if has_media else "classic"


# ── सबटाइटल (कराओके जैसे): बोले जा रहे शब्द 2-4 के टुकड़ों में, आवाज़ के साथ ─────────────
def caption_chunks(paras: list[str], speech_len: float, start: float) -> list[tuple[float, float, str]]:
    """[(शुरू, ख़त्म, टुकड़ा)] — समय अक्षरों के अनुपात में; पैराग्राफ़ के बीच छोटा ठहराव"""
    chunks: list[tuple[str, bool]] = []  # (टुकड़ा, पैराग्राफ़ का अंत?)
    for p in paras:
        words = p.split()
        cur: list[str] = []
        for w in words:
            cur.append(w)
            text = " ".join(cur)
            if len(cur) >= 4 or len(text) >= 22 or re.search(r"[।,?!:]$", w):
                chunks.append((text, False))
                cur = []
        if cur:
            tail = " ".join(cur)
            if len(cur) == 1 and len(tail) <= 5 and chunks and not chunks[-1][1]:
                chunks[-1] = (chunks[-1][0] + " " + tail, False)  # अकेला छोटा शब्द ("है।") पिछले टुकड़े में
            else:
                chunks.append((tail, False))
        if chunks:
            chunks[-1] = (chunks[-1][0], True)
    merged: list[tuple[str, bool]] = []
    for c, end in chunks:  # अकेला छोटा टुकड़ा ("है।") पिछले में जोड़ें
        if merged and len(c) <= 5 and not merged[-1][1]:
            merged[-1] = (merged[-1][0] + " " + c, end)
        else:
            merged.append((c, end))
    chunks = merged
    if not chunks:
        return []
    PAUSE = 6  # पैराग्राफ़ का ठहराव ≈ 6 अक्षर
    # अंक बोलने में लंबे होते हैं (1,250 = एक हज़ार दो सौ पचास): हर अंक ≈ 3 अक्षर
    weights = [len(c) + 2 * len(re.findall(r"\d", c)) + 2 + (PAUSE if end else 0) for c, end in chunks]
    total = sum(weights)
    out, t = [], start
    for (c, _), w in zip(chunks, weights):
        d = speech_len * w / total
        out.append((t, t + d, c))
        t += d
    return out


def caption_png(text: str, font_fn, path: str, hi: int | None = None) -> None:
    """एक टुकड़ा: बड़े सफ़ेद अक्षर, मोटी काली किनारी; अंक पीले; hi = बोला जा रहा शब्द (पीले डिब्बे में)"""
    im = Image.new("RGBA", (1080, 260), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    size = 84
    f = font_fn("bold", size)
    while f.getlength(text) > 980 and size > 56:
        size -= 4
        f = font_fn("bold", size)
    words = text.split()
    total = f.getlength(text)
    x = (1080 - total) / 2
    if total > 1000:  # दो पंक्तियाँ
        half = len(words) // 2 or 1
        lines = [" ".join(words[:half]), " ".join(words[half:])]
        y0 = 130 - size * 0.62
    else:
        lines = [text]
        y0 = 130
    wi = 0
    for li, ln in enumerate(lines):
        lw = f.getlength(ln)
        x = (1080 - lw) / 2
        y = y0 + li * size * 1.25
        for w in ln.split():
            if hi is not None and wi == hi:
                ww = f.getlength(w)
                d.rounded_rectangle((x - 14, y - size * 0.62, x + ww + 14, y + size * 0.58), 16,
                                    fill=YELLOW, outline=(0, 0, 0), width=5)
                d.text((x, y), w, font=f, fill=(12, 12, 16), anchor="lm")
            else:
                fill = YELLOW if re.search(r"\d", w) else (255, 255, 255)
                d.text((x, y), w, font=f, fill=fill, anchor="lm", stroke_width=7, stroke_fill=(0, 0, 0))
            x += f.getlength(w + " ")
            wi += 1
    im.save(path, compress_level=1)


def word_times(text: str, a: float, b: float) -> list[tuple[float, float]]:
    """टुकड़े के भीतर हर शब्द का समय (लंबाई के अनुपात में; अंक लंबे बोले जाते हैं)"""
    words = text.split()
    wts = [len(w) + 2 * len(re.findall(r"\d", w)) + 2 for w in words]
    tot, t, out = sum(wts) or 1, a, []
    for w in wts:
        d = (b - a) * w / tot
        out.append((t, t + d))
        t += d
    return out


def caption_track(chunks, font_fn, tmp: str, video_len: float, highlight: bool = False) -> str | None:
    """सारे टुकड़ों की एक PNG-सूची (ffmpeg concat) — एक ही input, बीच के ख़ाली समय में पारदर्शी।
    highlight: टुकड़े का हर शब्द बोले जाते समय पीले डिब्बे में"""
    if not chunks:
        return None
    blank = os.path.join(tmp, "cap_blank.png")
    Image.new("RGBA", (1080, 260), (0, 0, 0, 0)).save(blank)
    rows, t = [], 0.0
    for i, (a, b, text) in enumerate(chunks):
        a, b = max(a, 0.0), min(b, video_len)
        if b - a < 0.08:
            continue
        if a > t + 0.02:
            rows.append((blank, a - t))
        if highlight and len(text.split()) > 1:
            for k, (wa, wb) in enumerate(word_times(text, a, b)):
                p = os.path.join(tmp, f"cap{i}_{k}.png")
                caption_png(text, font_fn, p, k)
                rows.append((p, wb - wa))
        else:
            p = os.path.join(tmp, f"cap{i}.png")
            caption_png(text, font_fn, p, 0 if highlight else None)
            rows.append((p, b - a))
        t = b
    if video_len > t:
        rows.append((blank, video_len - t))
    lst = os.path.join(tmp, "caps.txt")
    with open(lst, "w", encoding="utf-8") as fh:
        fh.write("ffconcat version 1.0\n")
        for p, d in rows:
            fh.write(f"file '{p}'\nduration {d:.3f}\n")
        fh.write(f"file '{rows[-1][0]}'\n")  # concat की आदत: आख़िरी फ़ाइल दोबारा
    return lst


# ── ब्रेकिंग: टिकर-पट्टी और टिमटिमाता निशान ─────────────────────────────────────────
def ticker_png(items: list[str], font_fn, color, path: str) -> int:
    """चलती पट्टी की तस्वीर (एक चक्कर दो बार, ताकि बिना झटके घूमे) — एक चक्कर की चौड़ाई लौटाता है"""
    f = font_fn("semi", 40)
    items = [t for t in items if t]
    seq = list(items)
    while sum(f.getlength(t) + 70 for t in seq) < 1300:
        seq += items
    one = int(sum(f.getlength(t) + 70 for t in seq))
    im = Image.new("RGBA", (one * 2, 64), (12, 12, 16, 235))
    d = ImageDraw.Draw(im)
    x = 0.0
    for _ in range(2):
        for t in seq:
            d.ellipse((x + 24, 24, x + 40, 40), fill=color)
            d.text((x + 58, 33), t, font=f, fill=(255, 255, 255), anchor="lm")
            x += f.getlength(t) + 70
    im.save(path)
    return one


def blink_png(path: str, color) -> None:
    im = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((4, 4, 36, 36), fill=(255, 255, 255))
    ImageDraw.Draw(im).ellipse((10, 10, 30, 30), fill=color)
    im.save(path)
