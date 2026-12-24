"""Risk limits checked before every new alert. Returns a reason to block, or None.
- Reward:risk: swing stocks >= MIN_RR_SWING (1:2), others >= MIN_RR (1:1.5).
- Intraday-type alerts (INTRADAY, OPT_BUY, OPT_SELL) stop for the day after
  MAX_ALERTS_PER_DAY alerts, MAX_SL_HITS_PER_DAY stop-outs or a DAILY_LOSS_LIMIT_PCT loss.
- Open risk: all tracked trades together <= MAX_OPEN_RISK_PCT of capital; one sector
  (correlated trades) <= MAX_SECTOR_RISK_PCT and at most MAX_PER_SECTOR trades."""
import config as C

INTRADAY_KINDS = ("INTRADAY", "OPT_BUY", "OPT_SELL")


def rr(sig):
    risk = abs(sig["entry"] - sig["sl"])
    return abs(sig["target"] - sig["entry"]) / risk if risk else 0


def pos_risk(p):
    return abs(p["entry"] - p["sl"]) * (p.get("units") or 0)


def check(sig, alerts_today, sl_hits, day_pnl, open_pos=(), new_risk=0, sector=None):
    k = sig["kind"]
    need = C.MIN_RR_SWING if k == "SWING" else C.MIN_RR
    if k in ("INTRADAY", "SWING", "OPT_BUY", "OPT_SWING") and rr(sig) < need - 0.05:
        return f"reward:risk 1:{rr(sig):.1f} below 1:{need:g}"
    if k in INTRADAY_KINDS:
        if alerts_today >= C.MAX_ALERTS_PER_DAY:
            return f"{C.MAX_ALERTS_PER_DAY} intraday alerts already today"
        if sl_hits >= C.MAX_SL_HITS_PER_DAY:
            return f"{sl_hits} stop-losses hit today – done for the day"
        if day_pnl <= -C.CAPITAL * C.DAILY_LOSS_LIMIT_PCT / 100:
            return f"daily loss limit hit (Rs {day_pnl:,.0f})"
    total = sum(pos_risk(p) for p in open_pos) + new_risk
    if total > C.CAPITAL * C.MAX_OPEN_RISK_PCT / 100:
        return f"open risk would be Rs {total:,.0f} (> {C.MAX_OPEN_RISK_PCT:g}% of capital)"
    if sector:
        same = [p for p in open_pos if p.get("sector") == sector]
        if len(same) >= C.MAX_PER_SECTOR:
            return f"{len(same)} trades already open in {sector}"
        srisk = sum(pos_risk(p) for p in same) + new_risk
        if srisk > C.CAPITAL * C.MAX_SECTOR_RISK_PCT / 100:
            return f"{sector} risk would be Rs {srisk:,.0f} (> {C.MAX_SECTOR_RISK_PCT:g}%)"
    return None
