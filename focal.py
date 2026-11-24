"""
फ़ोटो में लोग कहाँ हैं — ताकि PDF, Short और थंबनेल में फ़ोटो काटते समय किसी का सिर न कटे।

चेहरे ढूँढना: OpenCV का YuNet (छोटा, सटीक; बगल से दिखते और माइक पकड़े चेहरे भी) —
मॉडल पहली बार GitHub (opencv_zoo) से आता है, SHA-256 जाँचकर models/ में रहता है।
वह न मिले तो OpenCV के पुराने Haar-cascade; वह भी न हो तो "ऊपर का एक-तिहाई"।

काटना: खाँचे को फ़ोटो पर खिसकाकर वह जगह चुनते हैं जिसमें सबसे ज़्यादा (बड़े) चेहरे
सिर समेत पूरे आ जाएँ — मंच के पीछे पोस्टर वाले छोटे चेहरों से ज़्यादा वज़न असली लोगों को।
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

YUNET_URL = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
YUNET_SHA = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
MODEL_DIR = Path(os.environ.get("NB_MODEL_DIR", Path(__file__).resolve().parent / "models"))
DEFAULT_Y = 0.30   # चेहरा न मिले: ऊपर का हिस्सा (लोग/मंच अक्सर वहीं)

_yunet_path: str | None | bool = False
_haar = None


def _model() -> str | None:
    """YuNet मॉडल का पता (ज़रूरत हो तो एक बार डाउनलोड) — न मिले तो None"""
    global _yunet_path
    if _yunet_path is not False:
        return _yunet_path  # type: ignore[return-value]
    p = MODEL_DIR / "face_detection_yunet_2023mar.onnx"
    try:
        if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != YUNET_SHA:
            import requests
            r = requests.get(YUNET_URL, timeout=60)
            r.raise_for_status()
            if hashlib.sha256(r.content).hexdigest() != YUNET_SHA:
                raise RuntimeError("मॉडल की जाँच (SHA-256) नहीं मिली")
            MODEL_DIR.mkdir(parents=True, exist_ok=True)
            p.write_bytes(r.content)
        _yunet_path = str(p)
    except Exception:  # noqa: BLE001  (इंटरनेट/OpenCV नहीं — Haar पर)
        _yunet_path = None
    return _yunet_path  # type: ignore[return-value]


def _gray_bgr(src):
    import cv2
    import numpy as np
    if isinstance(src, (str, os.PathLike)):
        img = cv2.imread(str(src), cv2.IMREAD_COLOR)
    else:
        img = np.asarray(src.convert("RGB"))[:, :, ::-1].copy()
    return img


def detect(src) -> list[tuple[float, float, float, float, float]]:
    """चेहरे: [(x, y, w, h, भरोसा)] — सब 0..1 में (फ़ोटो की चौड़ाई/ऊँचाई के हिस्से)"""
    try:
        import cv2
    except Exception:  # noqa: BLE001
        return []
    img = _gray_bgr(src)
    if img is None:
        return []
    h0, w0 = img.shape[:2]
    s = min(1.0, 1000 / max(h0, w0))
    if s < 1.0:
        img = cv2.resize(img, (int(w0 * s), int(h0 * s)), interpolation=cv2.INTER_AREA)
    h, w = img.shape[:2]
    out = []
    m = _model()
    if m and hasattr(cv2, "FaceDetectorYN"):
        try:
            det = cv2.FaceDetectorYN.create(m, "", (w, h), 0.62, 0.3, 5000)
            _, fs = det.detect(img)
            for f in (fs if fs is not None else []):
                x, y, fw, fh, sc = float(f[0]), float(f[1]), float(f[2]), float(f[3]), float(f[-1])
                if fw >= min(w, h) * 0.018:
                    out.append((max(0.0, x / w), max(0.0, y / h), fw / w, fh / h, sc))
            return out
        except Exception:  # noqa: BLE001
            out = []
    global _haar
    if _haar is None:
        try:
            _haar = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
            if _haar.empty():
                _haar = False
        except Exception:  # noqa: BLE001
            _haar = False
    if _haar:
        g = cv2.equalizeHist(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
        mn = max(24, int(min(w, h) * 0.035))
        for (x, y, fw, fh) in _haar.detectMultiScale(g, scaleFactor=1.1, minNeighbors=6, minSize=(mn, mn)):
            out.append((x / w, y / h, fw / w, fh / h, 0.7))
    return out


def best_offset(iw: float, ih: float, bw: float, bh: float, faces: list) -> tuple[float, float]:
    """(iw×ih) फ़ोटो को (bw×bh) खाँचे में भरकर काटना है — बायाँ/ऊपरी खिसकाव (बड़ी की गई फ़ोटो के पिक्सेल में)
    ताकि सबसे ज़्यादा चेहरे सिर समेत अंदर रहें"""
    r = max(bw / iw, bh / ih)
    sw, sh = iw * r, ih * r
    ox, oy = max(0.0, sw - bw), max(0.0, sh - bh)
    if not faces:
        return ox / 2, oy * DEFAULT_Y
    # हर चेहरे का "सिर समेत" डिब्बा: ऊपर बाल/पगड़ी/मुकुट के लिए 60%, नीचे ठुड्डी के लिए 15%
    boxes = []
    for x, y, w, h, sc in faces:
        boxes.append(((x - w * 0.15) * sw, (y - h * 0.6) * sh, (x + w * 1.15) * sw, (y + h * 1.15) * sh, (w * h) * sc))
    big = max(b[4] for b in boxes)
    wt = sum(b[4] for b in boxes)
    cx = sum((b[0] + b[2]) / 2 * b[4] for b in boxes) / wt
    cy = sum((b[1] + b[3]) / 2 * b[4] for b in boxes) / wt

    def score(dx: float, dy: float) -> tuple[float, float]:
        s = 0.0
        for x0, y0, x1, y1, a in boxes:
            if x0 >= dx - 1 and x1 <= dx + bw + 1 and y0 >= dy - 1 and y1 <= dy + bh + 1:
                s += a / big if a >= big * 0.3 else a / big * 0.3  # पीछे के छोटे चेहरे (पोस्टर/भीड़) कम वज़न
        return s, -abs(dx + bw / 2 - cx) - abs(dy + bh / 2 - cy)

    steps = 40
    cand = [(ox * i / steps if ox else 0.0, oy * j / steps if oy else 0.0)
            for i in range(steps + 1 if ox else 1) for j in range(steps + 1 if oy else 1)]
    best = max(cand, key=lambda c: score(*c))
    if score(*best)[0] == 0:  # कोई चेहरा पूरा नहीं आता — सबसे बड़े चेहरे का ऊपरी हिस्सा बीच में
        b = max(boxes, key=lambda b: b[4])
        best = (min(max(0.0, (b[0] + b[2]) / 2 - bw / 2), ox), min(max(0.0, b[1] - bh * 0.1), oy))
    return best


def faces_attr(path: str) -> str:
    """PDF के <img data-f="…"> के लिए: "x,y,w,h,s;…" (ज़्यादा से ज़्यादा 30 बड़े चेहरे)"""
    try:
        fs = sorted(detect(path), key=lambda f: -f[2] * f[3])[:30]
    except Exception:  # noqa: BLE001
        fs = []
    return ";".join(",".join(f"{v:.4f}" for v in f) for f in fs)


def smart_crop(img, w: int, h: int):
    """PIL फ़ोटो को (w×h) में भरकर, चेहरे बचाकर काटें"""
    from PIL import Image
    r = max(w / img.width, h / img.height)
    big = img.resize((max(w, int(img.width * r + 0.5)), max(h, int(img.height * r + 0.5))), Image.LANCZOS)
    try:
        fs = detect(img)
    except Exception:  # noqa: BLE001
        fs = []
    x, y = best_offset(img.width, img.height, w, h, fs)
    x, y = int(min(max(0, x), big.width - w)), int(min(max(0, y), big.height - h))
    return big.crop((x, y, x + w, y + h))
