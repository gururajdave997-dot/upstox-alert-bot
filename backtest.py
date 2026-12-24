"""Win ratio ("time machine", Indian market version).
When a setup fires, replay the SAME rule on the stock's / index's own history and count how
often the trade was WON: target hit, or closed in profit at the time exit / 15:15 square-off.
A loss is a stop-loss hit or a close in loss. Shown on every alert; setups whose past win
ratio is below MIN_WIN_RATE are blocked.

Honest limits: past odds are not a promise; with 6-30 past signals the number is rough.
Intraday replays skip the live NIFTY filters (trend / relative strength), and option buys
built on live OI data cannot be replayed at all (shown as n/a)."""
import logging

import pandas as pd

import config as C
import strategy as ST

log = logging.getLogger(__name__)
_cache = {}


def _fp(df):
    """Cache key for a candle frame (id() can be reused once a frame is freed)."""
    return (len(df), str(df.index[0]), str(df.index[-1]), float(df["close"].iloc[-1])) \
        if df is not None and len(df) else None


def _result(w, l, t):
    """w = wins, l = losses, t = how many of them hit the target (rest closed on time)."""
    n = w + l
    return {"wins": w, "losses": l, "targets": t, "n": n,
            "rate": round(w / n * 100) if n else None}


def _score(res, d, entry, exit_px):
    """(won, hit target) for one replayed trade."""
    if res:
        return res > 0, res > 0
    return (exit_px - entry) * d > 0, False


def _walk(df, i, d, sl, tgt, max_bars, stop_time=None):
    """From bar i+1 onward: +1 target first, -1 stop first, 0 time exit. Same bar = stop
    (conservative). Returns (outcome, index where it ended, exit price)."""
    end = min(len(df), i + 1 + max_bars)
    last = float(df["close"].iloc[i])
    for j in range(i + 1, end):
        b = df.iloc[j]
        if stop_time and (b.name.date() != df.index[i].date() or b.name.time() >= stop_time):
            return 0, j, float(b["open"]) if b.name.date() == df.index[i].date() else last
        if (b["low"] - sl if d > 0 else sl - b["high"]) <= 0:
            return -1, j, sl
        if (b["high"] - tgt if d > 0 else tgt - b["low"]) >= 0:
            return 1, j, tgt
        last = float(b["close"])
    return 0, end, last


def swing(df, setup, d, nifty=None):
    """Replay a stock swing setup on ~1 year of daily candles (today's bar excluded)."""
    k = ("S", _fp(df), setup, d)
    if k in _cache:
        return _cache[k]
    w = l = o = 0
    i = 60
    while i < len(df) - 1:
        sub = df.iloc[:i + 1]
        nsub = nifty.loc[:sub.index[-1]] if nifty is not None and len(nifty) else None
        reg = ST.daily_regime(nsub) if nsub is not None else 0
        try:
            sig = ST.swing_signal(sub, "bt", "bt", reg, nsub)
        except Exception:
            sig = None
        if sig and sig["setup"] == setup and sig["direction"] == d:
            res, j, px = _walk(df, i, d, sig["sl"], sig["target"], C.SWING_MAX_DAYS)
            won, hit = _score(res, d, sig["entry"], px)
            w, l, o = w + won, l + (not won), o + hit
            i = j  # one trade at a time
        i += 1
    _cache[k] = _result(w, l, o)
    return _cache[k]


def index_swing(df, setup, d):
    """Replay the index daily setup used for positional option buys (spot SL / target)."""
    k = ("I", _fp(df), setup, d)
    if k in _cache:
        return _cache[k]
    w = l = o = 0
    i = 60
    while i < len(df) - 1:
        try:
            sig = ST.index_swing_signal(df.iloc[:i + 1], "bt", "bt")
        except Exception:
            sig = None
        if sig and sig["setup"] == setup and sig["direction"] == d:
            sl = sig["spot_sl"]
            tgt = sig["spot"] + d * C.OPT_SWING_RR * sig["spot_risk"]
            res, j, px = _walk(df, i, d, sl, tgt, C.OPT_SWING_MAX_DAYS)
            won, hit = _score(res, d, sig["spot"], px)
            w, l, o = w + won, l + (not won), o + hit
            i = j
        i += 1
    _cache[k] = _result(w, l, o)
    return _cache[k]


def intraday(hist, setup, d):
    """Replay a 5-min intraday setup on past sessions (~WIN_INTRADAY_DAYS)."""
    if hist is None or len(hist) < 100:
        return _result(0, 0, 0)
    k = ("D", _fp(hist), setup, d)
    if k in _cache:
        return _cache[k]
    sq = pd.Timestamp(C.SQUARE_OFF_TIME).time()
    vavg = hist["volume"].rolling(20).mean().shift(1)
    need = min(C.VOLUME_MULTIPLIER, C.PULLBACK_VOL_MULT)
    cand = (hist["volume"] >= need * vavg).to_numpy()
    w = l = o = 0
    per_day = {}
    i = 150
    while i < len(hist) - 1:
        day = hist.index[i].date()
        if not cand[i] or per_day.get(day, 0) >= C.INTRA_MAX_PER_STOCK:
            i += 1
            continue
        try:
            sig = ST.intraday_signal(hist.iloc[i - 150:i + 1], "bt", "bt", 0, None)
        except Exception:
            sig = None
        if sig and sig["setup"] == setup and sig["direction"] == d:
            per_day[day] = per_day.get(day, 0) + 1
            res, j, px = _walk(hist, i, d, sig["sl"], sig["target"], 200, stop_time=sq)
            won, hit = _score(res, d, sig["entry"], px)
            w, l, o = w + won, l + (not won), o + hit
            i = j
        i += 1
    _cache[k] = _result(w, l, o)
    return _cache[k]


def text(r):
    """One line for the Telegram alert."""
    if not r:
        return "Win ratio: n/a (live OI setup, cannot be replayed)"
    if not r["n"]:
        return "Win ratio: no past trades of this setup"
    few = " ⚠️ few samples" if r["n"] < C.MIN_WIN_SAMPLES else ""
    return (f"Win ratio: <b>{r['rate']}%</b> ({r['wins']} won / {r['losses']} lost of "
            f"{r['n']} past trades; {r['targets']} hit target){few}")


def blocks(r):
    """Reason to skip the alert, or None."""
    if not r or C.MIN_WIN_RATE <= 0:
        return None
    if r["n"] < C.MIN_WIN_SAMPLES:
        return "too few past trades" if C.WIN_FILTER_FEW_SAMPLES == "SKIP" else None
    if r["rate"] < C.MIN_WIN_RATE:
        return f"win ratio {r['rate']}% < {C.MIN_WIN_RATE:g}%"
    return None


def clear():
    _cache.clear()
