"""Market condition: BULLISH / BEARISH / SIDEWAYS / VOLATILE, from NIFTY's daily trend
(close vs 20 EMA / 50 DMA, ADX), NIFTY's intraday 5-min trend and India VIX.
Used to prefer the right strategies (score) and to cut size when volatile."""
import config as C
from indicators import adx, ema

TREND_LONG = {"BREAKOUT", "BREAKOUT55", "PULLBACK", "FLAG", "RECLAIM", "ACCUM", "ORB", "PDHL",
              "MOMENTUM", "CROSS"}
MEAN_REV = {"BOUNCE", "RECLAIM", "SWEEP", "PULLBACK"}


class Market:
    def __init__(self):
        self.daily = 0        # +1 / -1 / 0 daily trend
        self.daily_adx = None
        self.intra = 0        # NIFTY 5-min bias
        self.vix = None
        self.vix_prev = None
        self.nifty_chg = None
        self.label = "UNKNOWN"

    def update_daily(self, nifty, vix_daily=None):
        if nifty is not None and len(nifty) >= 60:
            c = nifty["close"]
            e20, s50 = ema(c, 20).iloc[-1], c.rolling(50).mean().iloc[-1]
            self.daily_adx = float(adx(nifty).iloc[-1])
            last = c.iloc[-1]
            self.daily = 1 if last > e20 > s50 else (-1 if last < e20 < s50 else 0)
        if vix_daily is not None and len(vix_daily):
            self.vix_prev = float(vix_daily["close"].iloc[-1])
        self._label()

    def update_intraday(self, bias, nifty_chg, vix):
        self.intra, self.nifty_chg = bias, nifty_chg
        if vix:
            self.vix = float(vix)
        self._label()

    def _label(self):
        vix = self.vix or self.vix_prev
        jump = (self.vix / self.vix_prev - 1) * 100 if self.vix and self.vix_prev else 0
        if (vix and vix >= C.VIX_HIGH) or jump >= C.VIX_JUMP_PCT or \
                (self.nifty_chg is not None and abs(self.nifty_chg) >= 1.5):
            self.label = "VOLATILE"
        elif self.daily_adx is not None and self.daily_adx < 18 and self.intra == 0:
            self.label = "SIDEWAYS"
        else:
            d = self.daily or self.intra
            if self.intra and self.daily and self.intra != self.daily:
                d = 0
            self.label = {1: "BULLISH", -1: "BEARISH"}.get(d, "SIDEWAYS")

    def direction(self):
        return {"BULLISH": 1, "BEARISH": -1}.get(self.label, 0)

    def alignment(self, sig):
        """Market-alignment points out of 15: preferred strategy for this condition = 15."""
        k, d, setup = sig["kind"], sig.get("direction", 0), sig.get("setup", "")
        lab = self.label
        if lab == "UNKNOWN":
            return 8
        if lab == "VOLATILE":
            return 4
        if k == "OPT_SELL":
            strat = sig.get("strategy", "")
            if lab == "SIDEWAYS":
                return 15 if "Condor" in strat else 8
            want = "Bull Put" if lab == "BULLISH" else "Bear Call"
            return 15 if want in strat else 3
        if lab == "SIDEWAYS":
            return 13 if setup in MEAN_REV else 5
        if d == self.direction():
            return 15 if (setup in TREND_LONG or k.startswith("OPT")) else 10
        return 0

    def size_mult(self):
        if self.label == "VOLATILE" and C.VOLATILE_MODE == "REDUCE":
            return C.VOLATILE_SIZE_MULT
        return 1.0

    def blocks(self):
        return self.label == "VOLATILE" and C.VOLATILE_MODE == "BLOCK"

    def text(self):
        icon = {"BULLISH": "🟢", "BEARISH": "🔴", "SIDEWAYS": "🟡", "VOLATILE": "🟠"}.get(self.label, "⚪")
        pref = {"BULLISH": "breakouts, pullbacks, call buying, bull put spreads",
                "BEARISH": "intraday shorts, put buying, bear call spreads",
                "SIDEWAYS": "mean reversion (bounce, reclaim, sweep), iron condors",
                "VOLATILE": f"smaller size ({C.VOLATILE_MODE.lower()})"}.get(self.label, "n/a")
        vix = self.vix or self.vix_prev
        parts = [f"NIFTY daily {'up' if self.daily > 0 else 'down' if self.daily < 0 else 'flat'}",
                 f"ADX {self.daily_adx:.0f}" if self.daily_adx is not None else "",
                 f"5-min {'up' if self.intra > 0 else 'down' if self.intra < 0 else 'flat'}",
                 f"today {self.nifty_chg:+.2f}%" if self.nifty_chg is not None else "",
                 f"VIX {vix:.1f}" if vix else ""]
        return (f"{icon} <b>Market: {self.label}</b>\n" + " · ".join(p for p in parts if p)
                + f"\nPreferred: {pref}")
