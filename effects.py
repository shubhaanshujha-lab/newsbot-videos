"""
Short के इफ़ेक्ट (render.py इन्हें इस्तेमाल करता है)
  हरकत      — हर स्लाइड पर अलग, धीमे-तेज़ (ease) ज़ूम/पैन; हर वीडियो में अलग क्रम; पहली स्लाइड पर "पंच-इन"
  ट्रांज़िशन — स्लाइड, ज़ूम, वाइप (समाचार जैसे तेज़, पर सादे) + हल्की "व्हूश" आवाज़ (यहीं बनती है, किसी और की नहीं)
  प्रगति-पट्टी — ऊपर पतली पट्टी, वीडियो के साथ भरती
  सबटाइटल  — बोला जा रहा शब्द पीले डिब्बे में (styles.caption_track)
  निशान     — आँकड़ा ढाँचे में बड़े अंक के नीचे खिंचती रेखा
job["effects"]: auto | full | light | off
  auto  = full; पर मौत/हादसा/शोक वाली ख़बर पर अपने-आप light
  light = सिर्फ़ धीमी हरकत, fade, प्रगति-पट्टी, सबटाइटल — न व्हूश, न पंच-इन, न खिंचती रेखा
  off   = पुराना रूप
"""
from __future__ import annotations

import math
import random
import re
import wave
import zlib

LEVELS = ("full", "light", "off")
SOMBER_RE = re.compile(
    "मौत|मृत्यु|निधन|मारे गए|हत्या|हादसा|हादसे|दुर्घटना|शहीद|श्रद्धांजलि|आत्महत्या|खुदकुशी|डूब|शव|लाश|"
    "दुष्कर्म|बलात्कार|दम तोड़|जान गई|जान गंवा|अंतिम संस्कार|शोक"
)


def level(job: dict) -> str:
    want = str(job.get("effects") or "auto")
    if want in LEVELS:
        return want
    text = str(job.get("hook", "")) + " " + " ".join(str(x) for x in (job.get("lines") or [])[:2])
    return "light" if SOMBER_RE.search(text) else "full"


def seed(job: dict) -> int:
    try:
        n = int(job.get("id") or 0)
    except (TypeError, ValueError):
        n = 0
    return n or zlib.crc32(str(job.get("hook", "")).encode("utf-8"))


# ── हरकत (zoompan के भाव) ───────────────────────────────────────────────────────────
OLD_MOTIONS = [
    ("1+0.18*on/{F}", "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"),
    ("1.18-0.18*on/{F}", "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"),
    ("1.15", "(iw-iw/zoom)*on/{F}", "(ih-ih/zoom)/2"),
    ("1+0.16*on/{F}", "(iw-iw/zoom)*0.2", "(ih-ih/zoom)*0.3"),
    ("1.15", "(iw-iw/zoom)*(1-on/{F})", "(ih-ih/zoom)/2"),
    ("1+0.16*on/{F}", "(iw-iw/zoom)*0.8", "(ih-ih/zoom)*0.7"),
]
E = "((1-cos(PI*on/{F}))/2)"  # धीरे शुरू, बीच में तेज़, धीरे रुके
MOTIONS = [
    ("1+0.20*" + E, "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"),                     # ज़ूम-इन
    ("1.20-0.20*" + E, "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"),                  # ज़ूम-आउट
    ("1.16", "(iw-iw/zoom)*" + E, "(ih-ih/zoom)/2"),                         # बाएँ → दाएँ
    ("1+0.18*" + E, "(iw-iw/zoom)*0.25", "(ih-ih/zoom)*0.3"),                # ऊपर-बाएँ की ओर ज़ूम
    ("1.16", "(iw-iw/zoom)*(1-" + E + ")", "(ih-ih/zoom)/2"),                # दाएँ → बाएँ
    ("1.16", "(iw-iw/zoom)/2", "(ih-ih/zoom)*(1-" + E + ")"),                # नीचे → ऊपर
    ("1+0.18*" + E, "(iw-iw/zoom)*0.75", "(ih-ih/zoom)*0.7"),                # नीचे-दाएँ की ओर ज़ूम
]


def motion(i: int, frames: int, lvl: str, sd: int) -> tuple[str, str, str]:
    F = str(frames)
    if lvl == "off":
        z, x, y = OLD_MOTIONS[i % len(OLD_MOTIONS)]
    elif i == 0 and lvl == "full":
        # पंच-इन: पहले आधे सेकंड में तेज़ ज़ूम (ध्यान खींचे), फिर बहुत धीमा
        P = max(6, min(15, frames // 3))
        z = (f"if(lt(on,{P}),1.36-0.24*(on/{P})*(2-on/{P}),"
             f"1.12+0.06*(on-{P})/{max(1, frames - P)})")
        x, y = "(iw-iw/zoom)/2", "(ih-ih/zoom)*0.45"
        return z, x, y
    else:
        z, x, y = MOTIONS[(i + sd) % len(MOTIONS)]
    return tuple(e.replace("{F}", F) for e in (z, x, y))  # type: ignore[return-value]


# ── ट्रांज़िशन ─────────────────────────────────────────────────────────────────────
FULL_T = ["smoothleft", "smoothup", "slideleft", "smoothright", "wipeleft"]


def transitions(n: int, lvl: str, sd: int) -> list[str]:
    """n स्लाइडों के बीच n-1 ट्रांज़िशन"""
    if lvl != "full" or n < 2:
        return ["fade"] * max(0, n - 1)
    r = random.Random(sd)
    out = ["smoothup"]  # शीर्षक से पहली बात पर: नीचे से ऊपर
    for _ in range(n - 3):
        out.append(r.choice([t for t in FULL_T if t != out[-1]]))
    out.append("fade")  # "फ़ॉलो करें" वाली आख़िरी स्लाइड पर शांत
    return out[: n - 1]


# ── व्हूश (आवाज़ यहीं बनती है: छना हुआ शोर, बाएँ से दाएँ) ─────────────────────────────
SR = 44100


def _whoosh(sd: int, dur: float = 0.55) -> list[tuple[float, float]]:
    r = random.Random(sd)
    n = int(SR * dur)
    out = []
    lp = bp = 0.0
    peak = 0.42
    for k in range(n):
        t = k / n
        env = (t / peak) ** 1.6 if t < peak else ((1 - t) / (1 - peak)) ** 2.2
        cut = 0.02 + 0.30 * math.sin(math.pi * min(1.0, t * 1.1))  # ऊपर जाता फिर उतरता सुर
        x = r.uniform(-1, 1)
        lp += cut * (x - lp)
        bp += cut * 0.6 * (lp - bp)
        s = (lp - bp) * env * 2.2
        pan = t  # बाएँ → दाएँ
        out.append((s * (1 - 0.6 * pan), s * (0.4 + 0.6 * pan)))
    return out


def sfx_track(path: str, at: list[float], length: float, sd: int, gain: float = 0.32) -> str:
    """ट्रांज़िशन के समयों पर व्हूश — पूरी लंबाई की एक stereo WAV"""
    import numpy as np
    total = int(SR * length) + 1
    buf = np.zeros((total, 2), dtype=np.float32)
    base = np.asarray(_whoosh(sd), dtype=np.float32)
    base /= max(1e-6, float(np.abs(base).max()))
    for j, t0 in enumerate(at):
        start = int(max(0.0, t0) * SR)
        if start >= total:
            continue
        g = gain * (0.85 + 0.15 * ((j * 7 + sd) % 3) / 2)
        seg = base[: total - start]
        buf[start:start + len(seg)] += seg * g
    pcm = (np.clip(buf, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return path
