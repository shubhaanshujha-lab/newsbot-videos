"""क्राइम डायरी के Shorts (job["crime"]) के अलग नियम; बाकी वीडियो पर कोई असर नहीं।

- अलग शीर्षक-स्लाइड नहीं: पहले ही दृश्य पर शीर्षक, चित्र और आवाज़
- बोले जा रहे शब्द कैप्शन में
- चित्रों में कोई व्यक्ति नहीं (केवल जगह और वस्तुएँ)
- अंतिम कार्ड छोटा, "आरोप सिद्ध नहीं" के साथ
"""
from __future__ import annotations

import re

LEAD = 0.3      # आवाज़ इतनी देर से शुरू होती है (join_mux का adelay)
OUTRO = 2.8
LOCK = ('<path d="M-52 -10 V-52 a52 52 0 0 1 104 0 V-10" fill="none" stroke="#C9A66B" stroke-width="22"/>'
        '<rect x="-82" y="-20" width="164" height="128" rx="18" fill="#F3EBD8" stroke="#2B2118" stroke-width="5"/>'
        '<circle cx="0" cy="30" r="17" fill="#2B2118"/><rect x="-7" y="36" width="14" height="40" rx="6" fill="#2B2118"/>')
NOTE = "आरोप अभी न्यायालय में सिद्ध नहीं हुए हैं"
IMAGE_RULE = ("CRIME NEWS. This overrides the rules about people above: show NO people at all, no faces, bodies, hands or silhouettes, "
              "no victims, no suspects, no police. Show only the place or the objects involved (for example playing cards on a mat, "
              "a damaged two-wheeler beside an empty road, a broken door lock). No blood, no injury.")
FALLBACK_PROMPT = "a quiet empty street in a small Indian town in the evening, no people"


def is_crime(job: dict) -> bool:
    return bool(job.get("crime")) and str(job.get("template") or "") == "flat2d"


def paragraphs(narration: str, n: int) -> list[str]:
    """आवाज़ का पाठ n हिस्सों में (हर पंक्ति/दृश्य के लिए एक)"""
    paras = [p.strip() for p in re.split(r"\n\s*\n", narration or "") if p.strip()]
    if len(paras) == n:
        return paras
    words = " ".join(paras).split()
    return [" ".join(words[len(words) * i // n: len(words) * (i + 1) // n]) for i in range(n)]


def durations(job: dict, lines: list[str], audio_len: float | None) -> list[float]:
    """[हर पंक्ति..., अंतिम कार्ड] — आवाज़ हो तो उसके पाठ के अनुपात में"""
    paras = paragraphs(str(job.get("narration") or ""), len(lines))
    total = sum(len(p) for p in paras)
    if audio_len and total:
        d = [audio_len * len(p) / total for p in paras]
        d[0] += LEAD
    else:
        d = [max(3.5, len(l) / 12) for l in lines]
    return d + [OUTRO]


def scenes(job: dict, built: list[dict]) -> list[dict]:
    """built = [शीर्षक, पंक्ति1.., अंतिम] → [शीर्षक (पंक्ति1 की आवाज़), पंक्ति2.., अंतिम]"""
    title, points, outro = built[0], built[1:-1], built[-1]
    paras = paragraphs(str(job.get("narration") or ""), len(points))
    for sc, p in zip(points, paras):
        sc["narration"] = p
    title["narration"] = points[0]["narration"]
    return [title, *points[1:], outro]
