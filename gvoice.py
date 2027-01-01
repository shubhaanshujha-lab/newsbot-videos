"""टेम्पलेट वीडियो की आवाज़: Google TTS — महिला Aoede, पुरुष Enceladus।
GOOGLE_TTS_KEY न हो या Google से आवाज़ न बने, तो मुफ़्त बैकअप (freevoice)।"""
import base64
import os

import requests

import freevoice

VOICES = {"female": "hi-IN-Chirp3-HD-Aoede", "male": "hi-IN-Chirp3-HD-Enceladus"}


def make(text, gender, out_mp3, log=print):
    key, say = os.environ.get("GOOGLE_TTS_KEY", ""), freevoice.clean(text)
    if not say:
        return False
    voice = VOICES.get(str(gender or "").lower(), VOICES["female"])
    if key:
        try:
            base = os.environ.get("TTS_BASE", "https://texttospeech.googleapis.com").rstrip("/")
            r = requests.post(base + "/v1/text:synthesize", params={"key": key}, timeout=90, json={
                "input": {"text": say}, "voice": {"languageCode": "hi-IN", "name": voice},
                "audioConfig": {"audioEncoding": "MP3"}})
            audio = base64.b64decode(r.json().get("audioContent", "")) if r.status_code == 200 else b""
            if len(audio) > 1000:
                open(out_mp3, "wb").write(audio)
                log("आवाज़: Google " + voice)
                return True
            log(f"Google आवाज़ नहीं बनी (HTTP {r.status_code}) — बैकअप आवाज़")
        except Exception as e:  # noqa: BLE001  (त्रुटि में key वाला पता आ सकता है, इसलिए सिर्फ़ प्रकार)
            log(f"Google आवाज़ विफल ({type(e).__name__}) — बैकअप आवाज़")
    else:
        log("GOOGLE_TTS_KEY नहीं मिली — बैकअप आवाज़")
    return freevoice.make(say, gender, out_mp3, log=log)
