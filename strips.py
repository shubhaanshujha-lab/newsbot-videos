"""नए AI-चित्र वाले ढाँचों (3D/असली, फ़्लैट 2D, रेखा/चॉक) में पट्टी — हर दृश्य के अपने ffmpeg में ही
(वीडियो दोबारा encode नहीं होता, इसलिए GitHub मिनट लगभग उतने ही)। कई पट्टियाँ हों तो वीडियो का समय बाँटकर बारी-बारी।"""
from __future__ import annotations

_S: dict = {"bls": None, "t": 0.0, "total": 0.0, "tmp": None}


def begin(job: dict, brand: dict, tmp: str, total: float, bottom: int, hmax: int = 240) -> int:
    import render as R
    bls = [b for b in (R.banner_layer(bn, brand, tmp, R.BANNER_W, R.BANNER_MIN_H, hmax, bottom, f"strip{k}")
                       for k, bn in enumerate(R.job_banners(job))) if b]
    _S.update(bls=bls or None, t=0.0, total=max(1.0, float(total)), tmp=tmp)
    return len(bls)


def end() -> None:
    _S.update(bls=None, t=0.0, total=0.0, tmp=None)


def scene_args(dur: float) -> list[str]:
    """दृश्य के ffmpeg में "-i -" (इनपुट 0) के ठीक बाद जोड़ें: पट्टी के इनपुट + filter + map। पट्टी न हो तो []"""
    bls = _S.get("bls")
    if not bls:
        return []
    import render as R
    t0 = _S["t"]
    _S["t"] = t0 + max(0.0, float(dur))
    mid = t0 + dur / 2  # दृश्य के बीच का समय तय करे कि कौन-सी पट्टी
    bl = bls[min(len(bls) - 1, int(mid / (_S["total"] / len(bls))))]
    cmd: list[str] = []
    fc: list[str] = ["[0:v]scale=1080:1920,setsar=1[sv]"]
    try:
        _, last = R.overlay_banner(cmd, fc, 1, "sv", bl, dur, _S["tmp"], R.BANNER_X, R.FPS, fade=t0 < 0.01)
    except Exception:  # noqa: BLE001
        return []
    return cmd + ["-filter_complex", ";".join(fc), "-map", f"[{last}]"]
