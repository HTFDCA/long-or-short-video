"""Offline tests (no network). Unit checks always run; the render test runs only when ffmpeg, numpy and
scipy are installed:  python3 tests/test_video.py"""
import json
import random
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import long_or_short as V  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "trades_example.csv"


def fake_1m(session, symbol, start_ms, end_ms):
    """Synthetic 1m candles: drift to E1 before the signal, run through the ladder, come back to the exit."""
    tr = V.load_trades(EXAMPLE)[0]
    e = tr["entries"]
    random.seed(symbol)
    pts = [(start_ms, e[0] * 0.982), (tr["sig_ms"], e[0] * 1.001), (tr["sig_ms"] + 3 * V.MIN_MS, e[4] * 1.002),
           (tr["sig_ms"] + 60 * V.MIN_MS, e[4] * 1.006), (tr["close_ms"], tr["exit"] * 0.999), (end_ms + V.MIN_MS, tr["exit"])]
    out, t, p = {}, start_ms // V.MIN_MS * V.MIN_MS, pts[0][1]
    while t <= end_ms:
        k = next(i for i in range(len(pts) - 1) if pts[i][0] <= t < pts[i + 1][0]) if t < pts[-1][0] else len(pts) - 2
        (a, pa), (b, pb) = pts[k], pts[k + 1]
        c = pa + (pb - pa) * (t - a) / (b - a) + random.gauss(0, pa * 0.0008)
        out[t] = [p, max(p, c) * 1.0005, min(p, c) * 0.9995, c]
        p, t = c, t + V.MIN_MS
    return out


def test_load_and_pick():
    trades = V.load_trades(EXAMPLE)
    assert len(trades) == 1
    t = trades[0]
    assert t["side"] == "short" and len(t["entries"]) == 8 and t["lev"] == 5 and t["avg"] == 0.02630738
    loss = dict(t, roi=-12.0, symbol="LOSSUSDT")
    small = dict(t, roi=2.0, symbol="SMALLUSDT")
    assert [x["symbol"] for x in V.candidates([small, t, loss])] == ["ZETAUSDT", "SMALLUSDT"]
    assert V.candidates([small, t, loss], min_roi=3.0)[0]["symbol"] == "ZETAUSDT"
    assert V.candidates([t], sent={V.trade_key(t)}) == []
    assert [x["symbol"] for x in V.candidates([loss], symbol="lossusdt", wins_only=False)] == ["LOSSUSDT"]


def test_fills_and_avg():
    tr = dict(V.load_trades(EXAMPLE)[0], avg=None, weights=[30, 30, 15, 10, 8, 7, 0, 0])
    V.get_1m = fake_1m
    sc = V.Scene(tr, V.build_candles(None, tr))
    assert sorted(sc.fill) == [0, 1, 2, 3, 4], sorted(sc.fill)          # E6..E8 never reached
    w = [30, 30, 15, 10, 8]
    assert abs(sc.avg - sum(tr["entries"][k] * w[k] for k in range(5)) / sum(w)) < 1e-12
    cap = sc.caption()
    assert len(cap) <= 280 and "$ZETA" in cap and "6.43" not in cap          # the caption keeps the quiz


def test_no_private_data():
    """The public skill must not carry channel links, tokens or server paths."""
    bad = ["t.me/", "secrets.yaml", "bot_token="]
    for p in list((ROOT / "scripts").glob("*.py")) + list((ROOT / "examples").glob("*")):
        s = p.read_text(encoding="utf-8")
        for b in bad:
            assert b not in s, f"{b} in {p.name}"


def test_render_offline(out="/tmp/los_test/video.mp4"):
    if not shutil.which("ffmpeg"):
        print("skip render: no ffmpeg")
        return
    try:
        import numpy  # noqa: F401
        import scipy  # noqa: F401
    except ImportError:
        print("skip render: no numpy / scipy")
        return
    V.get_1m = fake_1m
    sys.argv = ["x", str(EXAMPLE), "--config", str(ROOT / "examples" / "config_example.json"), "--out", out]
    assert V.main() == 0
    assert Path(out).stat().st_size > 100_000
    assert len(Path(out).with_suffix(".txt").read_text(encoding="utf-8")) <= 280


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
