"""Free dashboard on GitHub Pages: writes docs/data.json and pushes it to the repo
(GitHub Actions' own token) every DASHBOARD_EVERY_MIN minutes and at the end of the day.
Page: https://<username>.github.io/<repo>/dashboard.html . Off unless ENABLE_DASHBOARD=true.
In a PUBLIC repo anyone with the link can read it."""
import json
import logging
import os
import subprocess
import time

import config as C
import perf

log = logging.getLogger(__name__)
PATH = os.path.join("docs", "data.json")


def build(bot, now):
    sl_hits, pnl = bot.tracker.today_stats()
    paper = None
    if bot.paper.enabled:
        d = bot.paper.data
        today = now.date().isoformat()
        closed = [r for r in d["closed"] if r["closed"].startswith(today)]
        paper = {"capital": d["capital"], "today_net": round(sum(r["net"] for r in closed)),
                 "open": len(d["open"]), "closed_today": len(closed)}
    return {
        "updated": now.strftime("%d %b %Y %H:%M IST"),
        "active": bot.active, "paused": bot.is_paused(),
        "market": {"label": bot.market.label, "text": bot.market.text()},
        "risk": {"alerts": bot.n_alerts, "max_alerts": C.MAX_ALERTS_PER_DAY,
                 "sl_hits": sl_hits, "max_sl": C.MAX_SL_HITS_PER_DAY, "pnl_est": round(pnl),
                 "open_risk": round(sum(abs(p["entry"] - p["sl"]) * (p.get("units") or 0)
                                        for p in bot.tracker.pos.values())),
                 "capital": C.CAPITAL},
        "signals": bot.cands[-60:],
        "positions": [{k: p.get(k) for k in ("id", "symbol", "label", "entry", "sl", "target",
                                              "units", "sector", "score", "opened")}
                      for p in bot.tracker.pos.values()],
        "skipped": bot.skipped[-40:],
        "performance": perf.summary(bot.tracker.log, 90),
        "paper": paper,
    }


def _git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, timeout=60)


class Publisher:
    def __init__(self):
        self.last = 0.0

    def maybe(self, bot, now, force=False):
        if not C.ENABLE_DASHBOARD:
            return
        if not force and time.time() - self.last < C.DASHBOARD_EVERY_MIN * 60:
            return
        self.last = time.time()
        try:
            os.makedirs("docs", exist_ok=True)
            with open(PATH, "w") as f:
                json.dump(build(bot, now), f, default=str)
            if not os.getenv("GITHUB_ACTIONS"):
                return  # local run: file only
            _git("config", "user.name", "github-actions[bot]")
            _git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
            _git("add", PATH)
            if _git("diff", "--cached", "--quiet").returncode == 0:
                return
            _git("commit", "-m", "dashboard update [skip ci]")
            r = _git("pull", "--rebase", "-X", "theirs")
            r = _git("push")
            if r.returncode:
                log.warning("Dashboard push failed: %s", r.stderr[-300:])
        except Exception as e:
            log.warning("Dashboard: %s", e)
