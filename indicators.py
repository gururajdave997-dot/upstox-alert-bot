import numpy as np
import pandas as pd


def ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def rsi(s, n=14):
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    out = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    out[(dn == 0) & (up > 0)] = 100.0
    return out.fillna(50.0)


def atr(df, n=14):
    pc = df["close"].shift()
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()],
                   axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def vwap(df):
    tp = (df["high"] + df["low"] + df["close"]) / 3
    day = np.asarray(df.index.date)
    pv = (tp * df["volume"]).groupby(day).cumsum()
    v = df["volume"].groupby(day).cumsum()
    return pv / v.replace(0, np.nan)


def adx(df, n=14):
    """Trend strength (0-100). Above ~20 = trending, below = choppy."""
    up, dn = df["high"].diff(), -df["low"].diff()
    pdm = up.where((up > dn) & (up > 0), 0.0)
    mdm = dn.where((dn > up) & (dn > 0), 0.0)
    a = atr(df, n).replace(0, np.nan)
    pdi = 100 * pdm.ewm(alpha=1 / n, adjust=False).mean() / a
    mdi = 100 * mdm.ewm(alpha=1 / n, adjust=False).mean() / a
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False).mean().fillna(0)


def day_change_pct(df):
    """Today's % change vs the previous session's last close (intraday candles)."""
    if df is None or len(df) < 2:
        return 0.0
    dates = df.index.date
    today = dates[-1]
    prev = df[dates < today]
    if prev.empty:
        return 0.0
    return (float(df["close"].iloc[-1]) / float(prev["close"].iloc[-1]) - 1) * 100


def resample(df, minutes):
    return df.resample(f"{minutes}min", label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last",
         "volume": "sum"}).dropna(subset=["close"])


def supertrend(df, n=10, mult=3.0):
    """Supertrend direction series: +1 up, -1 down."""
    a = atr(df, n).to_numpy()
    hl2 = ((df["high"] + df["low"]) / 2).to_numpy()
    bu, bl = hl2 + mult * a, hl2 - mult * a
    c = df["close"].to_numpy()
    fu, fl = bu.copy(), bl.copy()
    d = np.ones(len(df))
    for i in range(1, len(df)):
        fu[i] = bu[i] if bu[i] < fu[i - 1] or c[i - 1] > fu[i - 1] else fu[i - 1]
        fl[i] = bl[i] if bl[i] > fl[i - 1] or c[i - 1] < fl[i - 1] else fl[i - 1]
        if d[i - 1] < 0 and c[i] > fu[i]:
            d[i] = 1
        elif d[i - 1] > 0 and c[i] < fl[i]:
            d[i] = -1
        else:
            d[i] = d[i - 1]
    return pd.Series(d, index=df.index)


def prev_day(df):
    """(high, low) of the previous session in intraday candles, or (None, None)."""
    dates = df.index.date
    prev = df[dates < dates[-1]]
    if prev.empty:
        return None, None
    p = prev[prev.index.date == prev.index.date[-1]]
    return float(p["high"].max()), float(p["low"].min())
