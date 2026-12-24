"""Tracks alerted trades and sends exit alerts: SL, breakeven, target, trailing SL,
opposite signal, spot breach (spreads), and intraday square-off. Saved to JSON."""
import datetime as dt
import html
import json
import logging
import os

import config as C

log = logging.getLogger(__name__)


class Tracker:
    def __init__(self, path):
        self.path = path
        self.pos, self.next_id, self.log = {}, 1, []
        try:
            with open(path) as f:
                d = json.load(f)
            self.pos, self.next_id = d.get("pos", {}), d.get("next_id", 1)
            self.log = d.get("log", [])
        except FileNotFoundError:
            pass
        except Exception as e:
            log.warning("Could not load positions: %s", e)

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(self.path, "w") as f:
                cutoff = (dt.date.today() - dt.timedelta(days=400)).isoformat()
                self.log = [r for r in self.log if r["day"] >= cutoff][-3000:]
                json.dump({"pos": self.pos, "next_id": self.next_id, "log": self.log}, f)
        except Exception as e:
            log.warning("Could not save positions: %s", e)

    def drop_stale_intraday(self, today):
        stale = [k for k, p in self.pos.items() if p["intraday"] and p["opened"][:10] != str(today)]
        for k in stale:
            del self.pos[k]
        if stale:
            self._save()

    @staticmethod
    def _label(p):
        return f"#{p['id']} {html.escape(p['symbol'])} {p['label']}"

    def open(self, sig, now):
        """Returns (position_id or None, messages). None id + no msgs = duplicate, skip alert."""
        msgs = []
        has_watch = sig.get("watch_key") or sig.get("legs")
        for pid, p in list(self.pos.items()):
            if p["symbol"] == sig["symbol"] and p["kind"] == sig["kind"]:
                if sig["direction"] and p["direction"] == -sig["direction"]:
                    msgs.append(f"🔄 <b>EXIT {self._label(p)}</b> – opposite signal appeared.")
                    del self.pos[pid]
                elif p["direction"] == sig["direction"]:
                    return None, ["DUP"]
        if not has_watch:
            self._save()
            return None, msgs
        pid = str(self.next_id)
        self.next_id += 1
        label = sig.get("strategy") or (
            f"{sig['pick']['strike']} {sig['pick']['opt']} BUY" if sig.get("pick")
            else f"{sig['kind']} {sig['side']}")
        self.pos[pid] = {
            "id": pid, "kind": sig["kind"], "symbol": sig["symbol"], "label": label,
            "direction": sig["direction"], "fav": sig["fav"], "mode": sig["mode"],
            "watch_key": sig.get("watch_key"),
            "legs": [{"act": l["act"], "key": l["key"]} for l in sig.get("legs", [])],
            "entry": sig["entry"], "sl": sig["sl"], "sl0": sig["sl"], "target": sig["target"],
            "best": sig["entry"], "be": False, "tgt": False, "trail_alert": sig["sl"],
            "intraday": sig["intraday"], "guard": sig.get("guard"), "opened": now.isoformat(),
            "units": sig.get("units", 0), "sector": sig.get("sector"),
            "setup": sig.get("setup", ""), "score": sig.get("score"), "regime": sig.get("regime")}
        self._save()
        return pid, msgs

    def keys_needed(self):
        ks = set()
        for p in self.pos.values():
            if p["watch_key"]:
                ks.add(p["watch_key"])
            ks.update(l["key"] for l in p["legs"])
            if p.get("guard"):
                ks.add(p["guard"]["key"])
        return ks

    def _value(self, p, px):
        if p["mode"] == "price":
            return px.get(p["watch_key"])
        try:
            return sum(px[l["key"]] * (1 if l["act"] == "SELL" else -1) for l in p["legs"])
        except KeyError:
            return None

    def _pnl(self, p, v):
        if p["mode"] == "spread":
            return f"{p['entry'] - v:+.2f} pts"
        return f"{(v - p['entry']) * p['fav'] / p['entry'] * 100:+.2f}%"

    def _record(self, p, v, outcome):
        """Remember closed alert trades (for the daily risk limits)."""
        units = p.get("units") or 0
        pnl = ((p["entry"] - v) if p["mode"] == "spread" else (v - p["entry"]) * p["fav"]) * units
        risk = abs(p["entry"] - p["sl0"]) * units
        self.log.append({"day": dt.date.today().isoformat(), "kind": p["kind"],
                         "intraday": p["intraday"], "outcome": outcome, "pnl": round(pnl, 2),
                         "setup": p.get("setup", ""), "score": p.get("score"),
                         "regime": p.get("regime"), "hour": p["opened"][11:13],
                         "r": round(pnl / risk, 2) if risk else 0})

    def win_ratio(self, days=30, kind=None, setup=None):
        """Live win ratio of the bot's own closed alert trades (P&L > 0 = win)."""
        cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
        rows = [r for r in self.log if r["day"] >= cutoff and r["outcome"] != "OPEN"
                and (kind is None or r["kind"] == kind)
                and (setup is None or r.get("setup") == setup)]
        won = sum(r["pnl"] > 0 or (r["pnl"] == 0 and r["outcome"] == "TARGET") for r in rows)
        return won, len(rows)

    def today_stats(self, intraday_only=True):
        """(stop-loss hits, estimated Rs P&L) of today's closed alert trades."""
        today = dt.date.today().isoformat()
        rows = [r for r in self.log if r["day"] == today and (r["intraday"] or not intraday_only)]
        return sum(r["outcome"] == "SL" for r in rows), sum(r["pnl"] for r in rows)

    def check(self, px):
        msgs = []
        for pid, p in list(self.pos.items()):
            v = self._value(p, px)
            if v is None:
                continue
            v = round(v, 2)
            f, lab = p["fav"], self._label(p)
            if not p["intraday"]:
                age = (dt.date.today() - dt.date.fromisoformat(p["opened"][:10])).days
                limit = C.OPT_SWING_MAX_DAYS if p["kind"] == "OPT_SWING" else C.SWING_MAX_DAYS
                if age >= limit:
                    msgs.append(f"⌛ <b>EXIT {lab}</b> – no result in {limit} days "
                                f"@ {v} ({self._pnl(p, v)}). Free the capital.")
                    self._record(p, v, "TIME")
                    del self.pos[pid]
                    continue
            g = p.get("guard")
            if g and px.get(g["key"]) is not None:
                s = px[g["key"]]
                if (g.get("upper") and s >= g["upper"]) or (g.get("lower") and s <= g["lower"]):
                    msgs.append(f"🛑 <b>EXIT {lab}</b> – spot {s} breached short strike. "
                                f"Spread {v} ({self._pnl(p, v)})")
                    self._record(p, v, "SL")
                    del self.pos[pid]
                    continue
            if (v - p["sl"]) * f <= 0:
                why = "trailing SL hit" if (p["sl"] - p["sl0"]) * f > 0 else "stop-loss hit"
                msgs.append(f"🛑 <b>EXIT {lab}</b> – {why} @ {v} ({self._pnl(p, v)})")
                self._record(p, v, "SL" if why == "stop-loss hit" else "TRAIL")
                del self.pos[pid]
                continue
            if p["mode"] == "spread":
                if (v - p["target"]) * f >= 0:
                    msgs.append(f"🎯 <b>BOOK PROFIT {lab}</b> – {C.SELL_TARGET_PCT:.0f}% of credit "
                                f"captured. Spread {v} ({self._pnl(p, v)})")
                    self._record(p, v, "TARGET")
                    del self.pos[pid]
                continue
            risk = abs(p["entry"] - p["sl0"]) or 1e-9
            if not C.TRAILING_SL:  # fixed exits: full exit at target, SL never moves
                if (v - p["target"]) * f >= 0:
                    msgs.append(f"🎯 <b>TARGET HIT – EXIT {lab}</b> @ {v} ({self._pnl(p, v)}). "
                                f"Book full profit.")
                    self._record(p, v, "TARGET")
                    del self.pos[pid]
                continue
            if (v - p["best"]) * f > 0:
                p["best"] = v
            if not p["be"] and (v - p["entry"]) * f >= risk:
                p["be"] = True
                if (p["entry"] - p["sl"]) * f > 0:
                    p["sl"] = p["entry"]
                    p["trail_alert"] = p["sl"]
                msgs.append(f"🔒 {lab}: +1R reached @ {v}. Move SL to cost {p['sl']}.")
            if not p["tgt"] and (v - p["target"]) * f >= 0:
                p["tgt"] = True
                msgs.append(f"🎯 <b>TARGET {lab}</b> @ {v} ({self._pnl(p, v)}). "
                            f"Book 50%, trail the rest.")
            if p["be"]:
                new_sl = round(p["best"] - f * C.TRAIL_R * risk, 2)
                if (new_sl - p["sl"]) * f > 0:
                    p["sl"] = new_sl
                    if abs(new_sl - p["trail_alert"]) >= 0.5 * risk:
                        p["trail_alert"] = new_sl
                        msgs.append(f"📐 {lab}: trailing SL → {new_sl} (LTP {v})")
        if msgs:
            self._save()
        return msgs

    def square_off(self, px=None):
        out = []
        for p in self.pos.values():
            if not p["intraday"]:
                continue
            v = self._value(p, px or {})
            if v is None:
                out.append(f"⏰ <b>SQUARE OFF {self._label(p)}</b> (intraday)")
                self._record(p, p["entry"], "OPEN")
            else:
                v = round(v, 2)
                out.append(f"⏰ <b>SQUARE OFF {self._label(p)}</b> @ {v} ({self._pnl(p, v)})")
                self._record(p, v, "SQUAREOFF")
        self.pos = {k: p for k, p in self.pos.items() if not p["intraday"]}
        self._save()
        return out

    def close(self, pid):
        p = self.pos.pop(pid, None)
        self._save()
        return f"✖️ Stopped tracking {self._label(p)}" if p else f"No open position #{pid}"

    def summary(self):
        if not self.pos:
            return "No tracked positions."
        return "<b>Tracked positions</b>\n" + "\n".join(
            f"{self._label(p)} | entry {p['entry']} SL {p['sl']} tgt {p['target']}"
            for p in self.pos.values())
