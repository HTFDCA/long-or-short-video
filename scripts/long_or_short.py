#!/usr/bin/env python3
"""
long_or_short.py - "LONG or SHORT?" quiz video of one closed crypto trade
(TikTok / Reels / YouTube Shorts / X, 1080x1920, 30 fps, 17 s) + a post caption.

Scene:
  0.0-1.5  "LONG or SHORT?" + 40 context candles before the signal build up
  1.5-3.6  freeze at the signal candle, "?" over the hidden future, 3-2-1 timer,
           "Your call? Comment L or S before the reveal"
  3.6      answer pill "Our trading system: SHORT / LONG"
  3.9-4.8  stop (solid yellow) + every entry level of the signal (cyan dashed, E1..En)
  5.0-11.4 trade candles; a level that fills pops a dot and fades out,
           the average entry shows as a dotted line (red for a short, green for a long)
  12.0     result card "+X.XX%  ROI on margin · Nx · duration"
  15.0     end card: "Real trade · date · account note", call to action, disclaimer

Input: CSV, JSON or JSONL of CLOSED trades, one per row (see examples/trades_example.csv):
  open_time   UTC signal / first entry time, e.g. "2026-12-13 12:45"
  close_time  UTC close time
  symbol      Bybit USDT perpetual, e.g. ZETAUSDT
  side        long / short
  entries     entry levels E1..En (CSV: ';'-separated, JSON: list); one price is fine
  exit        average exit price
  roi_pct     result in % of margin (ROI), negative for a loss
  optional:   avg_entry (real average entry; otherwise the average of the filled levels, weighted by
              `weights`), weights (';'-separated, e.g. 30;30;15;10;8;7), leverage (default 5),
              stop (stop-loss price), e1_market (true = E1 at market at open_time, default true)

Candles: public Bybit API (1m klines, no API key), aggregated so the trade has <= 32 candles.
Texts: JSON config, see examples/config_example.json. Frames: Pillow. Audio: generated beat + SFX.
Telegram (optional, --send): bot token and chat id come ONLY from the environment
(TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID) or --chat; nothing secret is stored in files.

Usage:
  python3 long_or_short.py trades.csv                       best winning trade -> long_or_short_<SYM>.mp4
  python3 long_or_short.py trades.csv --list                show the candidates, render nothing
  python3 long_or_short.py trades.csv --symbol ZETAUSDT     this trade
  python3 long_or_short.py trades.csv --since-hours 24 --send --sent-file sent.json   (cron)
  python3 long_or_short.py trades.csv --config my_texts.json --out quiz.mp4 --no-credit

Needs: ffmpeg in PATH, pip install requests numpy scipy pillow; the Inter font is recommended
(apt install fonts-inter, or put Inter*.otf into scripts/fonts/ or $LOS_FONT_DIR).

Not financial advice. The video shows a real past trade; it is not a prediction.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
KLINE_URL = "https://api.bybit.com/v5/market/kline"
INTERVALS = [1, 3, 5, 15, 30, 60, 120, 240]
CREDIT = "made with long-or-short-video · github.com/HTFDCA"

MIN_MS = 60_000
CONTEXT = 40                      # candles before the signal
MAX_TRADE_CANDLES = 32            # candles from the signal to the close
W, H, FPS, DUR = 1080, 1920, 30, 17.0

FONT_DIRS = [Path(p) for p in [os.environ.get("LOS_FONT_DIR", "")] if p] + [
    HERE / "fonts", Path("/usr/share/fonts/opentype/inter"), Path("/usr/share/fonts/truetype/inter"),
    Path("/usr/local/share/fonts"), Path.home() / ".fonts", Path.home() / ".local/share/fonts",
    Path("/Library/Fonts"), Path.home() / "Library/Fonts",
    Path(os.environ.get("LOCALAPPDATA", "~")) / "Microsoft/Windows/Fonts", Path("C:/Windows/Fonts")]
FONT_FALLBACK = {"InterDisplay-Black.otf": ["Inter-Black.otf", "Inter-ExtraBold.otf", "Inter-Bold.otf"],
                 "InterDisplay-Bold.otf": ["Inter-Bold.otf"]}
SYSTEM_FALLBACK = [Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
                   Path("/Library/Fonts/Arial Bold.ttf"), Path("C:/Windows/Fonts/arialbd.ttf")]

BG = (9, 13, 22); GRID = (26, 34, 51); TXT = (236, 240, 245); MUT = (139, 149, 167)
GRN = (34, 197, 94); RED = (239, 68, 68); AMB = (245, 158, 11); CYA = (34, 211, 238)

# timeline, seconds
T_PRE0, T_PRE1 = 0.25, 1.45       # context candles build
T_Q = 1.45                        # freeze + question
T_TIMER = (1.6, 3.6)              # 3-2-1
T_REV = 3.6                       # answer
T_LINES = (3.9, 4.8)              # stop + entry levels draw in
T_TR0, T_TR1 = 5.0, 11.4          # trade candles
T_RES = 12.0                      # result card
T_END = 15.0                      # end card

CX0, CX1, CY0, CY1 = 60, 915, 520, 1400     # chart box (right edge leaves room for TikTok buttons)
SS = 2                                      # supersampling of the chart layer

DEFAULT_CONFIG = {
    "comment_title": "Your call?",
    "comment_sub": "Comment L or S before the reveal",
    "answer_label": "Our trading system:",
    "exit_win": "Exit",
    "exit_loss": "Stop-loss exit",
    "result_note": "ROI on margin",
    "end_title": "Real trade",
    "account_note": "Bybit perp",
    "cta": "Follow for more",
    "disclaimer": "Not financial advice. Leverage can lose you money.",
    "caption": "LONG or SHORT? ${sym}, {tf} chart. Comment your call before the reveal. "
               "Real trade, {lev}x. NFA",
    "hashtags": "#crypto #trading #{sym_lower}",
}


# =============================
# INPUT
# =============================

def num(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def parse_time(v):
    s = str(v).strip()
    if s.replace(".", "", 1).isdigit():
        x = float(s)
        return datetime.fromtimestamp(x / 1000 if x > 1e11 else x, timezone.utc)
    s = s.replace("Z", "+00:00").replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S%z", "%Y-%m-%d %H:%M%z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            d = datetime.strptime(s, fmt)
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def num_list(v):
    if v is None or v == "":
        return []
    if isinstance(v, str):
        v = [x for x in v.replace("|", ";").split(";") if x.strip()]
    return [float(x) for x in v]


def load_trades(path):
    path = Path(path)
    if path.suffix.lower() in (".jsonl", ".ndjson"):
        raw = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    elif path.suffix.lower() == ".json":
        raw = json.loads(path.read_text(encoding="utf-8"))
    else:
        with path.open(encoding="utf-8-sig", newline="") as f:
            raw = list(csv.DictReader(f))
    out = []
    for i, r in enumerate(raw, 1):
        try:
            entries = num_list(r["entries"])
            assert entries, "no entries"
            side = str(r["side"]).strip().lower()
            side = {"buy": "long", "sell": "short"}.get(side, side)
            assert side in ("long", "short"), f"side {r['side']}"
            t0, t1 = parse_time(r["open_time"]), parse_time(r["close_time"])
            assert t1 > t0, "close_time must be after open_time"
            weights = num_list(r.get("weights"))
            e1m = str(r.get("e1_market", "true")).strip().lower() not in ("0", "false", "no", "limit")
            out.append({"row": i, "symbol": str(r["symbol"]).strip().upper(), "side": side, "entries": entries,
                        "exit": float(r["exit"]), "roi": float(r["roi_pct"]), "avg": num(r.get("avg_entry")),
                        "weights": weights if len(weights) >= len(entries) else None,
                        "lev": num(r.get("leverage")) or 5, "stop": num(r.get("stop")), "e1_market": e1m,
                        "sig_ms": int(t0.timestamp() * 1000), "close_ms": int(t1.timestamp() * 1000)})
        except Exception as e:
            print(f"[INPUT] row {i} skipped: {e}", file=sys.stderr)
    return out


def trade_key(tr):
    return f"{tr['symbol']}|{tr['side']}|{tr['sig_ms']}"


def load_sent(path):
    try:
        return set(json.loads(Path(path).read_text(encoding="utf-8")))
    except Exception:
        return set()


def save_sent(path, keys):
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(sorted(keys)[-2000:], ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def candidates(trades, min_roi=0.0, sent=(), symbol=None, since_ms=None, wins_only=True):
    """Best ROI first. By default only winners above min_roi (the quiz shows a trade worth guessing)."""
    out = []
    for t in trades:
        if symbol and t["symbol"] != symbol.upper():
            continue
        if since_ms and t["close_ms"] < since_ms:
            continue
        if wins_only and t["roi"] <= min_roi:
            continue
        if trade_key(t) in sent:
            continue
        out.append(t)
    return sorted(out, key=lambda t: -t["roi"])


def check_tools():
    missing = []
    if not shutil.which("ffmpeg"):
        missing.append("ffmpeg (install it and make sure it is in PATH)")
    for mod, hint in (("numpy", "pip install numpy"), ("scipy", "pip install scipy")):
        try:
            __import__(mod)
        except ImportError:
            missing.append(f"{mod} ({hint})")
    if missing:
        raise SystemExit("Missing: " + "; ".join(missing))


# =============================
# CANDLES (public Bybit API)
# =============================

def get_1m(session, symbol, start_ms, end_ms):
    """1m klines [start_ms, end_ms] oldest first: {ts: [o, h, l, c]}."""
    out, cur = {}, start_ms
    while cur <= end_ms:
        stop = min(end_ms, cur + 999 * MIN_MS)
        data = None
        for attempt in range(4):
            try:
                data = session.get(KLINE_URL, params={"category": "linear", "symbol": symbol, "interval": "1",
                                                      "start": cur, "end": stop, "limit": 1000}, timeout=15).json()
                if data.get("retCode") == 0:
                    break
            except Exception as e:
                data = {"retMsg": str(e)}
            time.sleep(0.7 * (attempt + 1))
        if not data or data.get("retCode") != 0:
            raise RuntimeError(f"{symbol} klines: {(data or {}).get('retMsg')}")
        for k in (data.get("result") or {}).get("list") or []:
            out[int(k[0])] = [float(k[1]), float(k[2]), float(k[3]), float(k[4])]
        cur = stop + MIN_MS
        time.sleep(0.15)
    return out


def build_candles(session, tr):
    """CONTEXT candles before the signal + trade candles up to the close (cut at the close minute)."""
    sig_m = tr["sig_ms"] // MIN_MS * MIN_MS
    close_m = tr["close_ms"] // MIN_MS * MIN_MS
    span = max(1, (close_m - sig_m) // MIN_MS + 1)
    iv = next((i for i in INTERVALS if math.ceil(span / i) + 1 <= MAX_TRADE_CANDLES), INTERVALS[-1])
    ivms = iv * MIN_MS
    b_sig = sig_m // ivms * ivms
    b_close = close_m // ivms * ivms
    b0 = b_sig - CONTEXT * ivms
    m1 = get_1m(session, tr["symbol"], b0, close_m)
    keys = sorted(m1)
    candles, last_c, entry_i = [], None, None
    for b in range(b0, b_close + ivms, ivms):
        mins = [m1[t] for t in keys if b <= t < b + ivms and t <= close_m]
        if mins:
            c = [mins[0][0], max(m[1] for m in mins), min(m[2] for m in mins), mins[-1][3]]
        elif last_c is not None:
            c = [last_c] * 4
        else:
            continue
        if b == b_sig:
            entry_i = len(candles)
        candles.append(c)
        last_c = c[3]
    if entry_i is None or entry_i < 5 or len(candles) - entry_i < 1:
        raise RuntimeError(f"{tr['symbol']}: not enough candles around the signal")
    return candles, entry_i, iv


# =============================
# FONTS / EASING / FORMAT
# =============================

_fonts = {}
_warned = []


def font_path(name):
    for n in [name] + FONT_FALLBACK.get(name, []):
        for d in FONT_DIRS:
            if (d / n).exists():
                return str(d / n)
    for p in SYSTEM_FALLBACK:
        if p.exists():
            if not _warned:
                print(f"[FONT] Inter not found, using {p.name} (apt install fonts-inter for the intended look)")
                _warned.append(1)
            return str(p)
    raise RuntimeError(f"font {name} not found: install Inter (apt install fonts-inter) "
                       f"or put Inter*.otf into {HERE / 'fonts'}")


def F(name, size):
    k = (name, size)
    if k not in _fonts:
        _fonts[k] = ImageFont.truetype(font_path(name), size)
    return _fonts[k]


def cl(x, a=0.0, b=1.0): return a if x < a else b if x > b else x
def seg(t, a, b): return cl((t - a) / (b - a))
def eo(x): x = cl(x); return 1 - (1 - x) ** 3


def eb(x):
    x = cl(x); c1 = 1.70158; c3 = c1 + 1
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def fp(x):
    """Price with 4 significant digits, no exponent: 0.02614, 1.752, 98123."""
    if not x:
        return "0"
    dec = max(0, 3 - int(math.floor(math.log10(abs(x)))))
    return f"{x:.{dec}f}"


def fmt_dur(ms):
    m = max(1, int(ms // MIN_MS))
    d, rem = divmod(m, 1440)
    h, mm = divmod(rem, 60)
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {mm}m"
    return f"{mm}m"


def iv_name(iv):
    return f"{iv // 60}h" if iv >= 60 else f"{iv}m"


def fills_from_path(C, entry_i, E, short, market_e1):
    """[(k, candle index, fraction inside the candle)] in fill order, like daily_video.trade_data."""
    def path(c):
        o, h, l, cc = c
        return [o, l, h, cc] if cc >= o else [o, h, l, cc]
    out = []
    for k, price in enumerate(E):
        if k == 0 and market_e1:
            out.append((0, entry_i, 0.0))
            continue
        hit = None
        for i in range(entry_i, len(C)):
            pts = path(C[i])
            for s in range(3):
                p0, p1 = pts[s], pts[s + 1]
                if (short and p0 < price <= p1) or (not short and p0 > price >= p1):
                    hit = (i, (s + (price - p0) / (p1 - p0)) / 3)
                    break
            if hit:
                break
        if not hit:
            break                                    # later entries cannot fill before this one
        out.append((k, hit[0], hit[1]))
    return out


# =============================
# SCENE
# =============================


class Scene:
    def __init__(self, tr, cd, cfg=None, credit=True):
        self.cfg = dict(DEFAULT_CONFIG, **(cfg or {}))
        self.credit = credit
        self.C, self.entry_i, self.iv = cd
        self.C = self.C[max(0, self.entry_i - CONTEXT):]
        self.entry_i = min(self.entry_i, CONTEXT)
        self.N = len(self.C)
        self.x_i = self.N - 1
        self.side = tr["side"].upper()
        self.short = self.side == "SHORT"
        self.sym = tr["symbol"][:-4] if tr["symbol"].endswith("USDT") else tr["symbol"]
        self.E = tr["entries"]
        self.sl = tr["stop"]
        self.exitp = tr["exit"]
        self.res = tr["roi"]
        self.win = self.res >= 0
        self.res_col = GRN if self.win else RED
        self.lev = tr["lev"]
        self.dur = fmt_dur(tr["close_ms"] - tr["sig_ms"])
        d = datetime.fromtimestamp(tr["sig_ms"] / 1000, timezone.utc)
        self.date = f"{d.day} {d:%b %Y}"
        self.side_col = RED if self.short else GRN

        fl = fills_from_path(self.C, self.entry_i, self.E, self.short, tr["e1_market"])
        if not fl:                                   # a closed trade had at least its first entry
            fl = [(0, self.entry_i, 0.0)]
        self.fill = {}
        used_t = []
        for k, i, frac in fl:
            t = self.cand_time(i) + (0.18 * frac if i > self.entry_i else 0.0)
            while any(abs(t - u) < 0.05 for u in used_t):   # several levels in one candle pop one by one
                t += 0.07
            used_t.append(t)
            self.fill[k] = t
        self.nf = len(self.fill)
        self.avg_t = max(self.fill.values()) + 0.5   # average entry known once the last level filled
        if tr["avg"] is not None:
            self.avg = tr["avg"]
        else:                                        # weighted average of the levels that filled
            w = tr["weights"] or [1.0] * len(self.E)
            ks = sorted(self.fill)
            self.avg = sum(self.E[k] * w[k] for k in ks) / sum(w[k] for k in ks)

        pre = self.C[:self.entry_i]
        self.pre_lo = min(c[2] for c in pre)
        self.pre_hi = max(c[1] for c in pre)
        every = [c[1] for c in self.C] + [c[2] for c in self.C] + self.E + [self.avg, self.exitp] + \
            ([self.sl] if self.sl else [])
        self.full_lo, self.full_hi = min(every), max(every)
        self.lo = self.hi = 0.0
        self.groups = None

    # ---- geometry
    def cand_time(self, i):
        if i < self.entry_i:
            return T_PRE0 + i * (T_PRE1 - T_PRE0) / self.entry_i
        return T_TR0 + (i - self.entry_i) * (T_TR1 - T_TR0) / (self.N - self.entry_i)

    def set_range(self, t):
        k = eo(seg(t, T_LINES[0] - 0.3, T_LINES[0] + 0.4))
        lo = self.pre_lo + (self.full_lo - self.pre_lo) * k
        hi = self.pre_hi + (self.full_hi - self.pre_hi) * k
        pad = (hi - lo) * 0.05
        self.lo, self.hi = lo - pad, hi + pad

    def px(self, i): return CX0 + (i + 0.5) * (CX1 - CX0) / self.N
    def py(self, p): return CY1 - (p - self.lo) / (self.hi - self.lo) * (CY1 - CY0)

    def lvl_alpha(self, t, k):
        """1 while a level waits; fades out once it is filled."""
        if k not in self.fill:
            return 1.0
        return 1 - seg(t, self.fill[k] + 0.25, self.fill[k] + 0.6)

    def tag_groups(self):
        """Entry tags: levels a few px apart share one tag ("E2–E4"); tags never overlap each other or Stop."""
        self.set_range(DUR)
        ys = [self.py(e) for e in self.E]
        groups = [[0]]                       # E1 tag sits on the far side of its line, so it never collides
        for k, y in sorted(list(enumerate(ys))[1:], key=lambda z: z[1]):
            if len(groups) > 1 and y - ys[groups[-1][-1]] < 40:
                groups[-1].append(k)
            else:
                groups.append([k])
        out = []
        for g in groups:
            g = sorted(g)
            name = f"E{g[0] + 1}" if len(g) == 1 else f"E{g[0] + 1}–E{g[-1] + 1}"
            price = fp(self.E[g[0]]) if len(g) == 1 else f"{fp(self.E[g[0]])}–{fp(self.E[g[-1]])}"
            out.append((g, f"{name}  {price}"))
        return out

    # ---- drawing helpers
    @staticmethod
    def pill(img, x, cy, s, f, fg, bg, alpha=1.0, pad=(34, 16), anchor="m"):
        if alpha <= 0:
            return
        bb = ImageDraw.Draw(img).textbbox((0, 0), s, font=f)
        w, h = bb[2] - bb[0] + pad[0] * 2, bb[3] - bb[1] + pad[1] * 2
        x0 = x - w / 2 if anchor == "m" else x
        lay = Image.new("RGBA", img.size, (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
        d.rounded_rectangle((x0, cy - h / 2, x0 + w, cy + h / 2), radius=h / 2, fill=bg + (int(255 * alpha),))
        d.text((x0 + w / 2, cy), s, font=f, fill=fg + (int(255 * alpha),), anchor="mm")
        img.alpha_composite(lay)

    @staticmethod
    def tag(dl, y, s, col, f, al):
        bb = dl.textbbox((CX0 + 14, y), s, font=f, anchor="lm")
        dl.rounded_rectangle((bb[0] - 10, bb[1] - 7, bb[2] + 10, bb[3] + 7), radius=8,
                             fill=BG + (int(al * 0.85),), outline=col + (int(al * 0.6),), width=2)
        dl.text((CX0 + 14, y), s, font=f, fill=col + (al,), anchor="lm")

    # ---- chart layer (supersampled)
    def chart(self, t):
        L = Image.new("RGBA", ((CX1 - CX0 + 200) * SS, (CY1 - CY0 + 120) * SS), (0, 0, 0, 0))
        d = ImageDraw.Draw(L)
        ox, oy = CX0 - 100, CY0 - 60
        P = lambda x, y: ((x - ox) * SS, (y - oy) * SS)
        px, py, ei = self.px, self.py, self.entry_i
        for k in range(6):
            y = CY0 + k * (CY1 - CY0) / 5
            d.line((*P(CX0, y), *P(CX1, y)), fill=GRID, width=SS)
        # hidden future zone while the question is up
        fz = 1 - seg(t, T_TR0 - 0.3, T_TR0 + 0.2)
        if fz > 0 and t >= T_Q - 0.2:
            a = int(70 * fz * seg(t, T_Q - 0.2, T_Q + 0.2))
            d.rectangle((*P(px(ei) - (CX1 - CX0) / self.N / 2, CY0), *P(CX1, CY1)), fill=(40, 60, 95, a))
        # stop + entry levels
        lk = seg(t, *T_LINES)
        if lk > 0:
            xs = px(ei) - 6
            xe = xs + (CX1 - xs) * eo(lk)
            if self.sl:
                y = py(self.sl)
                d.line((*P(xs, y), *P(xe, y)), fill=AMB + (255,), width=3 * SS)
            for k, e in enumerate(self.E):
                la = self.lvl_alpha(t, k)
                if la <= 0:
                    continue
                y, x = py(e), xs
                col = CYA + (int((255 if k == 0 else 170) * la),)
                while x < xe:
                    d.line((*P(x, y), *P(min(x + 8, xe), y)), fill=col, width=2 * SS); x += 16
        # average entry
        ak = seg(t, self.avg_t, self.avg_t + 0.4)
        if ak > 0:
            y, xs = py(self.avg), px(ei)
            xe = xs + (CX1 - xs) * eo(ak); x = xs; col = self.side_col + (255,)
            while x < xe:
                d.line((*P(x, y), *P(min(x + 7, xe), y)), fill=col, width=3 * SS); x += 13
        # candles
        bw = (CX1 - CX0) / self.N * 0.62
        for i, (o, h, l, c) in enumerate(self.C):
            ti = self.cand_time(i)
            k = seg(t, ti, ti + (0.12 if i < ei else 0.18))
            if k <= 0:
                continue
            x = px(i); col = GRN if c >= o else RED
            cc = o + (c - o) * eo(k)
            hh = max(o, cc) + (h - max(o, c)) * eo(k)
            ll = min(o, cc) - (min(o, c) - l) * eo(k)
            d.line((*P(x, py(hh)), *P(x, py(ll))), fill=col, width=2 * SS)
            y0, y1 = py(max(o, cc)), py(min(o, cc))
            if y1 - y0 < 1.5:
                y1 = y0 + 1.5
            d.rectangle((*P(x - bw / 2, y0), *P(x + bw / 2, y1)), fill=col)
        # fill dots
        for k, tk in self.fill.items():
            m = seg(t, tk, tk + 0.25)
            if m <= 0:
                continue
            i = next((i for i in range(ei, self.N) if self.cand_time(i) <= tk + 1e-6 and
                      (i == self.N - 1 or self.cand_time(i + 1) > tk + 1e-6)), ei)
            r, x, y = 9 * eb(m), px(i), py(self.E[k])
            d.ellipse((*P(x - r, y - r), *P(x + r, y + r)), fill=CYA + (255,), outline=BG, width=2 * SS)
        # question dot at the last close before the signal
        if T_Q <= t < T_TR0 + 0.1:
            x, y = px(ei - 1) + 14, py(self.C[ei - 1][3])
            pulse = 0.5 + 0.5 * math.sin((t - T_Q) * 7)
            r = 13 + 9 * pulse
            d.ellipse((*P(x - r, y - r), *P(x + r, y + r)), fill=(255, 255, 255, int(60 + 50 * pulse)))
            d.ellipse((*P(x - 9, y - 9), *P(x + 9, y + 9)), fill=(255, 255, 255, 255))
        # exit
        te = self.cand_time(self.x_i) + 0.2
        m = seg(t, te, te + 0.3)
        if m > 0:
            x, y = px(self.x_i), py(self.exitp); r = 12 * eb(m)
            d.ellipse((*P(x - r, y - r), *P(x + r, y + r)), fill=self.res_col + (255,), outline=(255, 255, 255, 255), width=2 * SS)
        L = L.resize((L.width // SS, L.height // SS), Image.LANCZOS)
        return L, (ox, oy)

    # ---- full frame
    def frame(self, t):
        if self.groups is None:
            self.groups = self.tag_groups()
        self.set_range(t)
        img = Image.new("RGBA", (W, H), BG + (255,))
        d = ImageDraw.Draw(img)
        # headline
        k = eb(seg(t, 0.0, 0.35))
        fH = F("InterDisplay-Black.otf", int(100 * (0.85 + 0.15 * k)))
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); dl = ImageDraw.Draw(lay)
        a = int(255 * cl(k))
        fo = F("InterDisplay-Bold.otf", 56)
        parts = [("LONG", fH, GRN), (" or ", fo, TXT), ("SHORT?", fH, RED)]
        ws = [dl.textlength(p, font=f) for p, f, _ in parts]
        x = 490 - sum(ws) / 2
        for (p, f, col), w in zip(parts, ws):
            dl.text((x, 250), p, font=f, fill=col + (a,), anchor="lm"); x += w
        img.alpha_composite(lay)
        self.pill(img, 490, 385, f"{self.sym}/USDT  ·  {iv_name(self.iv)}  ·  Bybit perp", F("Inter-SemiBold.otf", 34),
                  TXT, (24, 32, 48), cl(seg(t, 0.15, 0.4)))
        L, (ox, oy) = self.chart(t)
        img.alpha_composite(L, (ox, oy))
        d = ImageDraw.Draw(img)
        # tags: stop + entry levels (filled ones fade with their line), avg
        lk = seg(t, T_LINES[0] + 0.3, T_LINES[1])
        fT = F("Inter-Bold.otf", 26)
        if lk > 0:
            lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); dl = ImageDraw.Draw(lay)
            if self.sl:
                self.tag(dl, self.py(self.sl), f"Stop {fp(self.sl)}", AMB, F("Inter-Bold.otf", 28), int(255 * lk))
            stop_y = self.py(self.sl) if self.sl else None
            for g, s in self.groups:
                ga = min(self.lvl_alpha(t, k) for k in g)
                if ga <= 0:
                    continue
                ys = [self.py(self.E[k]) for k in g]
                # DCA levels lie above E1 for a short, below for a long: their tags go on that side,
                # the E1 tag on the other side of its line
                if g[0] == 0:
                    y = ys[0] + (26 if self.short else -26)
                else:
                    y = (min(ys) - 26) if self.short else (max(ys) + 26)
                if stop_y is not None and abs(y - stop_y) < 40:
                    y = stop_y + (40 if y > stop_y else -40)
                self.tag(dl, y, s, CYA, fT, int(255 * lk * ga))
            img.alpha_composite(lay)
        ak = seg(t, self.avg_t + 0.2, self.avg_t + 0.5)
        if ak > 0:
            lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); dl = ImageDraw.Draw(lay)
            y = self.py(self.avg) + (-30 if self.short else 30)
            self.tag(dl, y, f"Avg {fp(self.avg)}", self.side_col, F("Inter-Bold.otf", 28), int(255 * ak))
            img.alpha_composite(lay)
        # "?" over the hidden zone
        qk = seg(t, T_Q - 0.1, T_Q + 0.25) * (1 - seg(t, T_REV - 0.1, T_REV + 0.2))
        if qk > 0:
            lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); dl = ImageDraw.Draw(lay)
            dl.text(((self.px(self.entry_i) + CX1) / 2, (CY0 + CY1) / 2 - 40), "?",
                    font=F("InterDisplay-Black.otf", int(260 * (0.8 + 0.2 * eb(qk)))),
                    fill=TXT + (int(220 * qk),), anchor="mm")
            img.alpha_composite(lay)
        # timer 3-2-1
        a0, a1 = T_TIMER
        if a0 <= t < a1 + 0.15:
            step = (a1 - a0) / 3
            n = 3 - min(2, int((t - a0) / step)); fr = ((t - a0) % step) / step
            cx, cy, r = 870, 1500, 70
            d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=GRID, width=10)
            d.arc((cx - r, cy - r, cx + r, cy + r), -90, -90 + 360 * (1 - fr), fill=AMB, width=10)
            d.text((cx, cy + 2), str(n), font=F("InterDisplay-Black.otf", int(84 * (0.9 + 0.1 * eb(min(1, fr * 4))))),
                   fill=TXT, anchor="mm")
        # call to comment
        ck = seg(t, T_Q, T_Q + 0.3) * (1 - seg(t, T_REV, T_REV + 0.25))
        if ck > 0:
            lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); dl = ImageDraw.Draw(lay)
            dl.text((CX0, 1475), self.cfg["comment_title"], font=F("InterDisplay-Black.otf", 64), fill=TXT + (int(255 * ck),), anchor="ls")
            dl.text((CX0, 1540), self.cfg["comment_sub"], font=F("Inter-SemiBold.otf", 36),
                    fill=MUT + (int(255 * ck),), anchor="ls")
            img.alpha_composite(lay)
        # answer
        rk = seg(t, T_REV, T_REV + 0.35)
        if rk > 0 and t < T_RES:
            a = cl(rk) * (1 - seg(t, T_RES - 0.3, T_RES))
            self.pill(img, CX0, 1470, f"{self.cfg['answer_label']}  {self.side}", F("InterDisplay-Black.otf", 48),
                      (255, 255, 255), self.side_col, a, pad=(36, 20), anchor="l")
        # trade info lines
        t_e = self.cand_time(self.entry_i)
        if t_e <= t < T_RES:
            a = seg(t, t_e + 0.6, t_e + 1.0) * (1 - seg(t, T_RES - 0.3, T_RES))
            if a > 0:
                lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); dl = ImageDraw.Draw(lay)
                nf = sum(1 for tk in self.fill.values() if t >= tk)
                n_txt = f"{nf} of {len(self.E)} entries filled" if len(self.E) > 1 else "1 entry"
                av = f"  ·  avg {fp(self.avg)}" if t >= self.avg_t else ""
                dl.text((CX0, 1575), n_txt + av, font=F("Inter-Bold.otf", 38), fill=TXT + (int(255 * a),), anchor="ls")
                ex = seg(t, self.cand_time(self.x_i) + 0.2, self.cand_time(self.x_i) + 0.5)
                if ex > 0:
                    dl.text((CX0, 1630), f"{self.cfg['exit_win'] if self.win else self.cfg['exit_loss']}  {fp(self.exitp)}", font=F("Inter-Bold.otf", 38),
                            fill=self.res_col + (int(255 * a * ex),), anchor="ls")
                img.alpha_composite(lay)
        # result card
        k = seg(t, T_RES, T_RES + 0.5)
        if k > 0:
            lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); dl = ImageDraw.Draw(lay)
            dl.rectangle((0, 0, W, H), fill=BG + (int(232 * eo(k)),))
            img.alpha_composite(lay)
            e2 = 1 - seg(t, T_END - 0.3, T_END)
            lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); dl = ImageDraw.Draw(lay)
            cy = 940 - 30 * (1 - eb(k)); al = int(255 * cl(k) * e2)
            v = self.res * eo(seg(t, T_RES + 0.1, T_RES + 1.2))
            dl.text((490, cy - 170), f"{self.side}  {'✓' if self.win else '✗'}", font=F("InterDisplay-Black.otf", 72), fill=self.side_col + (al,), anchor="mm")
            dl.text((490, cy), f"{v:+.2f}%", font=F("InterDisplay-Black.otf", 210 if abs(self.res) < 100 else 170),
                    fill=self.res_col + (al,), anchor="mm")
            dl.text((490, cy + 150), f"{self.cfg['result_note']}  ·  {self.lev:g}x  ·  {self.dur}", font=F("Inter-SemiBold.otf", 42),
                    fill=TXT + (al,), anchor="mm")
            img.alpha_composite(lay)
        # end card
        k = seg(t, T_END, T_END + 0.4)
        if k > 0:
            lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); dl = ImageDraw.Draw(lay)
            al = int(255 * cl(k))
            dl.text((490, 800), self.cfg["end_title"], font=F("InterDisplay-Black.otf", 110), fill=TXT + (al,), anchor="mm")
            dl.text((490, 905), "  ·  ".join(x for x in (self.date, self.cfg["account_note"]) if x), font=F("Inter-SemiBold.otf", 40), fill=MUT + (al,), anchor="mm")
            img.alpha_composite(lay)
            if self.cfg["cta"]:
                self.pill(img, 490, 1060, self.cfg["cta"], F("InterDisplay-Black.otf", 56), (10, 14, 22), CYA,
                          cl(seg(t, T_END + 0.2, T_END + 0.6)), pad=(44, 22))
            lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); dl = ImageDraw.Draw(lay)
            dl.text((490, 1190), self.cfg["disclaimer"], font=F("Inter-Medium.otf", 30),
                    fill=MUT + (int(al * 0.9),), anchor="mm")
            if self.credit:
                dl.text((490, 1840), CREDIT, font=F("Inter-Medium.otf", 24), fill=MUT + (int(al * 0.6),), anchor="mm")
            img.alpha_composite(lay)
        # fade in / out
        f = min(seg(t, 0, 0.3), 1 - seg(t, DUR - 0.5, DUR))
        if f < 1:
            lay = Image.new("RGBA", (W, H), BG + (int(255 * (1 - f)),))
            img.alpha_composite(lay)
        return img.convert("RGB")

    def events(self):
        ev = [{"t": 0.2, "type": "whoosh"}]
        ev += [{"t": T_TIMER[0] + k * (T_TIMER[1] - T_TIMER[0]) / 3, "type": "tick"} for k in range(3)]
        ev += [{"t": T_REV, "type": "signal"}, {"t": T_LINES[0], "type": "level"}]
        last = -9.0
        for tk in sorted(self.fill.values()):            # one chime per group of fills close together
            if tk - last >= 0.3:
                ev.append({"t": round(tk, 3), "type": "fill"})
                last = tk
        ev += [{"t": self.cand_time(self.x_i) + 0.2, "type": "exit" if self.win else "stop"}, {"t": T_END, "type": "whoosh"}]
        return sorted(ev, key=lambda e: e["t"])


    def caption(self):
        """Post text for TikTok / X (<= 280 chars). Keeps the quiz: no direction, no result."""
        f = {"sym": self.sym, "sym_lower": self.sym.lower(), "tf": iv_name(self.iv), "lev": f"{self.lev:g}",
             "date": self.date}
        text = self.cfg["caption"].format(**f).strip()
        tags = self.cfg["hashtags"].format(**f).strip()
        if tags:
            text = f"{text[:279 - len(tags)]}\n{tags}"
        return text[:280]

# =============================
# AUDIO (generated beat + SFX, no samples)
# =============================

def make_audio(D, out_wav):
    import numpy as np
    from scipy.signal import butter, sosfilt
    from scipy.io import wavfile

    SR = 44100
    rng = np.random.default_rng(3)
    DUR = D["DUR"]
    N = int(SR * DUR)
    L, R, beat_bus, sfx = np.zeros(N), np.zeros(N), np.zeros(N), np.zeros(N)

    def t_arr(d): return np.arange(int(SR * d)) / SR

    def add(buf, sig, t0, gain=1.0):
        i = int(max(0, t0) * SR)
        if i >= N:
            return
        j = min(N, i + len(sig))
        buf[i:j] += sig[:j - i] * gain

    def bp(sig, lo, hi): return sosfilt(butter(2, [lo, hi], btype="band", fs=SR, output="sos"), sig)
    def hp(sig, f): return sosfilt(butter(2, f, btype="high", fs=SR, output="sos"), sig)
    def lp(sig, f): return sosfilt(butter(2, f, btype="low", fs=SR, output="sos"), sig)
    def note(n): return 440.0 * 2 ** ((n - 69) / 12)

    B = 60 / 100
    BAR = 4 * B

    def kick():
        t = t_arr(0.45)
        f = 45 + 85 * np.exp(-t * 28)
        ph = 2 * np.pi * np.cumsum(f) / SR
        return np.tanh(1.6 * np.sin(ph) * np.exp(-t * 7.5)) + 0.25 * np.exp(-t * 200) * rng.uniform(-1, 1, len(t))

    def clap():
        t = t_arr(0.3)
        n = rng.uniform(-1, 1, len(t))
        env = np.exp(-t * 18) + 0.6 * np.exp(-((t - 0.012) ** 2) / 1e-5)
        return bp(n, 900, 5000) * env * 1.4 + 0.25 * np.sin(2 * np.pi * 190 * t) * np.exp(-t * 30)

    def hat(open_=False):
        t = t_arr(0.25 if open_ else 0.06)
        return hp(rng.uniform(-1, 1, len(t)), 7000) * np.exp(-t * (14 if open_ else 70))

    K, CL, HC, HO = kick(), clap(), hat(), hat(True)
    chords = [[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]]
    roots = [45, 41, 36, 43]

    def pad(ch, d):
        t = t_arr(d)
        s = np.zeros(len(t))
        for n in ch:
            for det in (-0.08, 0.08):
                f = note(n + 12) * (1 + det / 100)
                s += np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t)
        env = np.minimum(1, t / 0.4) * np.minimum(1, (d - t) / 0.4)
        return lp(s, 1800) * env / 6

    def bass(n, d):
        t = t_arr(d)
        return np.tanh(2 * np.sin(2 * np.pi * note(n) * t)) * np.exp(-t * 2.2) * np.minimum(1, t / 0.005)

    drop, bar, tb = 5.0, 0, 0.0
    while tb < DUR:
        ci = bar % 4
        p_ = pad(chords[ci], BAR)
        add(L, p_, tb, 0.33)
        add(R, p_, tb, 0.33)
        for s16 in range(16):
            ts = tb + s16 * B / 4
            if ts >= DUR:
                break
            sw = 0.012 if s16 % 2 else 0
            if ts >= drop:
                if s16 in (0, 7, 10):
                    add(beat_bus, K, ts, 0.9)
                if s16 in (4, 12):
                    add(beat_bus, CL, ts, 0.45)
                if s16 in (0, 6, 10):
                    add(beat_bus, bass(roots[ci], B * 1.4), ts, 0.38)
            if s16 % 2 == 0:
                add(beat_bus, HC, ts + sw, 0.16 if ts >= drop else 0.08)
            if s16 == 14 and ts >= drop:
                add(beat_bus, HO, ts, 0.10)
        bar += 1
        tb += BAR
    i0, i1 = int((D["SUM"] - 0.5) * SR), int(D["SUM"] * SR)
    beat_bus[i0:i1] *= np.linspace(1, 0.2, i1 - i0)

    def whoosh(d=0.7, up=True):
        t = t_arr(d)
        n = rng.uniform(-1, 1, len(t))
        env = np.sin(np.pi * np.clip(t / d, 0, 1)) ** 2
        lo, hi = bp(n, 400, 1800), bp(n, 1800, 8000)
        mix = np.clip(t / d, 0, 1) if up else 1 - np.clip(t / d, 0, 1)
        rustle = (1 + 0.6 * np.sin(2 * np.pi * 23 * t)) * hp(n, 3000) * 0.35
        return (lo * (1 - mix) + hi * mix + rustle) * env

    def bell(f, d=1.6):
        t = t_arr(d)
        s = np.zeros(len(t))
        for ratio, amp, dec in ((1, 1, 2.2), (2.0, 0.5, 3.5), (2.76, 0.35, 5), (5.4, 0.18, 9), (8.9, 0.08, 14)):
            s += amp * np.sin(2 * np.pi * f * ratio * t) * np.exp(-t * dec)
        return s * np.minimum(1, t / 0.002) / 1.6

    def thud():
        t = t_arr(0.5)
        f = 40 + 60 * np.exp(-t * 15)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 6) + \
            0.2 * lp(rng.uniform(-1, 1, len(t)), 500) * np.exp(-t * 12)

    def tick():
        t = t_arr(0.12)
        return np.sin(2 * np.pi * 2093 * t) * np.exp(-t * 45) + 0.4 * np.sin(2 * np.pi * 3136 * t) * np.exp(-t * 60)

    for e in D["events"]:
        ty, t0 = e["type"], e["t"]
        if ty == "whoosh":
            add(sfx, whoosh(0.8), t0 - 0.2, 0.55)
        elif ty == "level":
            add(sfx, whoosh(0.55), t0 - 0.12, 0.45)
        elif ty == "signal":
            add(sfx, bell(note(84), 1.8), t0, 0.55)
            add(sfx, bell(note(91), 1.8), t0 + 0.09, 0.4)
        elif ty == "fill":
            add(sfx, bell(note(88), 1.8), t0, 0.6)
            add(sfx, bell(note(95), 1.4), t0 + 0.07, 0.25)
        elif ty == "stop":
            add(sfx, thud(), t0, 0.7)
            add(sfx, whoosh(0.6, up=False), t0 - 0.3, 0.4)
        elif ty == "exit":
            for k, n in enumerate((84, 88, 91, 96)):
                add(sfx, bell(note(n), 2.0), t0 + 0.09 * k, 0.4)
            add(sfx, whoosh(0.9), t0 - 0.1, 0.25)
        elif ty == "tick":
            add(sfx, tick(), t0, 0.5)
            add(sfx, bell(note(91), 0.6), t0, 0.15)

    env = lp(np.abs(sfx), 8) * 3
    duck = 1 - np.clip(env, 0, 0.45)
    mixL = L + 0.75 * beat_bus * duck + 1.6 * sfx
    mixR = R + 0.75 * beat_bus * duck + 1.6 * sfx
    fade = np.ones(N)
    fi, fo = int(0.4 * SR), int(2.0 * SR)
    fade[:fi] = np.linspace(0, 1, fi)
    fade[-fo:] = np.linspace(1, 0, fo)
    st = np.tanh(np.stack([mixL * fade, mixR * fade], 1) * 1.1)
    st = st / np.max(np.abs(st)) * 0.89
    wavfile.write(str(out_wav), SR, (st * 32767).astype(np.int16))


# =============================
# RENDER / SEND
# =============================

def render(scene, out_mp4):
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="los_") as tmpdir:
        work = Path(tmpdir)
        silent = work / "silent.mp4"
        ff = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                               "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                               "-pix_fmt", "yuv420p", str(silent)], stdin=subprocess.PIPE)
        try:
            for i in range(int(DUR * FPS)):
                ff.stdin.write(scene.frame(i / FPS).tobytes())
        finally:
            ff.stdin.close()
        if ff.wait() != 0:
            raise RuntimeError("ffmpeg failed on frames")
        wav = work / "audio.wav"
        make_audio({"DUR": DUR, "SUM": T_RES, "events": scene.events()}, wav)
        tmp = out_mp4.with_name(out_mp4.stem + ".tmp.mp4")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(silent), "-i", str(wav), "-map", "0:v", "-map", "1:a",
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
                        str(tmp)], check=True)
        os.replace(tmp, out_mp4)


def send_telegram(video, caption, chat_id, token):
    """sendVideo through the Telegram Bot API. Token and chat come from the environment or --chat."""
    url = f"https://api.telegram.org/bot{token}/sendVideo"
    for attempt in range(3):
        try:
            with open(video, "rb") as f:
                r = requests.post(url, data={"chat_id": chat_id, "caption": caption[:1024], "supports_streaming": "true",
                                             "width": W, "height": H, "duration": int(DUR)},
                                  files={"video": (Path(video).name, f, "video/mp4")}, timeout=180)
            res = r.json()
            if res.get("ok"):
                return True
            print(f"[TELEGRAM] {res.get('description')}")
            retry = (res.get("parameters") or {}).get("retry_after")
            if not retry:
                return False
            time.sleep(retry + 1)
        except Exception as e:
            print(f"[TELEGRAM] {type(e).__name__}")       # never print the URL: it holds the token
            time.sleep(3 * (attempt + 1))
    return False


# =============================
# MAIN
# =============================

def main():
    ap = argparse.ArgumentParser(description='"LONG or SHORT?" quiz video of one closed trade')
    ap.add_argument("trades", help="CSV / JSON / JSONL of closed trades")
    ap.add_argument("--config", help="texts (JSON), see examples/config_example.json")
    ap.add_argument("--out", help="output .mp4 (default long_or_short_<SYMBOL>.mp4); the caption goes next to it")
    ap.add_argument("--symbol", help="only this symbol, e.g. ZETAUSDT")
    ap.add_argument("--since-hours", type=float, help="only trades closed in the last N hours")
    ap.add_argument("--min-roi", type=float, default=0.0, help="only trades with ROI on margin above this, %%")
    ap.add_argument("--allow-loss", action="store_true", help="also losing trades (with --symbol: show a loss)")
    ap.add_argument("--list", action="store_true", help="print the candidates, render nothing")
    ap.add_argument("--sent-file", help="JSON list of trades that already got a video; they are skipped")
    ap.add_argument("--send", action="store_true",
                    help="send to Telegram (needs TELEGRAM_BOT_TOKEN, and TELEGRAM_CHAT_ID or --chat)")
    ap.add_argument("--chat", help="Telegram chat id or @channel (default: $TELEGRAM_CHAT_ID)")
    ap.add_argument("--no-credit", action="store_true", help='remove the small "made with" line')
    args = ap.parse_args()

    cfg = dict(DEFAULT_CONFIG)
    if args.config:
        cfg.update(json.loads(Path(args.config).read_text(encoding="utf-8")))
    since = int((time.time() - args.since_hours * 3600) * 1000) if args.since_hours else None
    sent = load_sent(args.sent_file) if args.sent_file else set()
    cands = candidates(load_trades(args.trades), args.min_roi, sent, args.symbol, since,
                       wins_only=not args.allow_loss)
    if not cands:
        print("[LOS] No trade to show (check --symbol / --since-hours / --min-roi / --sent-file)")
        return 0
    print(f"[LOS] {len(cands)} candidate(s): " +
          ", ".join(f"{t['symbol']} {t['side']} {t['roi']:+.2f}%" for t in cands[:10]))
    if args.list:
        return 0

    token = chat = None
    if args.send:
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat = (args.chat or os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
        if not token or not chat:
            raise SystemExit("--send needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID (or --chat) in the environment")
    check_tools()

    session = requests.Session()
    for tr in cands:                     # the best one; the next if its candles cannot be loaded
        try:
            scene = Scene(tr, build_candles(session, tr), cfg, credit=not args.no_credit)
        except Exception as e:
            print(f"[LOS WARNING] {tr['symbol']}: {e} - skipped")
            continue
        out = Path(args.out or f"long_or_short_{tr['symbol']}.mp4")
        t0 = time.time()
        render(scene, out)
        text = scene.caption()
        out.with_suffix(".txt").write_text(text, encoding="utf-8")
        print(f"[LOS] {out} ({out.stat().st_size / 1e6:.1f} MB) {tr['symbol']} {scene.side} {scene.res:+.2f}% "
              f"in {(time.time() - t0) / 60:.1f} min")
        if args.send:
            if not send_telegram(out, text, chat, token):
                print("[LOS] Telegram send failed")
                return 1
            print("[LOS] sent to Telegram")
        if args.sent_file:
            save_sent(args.sent_file, load_sent(args.sent_file) | {trade_key(tr)})
        return 0
    print("[LOS] no candidate could be rendered")
    return 1


if __name__ == "__main__":
    sys.exit(main())
