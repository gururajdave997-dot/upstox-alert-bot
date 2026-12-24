"""Position sizing for every alert: how many shares / lots fit your capital and max loss.
Alerts only - nothing is ordered. Settings: CAPITAL, RISK_PER_TRADE_PCT (or MAX_LOSS_PER_TRADE),
MAX_POSITION_PCT_SWING, MAX_POSITION_PCT_INTRADAY, MAX_OPTION_PREMIUM_PCT."""
import config as C


def max_loss():
    return C.MAX_LOSS_PER_TRADE or C.CAPITAL * C.RISK_PER_TRADE_PCT / 100


def _rs(x):
    return f"Rs {x:,.0f}"


def stock(entry, sl, intraday, mult=1.0):
    """Whole shares limited by max loss and by position value. Returns (qty, line).
    mult < 1 shrinks size (volatile market)."""
    risk = abs(entry - sl)
    if risk <= 0 or entry <= 0:
        return 0, ""
    cap_pct = C.MAX_POSITION_PCT_INTRADAY if intraday else C.MAX_POSITION_PCT_SWING
    by_loss = int(max_loss() * mult // risk)
    by_value = int(C.CAPITAL * cap_pct / 100 * mult // entry)
    qty = min(by_loss, by_value)
    if qty < 1:
        return 0, f"Qty: 0 – one share risks {_rs(risk)} > your max loss {_rs(max_loss() * mult)}"
    why = "max loss" if by_loss <= by_value else f"{cap_pct:g}% position cap"
    return qty, (f"Qty: <b>{qty}</b> (value {_rs(qty * entry)}, loss at SL {_rs(qty * risk)}, "
                 f"limited by {why})")


def option(premium, sl, lot_size, mult=1.0):
    """Whole lots of a bought option. Returns (lots, line)."""
    lot_size = int(lot_size or 1)
    risk = abs(premium - sl) * lot_size
    cost = premium * lot_size
    if risk <= 0 or cost <= 0:
        return 0, ""
    by_loss = int(max_loss() * mult // risk)
    by_value = int(C.CAPITAL * C.MAX_OPTION_PREMIUM_PCT / 100 * mult // cost)
    lots = min(by_loss, by_value)
    if lots < 1:
        return 0, (f"Lots: 0 – one lot ({lot_size}) risks {_rs(risk)} / costs {_rs(cost)}, "
                   f"above your limits. Skip or accept a bigger risk.")
    return lots, (f"Lots: <b>{lots}</b> × {lot_size} (premium {_rs(lots * cost)}, "
                  f"loss at SL {_rs(lots * risk)})")


def spread(max_loss_pts, lot_size, mult=1.0):
    lot_size = int(lot_size or 1)
    risk = max_loss_pts * lot_size
    if risk <= 0:
        return 0, ""
    lots = int(max_loss() * mult // risk)
    if lots < 1:
        return 0, f"Lots: 0 – max loss per lot {_rs(risk)} > your limit {_rs(max_loss() * mult)}"
    return lots, f"Lots: <b>{lots}</b> × {lot_size} (max loss {_rs(lots * risk)}, margin extra)"
