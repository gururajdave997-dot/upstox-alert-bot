"""Performance learning: stats from the bot's own closed alert trades (tracker log).
Strategy win rate, average win / loss, profit factor, max drawdown, by market condition,
by hour and by score band. Rupee figures use the alert quantity (before costs; paper
trading /pnl includes costs and slippage)."""
import datetime as dt


def _stats(rows):
    n = len(rows)
    if not n:
        return None
    wins = [r["pnl"] for r in rows if r["pnl"] > 0]
    losses = [r["pnl"] for r in rows if r["pnl"] <= 0]
    gross_w, gross_l = sum(wins), -sum(losses)
    eq = peak = dd = 0.0
    for r in rows:
        eq += r["pnl"]
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return {"n": n, "win": round(len(wins) / n * 100), "net": round(sum(r["pnl"] for r in rows)),
            "avg_w": round(gross_w / len(wins)) if wins else 0,
            "avg_l": round(-gross_l / len(losses)) if losses else 0,
            "pf": round(gross_w / gross_l, 2) if gross_l else None, "dd": round(dd),
            "avg_r": round(sum(r.get("r", 0) for r in rows) / n, 2)}


def _band(score):
    if score is None:
        return "no score"
    return "A+ (85+)" if score >= 85 else "A (75-84)" if score >= 75 else "<75"


def summary(log, days=90):
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    rows = [r for r in log if r["day"] >= cutoff and r["outcome"] != "OPEN"]
    out = {"days": days, "all": _stats(rows), "strategy": {}, "regime": {}, "hour": {}, "band": {}}
    for key, f in (("strategy", lambda r: f"{r['kind']} {r.get('setup', '')}".strip()),
                   ("regime", lambda r: r.get("regime") or "n/a"),
                   ("hour", lambda r: f"{r.get('hour', '??')}:00"),
                   ("band", lambda r: _band(r.get("score")))):
        groups = {}
        for r in rows:
            groups.setdefault(f(r), []).append(r)
        out[key] = {g: _stats(v) for g, v in sorted(groups.items())}
    return out


def _line(name, s):
    pf = f"PF {s['pf']}" if s["pf"] is not None else "PF ∞"
    return f"{name}: {s['n']} trades · win {s['win']}% · Rs {s['net']:,} · {pf}"


def text(log, days=90):
    s = summary(log, days)
    if not s["all"]:
        return f"No closed alert trades in the last {days} days yet."
    a = s["all"]
    lines = [f"📊 <b>Performance, last {days} days</b>",
             f"Trades {a['n']} · Win {a['win']}% · Net Rs {a['net']:,} · Avg R {a['avg_r']}",
             f"Avg win Rs {a['avg_w']:,} · Avg loss Rs {a['avg_l']:,} · Profit factor "
             f"{a['pf'] if a['pf'] is not None else '∞'} · Max drawdown Rs {a['dd']:,}",
             "", "<b>By strategy</b>"]
    lines += [_line(k, v) for k, v in sorted(s["strategy"].items(), key=lambda x: -x[1]["n"])][:10]
    lines += ["", "<b>By market condition</b>"] + [_line(k, v) for k, v in s["regime"].items()]
    lines += ["", "<b>By score</b>"] + [_line(k, v) for k, v in s["band"].items()]
    hours = sorted(((k, v) for k, v in s["hour"].items() if v["n"] >= 3),
                   key=lambda x: -(x[1]["net"]))
    if hours:
        lines += ["", "<b>Best hours</b>"] + [_line(k, v) for k, v in hours[:3]]
    lines.append("\n<i>Before costs. Paper trading /pnl includes costs and slippage.</i>")
    return "\n".join(lines)
