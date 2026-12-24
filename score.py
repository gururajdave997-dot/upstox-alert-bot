"""Signal score 0-100 (rule-based quality, not a probability of winning).
Trend 20 · Volume 15 · Momentum 15 · Market 15 · Support/Resistance 15 · Risk:Reward 10 ·
History 10.  85+ A+ priority · 75-84 A · 65-74 watchlist · below 65 rejected."""
import config as C
from indicators import adx, ema, rsi


def _clip(x):
    return max(0.0, min(1.0, x))


def band(score):
    if score >= 85:
        return "A+"
    if score >= C.MIN_SCORE:
        return "A"
    if score >= C.WATCH_SCORE:
        return "WATCH"
    return "REJECT"


def _trend(df, d, daily):
    if df is None or len(df) < 30:
        return 10
    c = df["close"]
    a = float(adx(df).iloc[-1])
    pts = 10 * _clip((a - 10) / 25)
    if daily:
        e20, s50 = ema(c, 20).iloc[-1], c.rolling(50).mean().iloc[-1]
        aligned = [(c.iloc[-1] - e20) * d > 0, (e20 - s50) * d > 0]
    else:
        e9, e21 = ema(c, C.EMA_FAST).iloc[-1], ema(c, C.EMA_SLOW).iloc[-1]
        aligned = [(c.iloc[-1] - e21) * d > 0, (e9 - e21) * d > 0]
    return pts + 5 * sum(aligned)


def _momentum(df, d, setup):
    if df is None or len(df) < 20:
        return 8
    r = float(rsi(df["close"]).iloc[-1])
    if setup in ("BOUNCE", "SWEEP"):
        prev = float(rsi(df["close"]).iloc[-3])
        return 15 if (r - prev) * d > 5 else 9
    x = r if d > 0 else 100 - r
    if 55 <= x <= 68:
        return 15
    if 50 <= x < 55 or 68 < x <= 75:
        return 10
    return 4


def _room(sig, df, daily):
    """Support/resistance: free room from entry to the nearest level in the trade's way."""
    d, entry, tgt = sig["direction"], sig["entry"], sig["target"]
    if df is None or len(df) < 20 or sig["kind"].startswith("OPT"):
        return 8
    look = df.tail(250 if daily else 300)
    if d > 0:
        lv = look["high"][look["high"] > entry * 1.002]
        nearest = lv.min() if len(lv) else None
    else:
        lv = look["low"][look["low"] < entry * 0.998]
        nearest = lv.max() if len(lv) else None
    if nearest is None:
        return 15  # fresh high / low: nothing overhead
    need = abs(tgt - entry) or 1e-9
    return 15 * _clip(abs(nearest - entry) / need)


def compute(sig, df, market, wr, own=None):
    """Returns (score, parts dict). df = candles of the stock / index behind the signal."""
    k, d, setup = sig["kind"], sig["direction"], sig.get("setup", "")
    daily = k in ("SWING", "OPT_SWING")
    parts = {}
    parts["Trend"] = _trend(df, d or 1, daily) if d else 10
    if k in ("INTRADAY", "SWING"):
        vr = sig.get("vol_ratio") or 1
        parts["Vol"] = 15 * _clip((vr - 0.8) / 1.2)
    elif k == "OPT_BUY":
        parts["Vol"] = 13  # OI build-up confirmed the direction
    else:
        parts["Vol"] = 8
    parts["Mom"] = _momentum(df, d, setup) if d else 8
    parts["Mkt"] = market.alignment(sig) if market else 8
    if k == "OPT_BUY" and sig.get("spot") and sig.get("support"):
        wall = sig["resistance"] if d > 0 else sig["support"]
        parts["S/R"] = 15 * _clip(abs(wall - sig["spot"]) / (sig["spot"] * 0.006))
    else:
        parts["S/R"] = _room(sig, df, daily)
    risk = abs(sig["entry"] - sig["sl"]) or 1e-9
    rr = abs(sig["target"] - sig["entry"]) / risk
    parts["RR"] = 10 * _clip((rr - 1) / 1.5) if k != "OPT_SELL" else 6
    hist = None
    if wr and wr.get("n", 0) >= C.MIN_WIN_SAMPLES:  # too few past trades = neutral
        hist = wr["rate"]
    if own and own[1] >= 10:  # the bot's own results once there are enough
        own_rate = own[0] / own[1] * 100
        hist = own_rate if hist is None else (hist + own_rate) / 2
    parts["Hist"] = 5 if hist is None else 10 * _clip((hist - 30) / 40)
    parts = {p: round(v) for p, v in parts.items()}
    return min(100, sum(parts.values())), parts


def header(score, sig):
    b = band(score)
    side = "BUY" if sig.get("direction", 1) > 0 else "SELL"
    if sig["kind"] == "OPT_SELL":
        side = "SPREAD"
    label = {"A+": "🟢 A+ PRIORITY", "A": "🟢 A QUALITY", "WATCH": "🟡 WATCHLIST",
             "REJECT": "🔴 REJECTED"}[b]
    return f"<b>{label} {side}</b> · Score {score}/100"


def parts_text(parts):
    return " · ".join(f"{k} {v}" for k, v in parts.items())
