"""मुफ़्त आवाज़-बैकअप (edge-tts, बिना key)।

NewsBot की Google आवाज़ न बने तो सर्वर job में "tts_fallback": "female" | "male" भेजता है।
तब यह वर्कर narration से हिंदी आवाज़ (Swara / Madhur) बनाता है। कुछ भी विफल हो तो False —
वीडियो पहले की तरह बिना आवाज़ के (सिर्फ़ संगीत) बनता है, काम नहीं रुकता।

बंद करना हो तो workflow में env FREE_VOICE=0।
"""
from __future__ import annotations

import asyncio
import os
import re

VOICES = {"female": "hi-IN-SwaraNeural", "male": "hi-IN-MadhurNeural"}


def clean(text: str) -> str:
    t = re.sub(r"\[pause(?: long| short)?\]", " ", str(text or ""))
    t = re.sub(r"[*#_`>]+", " ", t)
    # तारीख़ का आगे वाला शून्य न बोलें: 01 जनवरी → 1 जनवरी
    t = re.sub(r"(?<!\d)0([1-9])(?=\s*(?:जनवरी|फ़रवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितंबर|सितम्बर|अक्टूबर|अक्तूबर|नवंबर|नवम्बर|दिसंबर|दिसम्बर|तारीख))", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()[:4500]


def make(text: str, gender: str, out_mp3: str, log=print) -> bool:
    if os.environ.get("FREE_VOICE", "1") == "0":
        return False
    say = clean(text)
    if not say:
        return False
    voice = VOICES.get(str(gender or "").lower(), VOICES["female"])
    try:
        import edge_tts
    except ImportError:
        log("मुफ़्त आवाज़: edge-tts इंस्टॉल नहीं — बिना आवाज़")
        return False
    rate = os.environ.get("FREE_VOICE_RATE", "+0%")
    try:
        async def go():
            await edge_tts.Communicate(say, voice, rate=rate).save(out_mp3)
        asyncio.run(go())
        ok = os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 1000
        log(f"मुफ़्त आवाज़ (edge-tts, {voice}): {'बनी' if ok else 'ख़ाली फ़ाइल'}")
        return ok
    except Exception as e:  # noqa: BLE001
        log(f"मुफ़्त आवाज़ विफल: {str(e)[:160]} — बिना आवाज़")
        return False
