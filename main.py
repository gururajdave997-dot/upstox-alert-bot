"""Orchestrator: swing scan (pre-market + post-close), intraday 5m, options intraday buy,
options swing (positional), option sell setups, exit/trailing alerts, Telegram commands, paper trading.
Runs as a GitHub Actions job: exits at end of day, or after MAX_RUNTIME_MIN so the
workflow can start a fresh run (jobs are capped at 6 hours)."""
import datetime as dt
import html
import json
import logging
import os
import sys
import time

import pytz

import config as C
import auth
import backtest as BT
import control as CT
import dashboard
import notifier
import perf
import score as SC
import sectors
import risk as RK
import sizing as SZ
import strategy as ST
import strike_selector as S
from data_feed import TokenExpired, UpstoxClient
from indicators import day_change_pct
from live_feed import LiveFeed
from market import Market
from news import News
from positions import Tracker
from paper_trade import PaperBook

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("main")
IST = pytz.timezone("Asia/Kolkata")
T = dt.time.fromisoformat
PAPER_CHECK_SEC = 10  # how often paper trades are priced (keeps API calls low)


def between(now, a, b):
    return T(a) <= now.time() < T(b)


def arrow(d):
    return "🟢 BUY" if d > 0 else "🔴 SELL"


def fmt(sig, pid):
    s = html.escape(sig["symbol"])
    k = sig["kind"]
    track = f"\n<i>Tracking #{pid} · /close {pid} if not taken</i>" if pid else ""
    if k == "INTRADAY":
        return (f"{arrow(sig['direction'])} <b>INTRADAY {s}</b> · {sig['setup']}\n"
                f"Entry ~{sig['entry']} | SL {sig['sl']} | Target {sig['target']} (1:{C.INTRADAY_RR:g})\n"
                f"{html.escape(sig['why'])} · Vol {sig['vol_ratio']}x · VWAP ok\n"
                f"{sig['note']} · {sig['candle']} ({C.CANDLE_MINUTES}m){track}")
    if k == "SWING":
        if sig["setup"] == "BREAKOUT":
            what = (f"{C.SWING_LOOKBACK}-day {'breakout above' if sig['direction'] > 0 else 'breakdown below'}"
                    f" {sig['level']}")
        else:
            what = {"PULLBACK": f"pullback to 20 EMA ({sig['level']}) and reversal",
                    "FLAG": f"bull flag: >10% run, tight 5-day base, broke {sig['level']}",
                    "RECLAIM": f"reclaimed the 20-day average ({sig['level']})",
                    "BOUNCE": f"oversold bounce (RSI < 30) above {sig['level']}",
                    "BREAKOUT55": f"55-day breakout above {sig['level']}",
                    "ACCUM": f"volume accumulation, broke 5-day high {sig['level']}"
                    }.get(sig["setup"], sig["setup"])
        risk_atr = abs(sig["entry"] - sig["sl"]) / sig["atr"] if sig.get("atr") else 0
        opt = ""
        if sig.get("opt_alt"):
            p = sig["opt_alt"]
            opt = (f"\nF&O alt: <b>Buy {s} {p['strike']} {p['opt']}</b> ({p['expiry']}) ~{p['ltp']} · "
                   f"SL {p['sl']} | Tgt {p['target']} · {html.escape(p['why'])}")
        return (f"📅{arrow(sig['direction'])} <b>SWING {s}</b> · {sig['setup']}\n"
                f"Close {sig['entry']} – {what}\n"
                f"SL {sig['sl']} ({risk_atr:.1f}×ATR) | Target {sig['target']} (1:{C.SWING_RR:g})\n"
                f"Vol {sig['vol_ratio']}x · {sig['note']}{opt}{track}")
    if k == "OPT_SWING":
        p = sig["pick"]
        icon = "📈" if sig["direction"] > 0 else "📉"
        return (f"{icon}📅 <b>OPTION SWING {s} → BUY {p['strike']} {p['opt']}</b> ({sig['expiry']})\n"
                f"Premium ~{sig['entry']} | SL {sig['sl']} ({sig['risk_pct']}%) | "
                f"Target {sig['target']} (1:{C.OPT_SWING_RR:g})\n"
                f"Index {sig['setup'].lower()} on daily · spot {sig['spot']} · index stop {sig['spot_sl']}\n"
                f"{sig['note']} · {html.escape(p['why'])}\n"
                f"<i>Positional: hold up to {C.OPT_SWING_MAX_DAYS} days. Premium shown is the last "
                f"price – enter near it.</i>{track}")
    ctx = (f"Spot {sig['spot']} · PCR {sig['pcr']} · Support {sig['support']} / "
           f"Resistance {sig['resistance']} · ATM IV {sig['atm_iv']} · Exp {sig['expiry']}")
    if k == "OPT_BUY":
        p = sig["pick"]
        icon = "📈" if sig["direction"] > 0 else "📉"
        return (f"{icon} <b>{sig['bias']} {s} → BUY {p['strike']} {p['opt']}</b>\n"
                f"Premium ~{sig['entry']} | SL {sig['sl']} | Target {sig['target']}\n"
                f"{sig['plan']} · {sig['note']}\n"
                f"Best strike: {html.escape(p['why'])}\n"
                f"ΔOI CE {sig['ce_chg']:,} · PE {sig['pe_chg']:,}\n{ctx}{track}")
    if k == "OPT_SELL":
        legs = "\n".join(f"{'SELL' if l['act'] == 'SELL' else 'BUY '} {l['strike']} {l['opt']} @ {l['ltp']}"
                         + (f" (Δ {l['delta']})" if l["delta"] is not None else "")
                         for l in sig["legs"])
        return (f"🛡️ <b>{sig['strategy']} – {s}</b> ({sig['bias'].lower()})\n{legs}\n"
                f"Net credit {sig['entry']} pts · Max loss {sig['max_loss']} pts · "
                f"BE {', '.join(map(str, sig['breakevens']))}\n"
                f"Exit if spread ≥ {sig['sl']} · Book at ≤ {sig['target']}\n"
                f"{ctx}\n<i>Hedged; needs margin.</i>{track}")
    if k == "IV":
        return (f"⚡ <b>IV spike – {s}</b>: ATM IV {sig['prev_iv']} → {sig['atm_iv']}\n{ctx}")
    return str(sig)


class Bot:
    def __init__(self):
        CT.apply()  # settings changed from Telegram (/set) on earlier runs
        self.store = auth.TokenStore(os.path.join(C.STATE_DIR, "token.bin"), C.ACCESS_TOKEN)
        self.bot_user = notifier.bot_username()
        self.session_path = os.path.join(C.STATE_DIR, "session.json")
        self.started = time.time()
        self.resumed = False
        self.client = UpstoxClient(self.store.get())
        self.token_version = self.store.version
        self.token_bad = not self.store.get()
        self.tracker = Tracker(os.path.join(C.STATE_DIR, "positions.json"))
        self.paper = PaperBook(os.path.join(C.STATE_DIR, "paper_trades.json"),
                               T(C.SQUARE_OFF_TIME))
        self.last_paper = 0.0
        self.stocks = C.parse_watchlist(C.STOCK_WATCHLIST)
        self.indices = C.parse_watchlist(C.INDEX_WATCHLIST)
        self.swings = C.parse_watchlist(C.SWING_WATCHLIST)
        self.index_keys = {k for k, _ in self.indices}
        self.live = None
        self.active = False
        self.last_scan = 0.0
        self.last_opt_scan = 0.0
        self.tg_offset = None
        self.day = None
        self.idx_bias = {}   # index name -> +1/-1/0 from 5-min trend
        self.idx_df = {}     # index name -> latest 5-min candles
        self.idx_chg = {}    # index name -> today's % change
        self.swing_seen_path = os.path.join(C.STATE_DIR, "swing_seen.json")
        self.news = News() if C.ENABLE_NEWS else None
        self.n_alerts = 0     # intraday-type alerts sent today (risk limit)
        self.skipped = []     # today's setups blocked by risk / win ratio / news
        self.cands = []       # every setup evaluated today, with score and status
        self.market = Market()
        self.pub = dashboard.Publisher()

    def reset_day(self, d):
        self.day, self.sent, self.done = d, set(), set()
        self.opt = {"buy": {}, "sell": {}, "iv": {}}
        self.n_alerts, self.skipped, self.cands = 0, [], []
        BT.clear()
        if self.news:
            self.news.reset_day()
        self.tracker.drop_stale_intraday(d)
        try:  # carry today's alert memory over from the previous run (no duplicate alerts)
            with open(self.session_path) as f:
                ss = json.load(f)
            if ss.get("day") == str(d):
                self.sent = set(ss["sent"])
                self.done = set(ss["done"]) - {"live", "tokcheck", "mkt"}
                self.opt = ss["opt"]
                self.n_alerts = ss.get("n_alerts", 0)
                self.skipped = ss.get("skipped", [])
                self.cands = ss.get("cands", [])
                self.resumed = True
        except Exception:
            pass

    def save_session(self):
        try:
            os.makedirs(C.STATE_DIR, exist_ok=True)
            with open(self.session_path, "w") as f:
                json.dump({"day": str(self.day), "sent": sorted(self.sent),
                           "done": sorted(self.done), "opt": self.opt,
                           "n_alerts": self.n_alerts, "skipped": self.skipped[-50:],
                           "cands": self.cands[-150:]}, f)
        except Exception as e:
            log.warning("Could not save session: %s", e)

    # ---------- helpers ----------
    def is_paused(self):
        return CT.paused()

    def note(self, sig, now, status, score=None):
        """Remember every evaluated setup (for /signals, /top5, the dashboard)."""
        self.cands.append({
            "time": f"{now:%H:%M}", "kind": sig["kind"], "symbol": sig["symbol"],
            "setup": sig.get("setup") or sig.get("strategy", ""),
            "side": "SPREAD" if sig["kind"] == "OPT_SELL" else ("BUY" if sig["direction"] > 0 else "SELL"),
            "score": score, "band": SC.band(score) if score is not None else "-",
            "entry": sig["entry"], "sl": sig["sl"], "target": sig["target"], "status": status})
        self.cands = self.cands[-150:]

    def skip(self, sig, why, now, score=None):
        log.info("SKIP %s: %s", sig["key"], why)
        sc = f" (score {score})" if score is not None else ""
        self.skipped.append(f"{now:%H:%M} {sig['kind']} {sig['symbol']} {sig.get('setup', '')}{sc}: {why}")
        self.note(sig, now, f"blocked: {why}", score)
        return False

    def win_ratio(self, sig, now):
        """Replay the same setup on history. None = cannot be replayed (live OI setups)."""
        if not C.ENABLE_WIN_RATIO:
            return None
        k, d, setup = sig["kind"], sig["direction"], sig.get("setup")
        try:
            if k == "INTRADAY":
                hist = self.client.history_5m(sig["watch_key"], now.date(), C.WIN_INTRADAY_DAYS)
                return BT.intraday(hist, setup, d)
            if k == "SWING":
                mk = next((x for x, nm in self.indices if nm == C.MARKET_INDEX), None)
                nifty = self.client.daily(mk, now.date()) if mk else None
                return BT.swing(self.client.daily(sig["watch_key"], now.date()), setup, d, nifty)
            if k == "OPT_SWING":
                return BT.index_swing(self.client.daily(sig["underlying"], now.date()), setup, d)
        except TokenExpired:
            raise
        except Exception as e:
            log.warning("Win ratio %s: %s", sig["key"], e)
        return None

    def size(self, sig):
        """Quantity / lots for the alert (also used to estimate the day's P&L)."""
        k, m = sig["kind"], self.market.size_mult()
        note = " · ½ size: volatile market" if m < 1 else ""
        if k in ("INTRADAY", "SWING"):
            qty, line = SZ.stock(sig["entry"], sig["sl"], k == "INTRADAY", m)
            return qty, line + (note if qty else "")
        if k in ("OPT_BUY", "OPT_SWING"):
            lot = int(sig["pick"].get("lot_size") or 1)
            lots, line = SZ.option(sig["entry"], sig["sl"], lot, m)
            return lots * lot, line + (note if lots else "")
        if k == "OPT_SELL":
            lot = next((self.client.lots[l["key"]] for l in sig["legs"]
                        if self.client.lots.get(l["key"])), 1)
            lots, line = SZ.spread(sig["max_loss"], lot, m)
            return lots * lot, line + (note if lots else "")
        return 0, ""

    def emit(self, sig, now, ikey=None, df=None):
        """Checks (pause, market, size, risk, win ratio, score, news), then sends the alert.
        df = candles of the stock / index behind the signal (for the score). True if sent."""
        if not sig or sig["key"] in self.sent:
            return False
        self.sent.add(sig["key"])
        if self.is_paused():
            return self.skip(sig, "bot paused (/resume)", now)
        if self.market.blocks():
            return self.skip(sig, "volatile market (VOLATILE_MODE=BLOCK)", now)
        units, size_line = self.size(sig)
        if not units:
            return self.skip(sig, size_line.split("– ")[-1] or "position size 0", now)
        sig["units"] = units
        sig["sector"] = sectors.sector(sig["symbol"], sig["kind"])
        sig["regime"] = self.market.label
        sl_hits, day_pnl = self.tracker.today_stats()
        why = RK.check(sig, self.n_alerts, sl_hits, day_pnl, list(self.tracker.pos.values()),
                       abs(sig["entry"] - sig["sl"]) * units, sig["sector"])
        if why:
            return self.skip(sig, why, now)
        hr = self.win_ratio(sig, now)
        own = self.tracker.win_ratio(90, sig["kind"], sig.get("setup", ""))
        try:
            score, parts = SC.compute(sig, df, self.market, hr, own)
        except Exception as e:
            log.warning("Score %s: %s", sig["key"], e)
            score, parts = 70, {}
        sig["score"] = score
        why = BT.blocks(hr)
        if why:
            return self.skip(sig, why, now, score)
        if score < C.WATCH_SCORE:
            return self.skip(sig, f"score {score} < {C.WATCH_SCORE:g} (rejected)", now, score)
        extra = [size_line]
        if C.ENABLE_WIN_RATIO:
            extra.append(BT.text(hr))
        if self.news and sig["kind"] in ("INTRADAY", "SWING"):
            try:
                lines, why = self.news.tag(sig["symbol"], now.date(), sig["kind"] == "SWING")
            except Exception as e:
                lines, why = [], None
                log.info("News %s: %s", sig["symbol"], e)
            if why:
                return self.skip(sig, why, now, score)
            extra += lines
        if score < C.MIN_SCORE:  # watchlist: no actionable alert
            self.note(sig, now, "watchlist", score)
            if C.SEND_WATCHLIST:
                notifier.send(f"👀 {SC.header(score, sig)} · {html.escape(sig['symbol'])} "
                              f"{sig.get('setup', '')} @ {sig['entry']} (watch only, not tracked)")
            return False
        pid, msgs = (self.tracker.open(sig, now) if C.ENABLE_EXIT_ALERTS else (None, []))
        if msgs == ["DUP"]:
            return False
        for m in msgs:
            notifier.send(m)
        if sig["kind"] in RK.INTRADAY_KINDS:
            self.n_alerts += 1
        self.note(sig, now, "sent", score)
        log.info("SIGNAL %s score %s", sig["key"], score)
        exits = "Exit fully at SL or target." if not C.TRAILING_SL else "Trailing SL after +1R."
        track = f"\n<i>Tracking #{pid} · /close {pid} if not taken</i>" if pid else ""
        head = (f"{SC.header(score, sig)} · Market {self.market.label}\n"
                + (f"<i>{SC.parts_text(parts)}</i>\n" if parts else ""))
        notifier.send(head + fmt(sig, None) + "\n" + "\n".join(x for x in extra if x)
                      + f"\n<i>{exits}</i>" + track)
        self.paper_open(sig, ikey, now)
        return True

    # ---------- paper trading (virtual money only, no real orders) ----------
    def paper_open(self, sig, ikey, now):
        if not self.paper.enabled:
            return
        try:
            k = sig["kind"]
            if k in ("OPT_BUY", "OPT_SWING"):
                p = sig.get("pick") or {}
                ikey = p.get("instrument_key") or p.get("key")
                name = f"{sig['symbol']} {p.get('strike')} {p.get('opt')}"
                side, lot = "BUY", int(p.get("lot_size") or p.get("lot") or 1)
                ltp = sig["entry"] if k == "OPT_BUY" else None  # option swing: next live price
            elif k in ("SWING", "INTRADAY"):
                name, lot = sig["symbol"], 1
                side = "BUY" if sig["direction"] > 0 else "SELL"
                live_px = self.live.ltp(ikey) if self.live and k != "SWING" else None
                ltp = None if k == "SWING" else (live_px or sig["entry"])  # swing: next open
            else:
                return  # hedged option-sell spreads are not paper traded
            if not ikey:
                log.warning("Paper: no instrument key for %s, skipped", sig["key"])
                return
            msg = self.paper.open_trade(k, name, ikey, side, sig["sl"], sig["target"],
                                        ltp=ltp, lot_size=lot, is_option=k.startswith("OPT"), now=now)
            if msg:
                notifier.send(msg)
        except Exception as e:
            log.warning("Paper open %s: %s", sig.get("key"), e)

    def paper_check(self, now):
        if time.time() - self.last_paper < PAPER_CHECK_SEC:
            return
        self.last_paper = time.time()
        keys = self.paper.keys_needed()
        if not keys:
            return
        px = {}
        if self.live:
            px = {k: v for k in keys if (v := self.live.ltp(k)) is not None}
        missing = [k for k in keys if k not in px]
        if missing:
            px.update(self.client.ltp(missing))
        for m in self.paper.update(px, now):
            notifier.send(m)

    def handle_commands(self):
        ups = notifier.get_updates(self.tg_offset)
        first = self.tg_offset is None
        for u in ups:
            self.tg_offset = u["update_id"] + 1
            if first:
                continue  # ignore backlog from before startup
            m = u.get("message") or u.get("channel_post") or {}
            if str(m.get("chat", {}).get("id")) != C.TELEGRAM_CHAT_ID:
                continue
            text = m.get("text") or ""
            parts = text.split()
            if parts and "code=" in text and not parts[0].startswith("/"):
                parts = ["/code", text]  # pasted the redirected URL directly
            if not parts or not parts[0].startswith("/"):
                continue
            cmd = parts[0].split("@")[0].lower()
            if cmd in ("/start", "/code") and len(parts) > 1:
                self.use_code(parts[1])
            elif cmd == "/start":
                cmd = "/help"
                notifier.send("🤖 Upstox Alert Bot is running. Send /help for commands.")
            elif cmd == "/positions":
                notifier.send(self.tracker.summary())
            elif cmd == "/close" and len(parts) > 1:
                notifier.send(self.tracker.close(parts[1].lstrip("#")))
            elif cmd == "/closeall":
                kind = parts[1].upper() if len(parts) > 1 else None
                ids = [pid for pid, p in self.tracker.pos.items() if not kind or p["kind"] == kind]
                for pid in ids:
                    self.tracker.pos.pop(pid)
                self.tracker._save()
                notifier.send(f"✖️ Stopped tracking {len(ids)} position(s)")
            elif cmd == "/paper":
                notifier.send(self.paper.positions_text())
            elif cmd == "/pnl":
                notifier.send(self.paper.pnl_text())
            elif cmd == "/paperclose" and len(parts) > 1:
                notifier.send(self.paper.remove(parts[1].lstrip("#")))
            elif cmd == "/paperreset":
                notifier.send(self.paper.reset())
            elif cmd == "/status":
                feed = "live" if self.live and self.live.is_live() else "REST/idle"
                sl_hits, pnl = self.tracker.today_stats()
                notifier.send(f"Active: {self.active} · Feed: {feed} · "
                              f"Tracked: {len(self.tracker.pos)} · "
                              f"Paper: {'ON' if self.paper.enabled else 'OFF'}\n"
                              f"Today: {self.n_alerts}/{C.MAX_ALERTS_PER_DAY} intraday alerts · "
                              f"{sl_hits}/{C.MAX_SL_HITS_PER_DAY} SL hits · est. P&L Rs {pnl:,.0f} · "
                              f"{len(self.skipped)} setups blocked")
            elif cmd == "/market":
                notifier.send(self.market.text())
            elif cmd == "/risk":
                notifier.send(self.risk_text())
            elif cmd == "/performance":
                days = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 90
                notifier.send(perf.text(self.tracker.log, days))
            elif cmd in ("/signals", "/swing", "/intraday", "/options", "/top5"):
                notifier.send(self.signals_text(cmd))
            elif cmd == "/pause":
                CT.set_paused(True)
                notifier.send("⏸️ Paused: no new alerts. Exit alerts on tracked trades continue. /resume")
            elif cmd == "/resume":
                CT.set_paused(False)
                notifier.send("▶️ Resumed: new alerts on.")
            elif cmd == "/settings":
                notifier.send(CT.settings_text())
            elif cmd == "/set" and len(parts) > 2:
                notifier.send(CT.set_value(parts[1], " ".join(parts[2:])))
            elif cmd == "/setreset":
                notifier.send(CT.reset())
            elif cmd == "/winratio":
                won, n = self.tracker.win_ratio()
                notifier.send(f"🏆 Win ratio, last 30 days: <b>{won * 100 // n}%</b> ({won} won of {n} "
                              f"closed alert trades)" if n else "No closed alert trades in the last 30 days.")
            elif cmd == "/skipped":
                notifier.send("<b>Blocked today</b>\n" + html.escape("\n".join(self.skipped[-20:]))
                              if self.skipped else "Nothing blocked today.")
            elif cmd == "/news" and self.news:
                notifier.send(self.news.digest([n for _, n in self.stocks + self.swings],
                                               dt.datetime.now(IST).date()))
            elif cmd == "/login":
                self.send_login("Login link")
            elif cmd == "/help":
                notifier.send("/login – Upstox login link\n/code XXXX – finish login manually\n/positions – tracked trades\n"
                              "/close N – stop tracking #N\n/closeall [SWING|OPT_SWING] – stop tracking all\n/status\n"
                              "/skipped – setups blocked by risk / win ratio / news\n/winratio – the bot's own win ratio\n"
                              "/signals /top5 /swing /intraday /options – today's signals with scores\n"
                              "/market – market condition\n/risk – limits used today\n"
                              "/performance [days] – strategy stats\n/pause /resume – new alerts off/on\n"
                              "/settings · /set KEY VALUE · /setreset\n/news – results ahead\n"
                              "/paper – open paper trades\n/pnl – paper P&L\n"
                              "/paperclose N – remove paper trade #N\n/paperreset – restart paper account")
        if first and self.tg_offset is None:
            self.tg_offset = 0

    def risk_text(self):
        sl_hits, pnl = self.tracker.today_stats()
        open_r = sum(RK.pos_risk(p) for p in self.tracker.pos.values())
        by_sec = {}
        for p in self.tracker.pos.values():
            by_sec[p.get("sector") or "?"] = by_sec.get(p.get("sector") or "?", 0) + RK.pos_risk(p)
        sec = "\n".join(f"• {html.escape(str(k))}: Rs {v:,.0f}" for k, v in
                        sorted(by_sec.items(), key=lambda x: -x[1])) or "• none"
        return (f"🛡️ <b>Risk today</b>{' · PAUSED' if self.is_paused() else ''}\n"
                f"Intraday alerts {self.n_alerts}/{C.MAX_ALERTS_PER_DAY} · SL hits "
                f"{sl_hits}/{C.MAX_SL_HITS_PER_DAY} · est. P&L Rs {pnl:,.0f} "
                f"(limit -Rs {C.CAPITAL * C.DAILY_LOSS_LIMIT_PCT / 100:,.0f})\n"
                f"Open risk Rs {open_r:,.0f} of Rs {C.CAPITAL * C.MAX_OPEN_RISK_PCT / 100:,.0f} "
                f"allowed\nBy sector:\n{sec}\n"
                f"Per trade: max loss Rs {SZ.max_loss():,.0f} · RR swing 1:{C.MIN_RR_SWING:g}, "
                f"others 1:{C.MIN_RR:g} · size x{self.market.size_mult():g} ({self.market.label})")

    def signals_text(self, cmd):
        rows = [c for c in self.cands if c["status"] in ("sent", "watchlist")]
        if cmd == "/swing":
            rows = [c for c in rows if c["kind"] in ("SWING", "OPT_SWING")]
        elif cmd == "/intraday":
            rows = [c for c in rows if c["kind"] == "INTRADAY"]
        elif cmd == "/options":
            rows = [c for c in rows if c["kind"].startswith("OPT")]
        if cmd == "/top5":
            rows = sorted(rows, key=lambda c: -(c["score"] or 0))[:5]
        else:
            rows = rows[-15:]
        if not rows:
            return "No signals yet today."
        title = {"/top5": "Top 5 today"}.get(cmd, f"Signals today ({cmd[1:]})")
        return f"<b>{title}</b>\n" + "\n".join(
            f"{c['time']} {'🟢' if c['band'] in ('A+', 'A') else '🟡'} {c['band']} {c['score']} · "
            f"{c['kind']} {html.escape(c['symbol'])} {c['setup']} {c['side']} @ {c['entry']} "
            f"SL {c['sl']} T {c['target']}{'' if c['status'] == 'sent' else ' (watch)'}"
            for c in rows)

    def send_login(self, reason):
        notifier.send(f"🔑 <b>{reason}</b>\n<a href=\"{auth.login_url(self.bot_user)}\">Tap here to log in "
                      f"to Upstox</a>.\nAfter login, tap <b>Start</b> when Telegram opens – or copy the "
                      f"page address and send it here (or <code>/code XXXX</code>).")

    def use_code(self, raw):
        code = auth.extract_code(raw)
        if not code:
            return notifier.send("❌ Couldn't find a login code in that. Send /login to try again.")
        try:
            self.store.set(auth.exchange(code))
            notifier.send("✅ Upstox login successful. Scanning with today's token.")
        except Exception as e:
            notifier.send(f"❌ Login failed: {html.escape(str(e))}\nSend /login for a fresh link "
                          f"(codes work once and expire quickly).")

    def token_refresh(self):
        """Pick up a new token saved by the login page."""
        if self.store.version != self.token_version:
            self.token_version = self.store.version
            self.client.set_token(self.store.get())
            self.token_bad = False
            if self.live:
                self.live.stop()
                self.live = None
            self.done.discard("live")
            self.done.discard("tokcheck")

    # ---------- scans ----------
    def _swing_seen(self):
        try:
            with open(self.swing_seen_path) as f:
                return json.load(f)
        except Exception:
            return {}

    def swing_scan(self, now, eod=False):
        n = 0
        regime, nifty = 0, None
        mk = next((k for k, nm in self.indices if nm == C.MARKET_INDEX), None)
        if mk:
            try:
                nifty = self.client.daily(mk, now.date(), include_today=eod)
                regime = ST.daily_regime(nifty)
                self.update_market_daily(nifty, now)
            except TokenExpired:
                raise
            except Exception as e:
                log.warning("Regime: %s", e)
        seen = self._swing_seen()  # same daily candle is seen by 15:40 scan and next 8:30 scan
        cutoff = (now.date() - dt.timedelta(days=7)).isoformat()
        seen = {k: v for k, v in seen.items() if v >= cutoff}
        for key, name in self.swings:
            try:
                sdf = self.client.daily(key, now.date(), include_today=eod)
                sig = ST.swing_signal(sdf, name, key, regime, nifty)
                if sig and sig["key"] not in seen:
                    seen[sig["key"]] = now.date().isoformat()
                    if C.SWING_OPTION_ALT and sig["direction"] > 0:
                        sig["opt_alt"] = self.stock_option_alt(key, sig, now)
                    n += bool(self.emit(sig, now, key, sdf))
                time.sleep(0.2)  # stay well inside Upstox API rate limits on big lists
            except TokenExpired:
                raise
            except Exception as e:
                log.warning("Swing %s: %s", name, e)
        if C.ENABLE_OPTIONS_SWING:
            n_opt = self.option_swing_scan(now, eod, seen)
            n += n_opt
        try:
            with open(self.swing_seen_path, "w") as f:
                json.dump(seen, f)
        except Exception:
            pass
        when = "Post-close" if eod else "Pre-market"
        reg = {1: "NIFTY above 50 DMA", -1: "NIFTY below 50 DMA"}.get(regime, "regime n/a")
        notifier.send(f"📅 {when} swing scan done: {n} alert(s) from {len(self.swings)} stocks "
                      f"({reg}). Blocked setups: /skipped")

    def update_market_daily(self, nifty, now):
        try:
            vix_d = self.client.daily(C.VIX_KEY, now.date())
        except TokenExpired:
            raise
        except Exception:
            vix_d = None
        self.market.update_daily(nifty, vix_d)

    def stock_option_alt(self, key, sig, now):
        """F&O stocks only: a monthly, slightly-ITM call as an alternative to the cash trade."""
        try:
            exp = self.client.expiry_after(key, now.date(), 15)
            if not exp:
                return None
            cdf = S.chain_df(self.client.option_chain(key, exp))
            if cdf.empty:
                return None
            pick = S.best_buy(cdf, "CE", sig["entry"], strict=True,
                              dmin=C.OPT_SWING_DELTA_MIN, dmax=C.OPT_SWING_DELTA_MAX)
            if not pick:
                return None
            sl, tgt, _ = ST.premium_levels(pick["ltp"], pick["delta"], abs(sig["entry"] - sig["sl"]),
                                           C.SWING_RR, C.OPT_SWING_SL_MIN_PCT, C.OPT_SWING_SL_MAX_PCT)
            return {**pick, "expiry": exp, "sl": sl, "target": tgt}
        except TokenExpired:
            raise
        except Exception as e:
            log.info("No option alt for %s: %s", sig["symbol"], e)  # not an F&O stock
            return None

    def option_swing_scan(self, now, eod, seen):
        n = 0
        for key, name in self.indices:
            try:
                idf_d = self.client.daily(key, now.date(), include_today=eod)
                sig = ST.index_swing_signal(idf_d, name, key)
                if not sig:
                    continue
                exp = self.client.expiry_after(key, now.date(), C.OPT_SWING_MIN_DTE)
                if not exp:
                    continue
                cdf = S.chain_df(self.client.option_chain(key, exp))
                if cdf.empty:
                    continue
                osig = ST.option_swing_setup(cdf, sig, exp)
                if not osig or osig["key"] in seen:
                    continue
                seen[osig["key"]] = now.date().isoformat()
                osig["pick"]["lot_size"] = self.client.lots.get(osig["pick"]["key"], 1)
                n += bool(self.emit(osig, now, None, idf_d))
            except TokenExpired:
                raise
            except Exception as e:
                log.warning("Option swing %s: %s", name, e)
        return n

    def scan(self, now):
        entries = between(now, C.ENTRY_START, C.NO_NEW_ENTRY_AFTER)
        for key, name in self.indices:  # index trend = filter for stocks and option buys
            try:
                idf = self.client.candles(key, C.CANDLE_MINUTES, now)
                self.idx_df[name] = idf
                self.idx_bias[name] = ST.trend_bias(idf)
                self.idx_chg[name] = day_change_pct(idf) if idf is not None and len(idf) else None
            except TokenExpired:
                raise
            except Exception as e:
                log.warning("Bias %s: %s", name, e)
        mkt = self.idx_bias.get(C.MARKET_INDEX, 0)
        mkt_chg = self.idx_chg.get(C.MARKET_INDEX)
        try:
            vix = self.client.ltp([C.VIX_KEY]).get(C.VIX_KEY)
        except TokenExpired:
            raise
        except Exception:
            vix = None
        self.market.update_intraday(mkt, mkt_chg, vix)
        for key, name in self.stocks:
            try:
                if C.ENABLE_INTRADAY and entries:
                    if sum(1 for k in self.sent if k.startswith(f"INTRA-{name}-")) \
                            >= C.INTRA_MAX_PER_STOCK:
                        continue  # enough alerts on this stock today
                    sdf = self.client.candles(key, C.CANDLE_MINUTES, now)
                    self.emit(ST.intraday_signal(sdf, name, key, mkt, mkt_chg), now, key, sdf)
            except TokenExpired:
                raise
            except Exception as e:
                log.warning("Stock scan %s: %s", name, e)
        if time.time() - self.last_opt_scan < C.OPTIONS_SCAN_SEC:
            return
        self.last_opt_scan = time.time()
        for key, name in self.indices:
            try:
                expiry = self.client.nearest_expiry(key, now.date())
                cdf = S.chain_df(self.client.option_chain(key, expiry))
                if cdf.empty:
                    continue
                ctx = ST.analyse_chain(cdf, name, expiry, key)
                late_expiry = expiry == now.date().isoformat() and \
                    now.time() >= T(C.OPT_EXPIRY_CUTOFF)
                if C.ENABLE_OPTIONS_BUY and entries and not late_expiry \
                        and between(now, C.OPT_BUY_START, C.OPT_LAST_ENTRY):
                    prev = self.opt["buy"].get(name)
                    if ctx["bias"] != prev:
                        sig = ST.options_buy_setup(cdf, ctx, self.idx_bias.get(name, 0),
                                                   self.idx_df.get(name))
                        if sig or ctx["bias"] == "NEUTRAL":
                            self.opt["buy"][name] = ctx["bias"]  # else retry until price agrees
                        if sig:
                            sig["pick"]["lot_size"] = self.client.lots.get(sig["pick"]["key"], 1)
                        self.emit(sig, now, None, self.idx_df.get(name))
                if C.ENABLE_OPTIONS_SELL and between(now, C.SELL_START, C.SELL_END):
                    prev = self.opt["sell"].get(name)
                    self.opt["sell"][name] = ctx["bias"]
                    if ctx["bias"] != prev:
                        self.emit(ST.options_sell_setup(cdf, ctx), now, None, self.idx_df.get(name))
                spike = ST.iv_spike(ctx, self.opt["iv"])
                if spike:
                    notifier.send(fmt({**spike, "kind": "IV"}, None))
            except TokenExpired:
                raise
            except Exception as e:
                log.warning("Options scan %s: %s", name, e)

    def start_live(self, now):
        keys = [k for k, _ in self.stocks + self.indices]
        self.live = LiveFeed(self.store.get(), keys)
        if not self.live.start():
            self.live = None

    def check_positions(self):
        keys = self.tracker.keys_needed()
        if not keys:
            return
        px = {}
        if self.live:
            px = {k: v for k in keys if (v := self.live.ltp(k)) is not None}
        missing = [k for k in keys if k not in px]
        if missing:
            px.update(self.client.ltp(missing))
        for m in self.tracker.check(px):
            notifier.send(m)

    def tick(self, now):
        if "mkt" not in self.done:
            self.done.add("mkt")
            mk = next((k for k, nm in self.indices if nm == C.MARKET_INDEX), None)
            if mk:
                try:
                    self.update_market_daily(self.client.daily(mk, now.date()), now)
                except TokenExpired:
                    raise
                except Exception as e:
                    log.warning("Market: %s", e)
            if not self.resumed:
                notifier.send(self.market.text())
        self.pub.maybe(self, now)
        if self.news and "news" not in self.done:
            self.done.add("news")
            notifier.send(self.news.digest([n for _, n in self.stocks + self.swings], now.date()))
        if C.ENABLE_SWING and "swing" not in self.done and now.time() >= T(C.SWING_SCAN_TIME):
            self.done.add("swing")
            self.swing_scan(now)
        if C.ENABLE_SWING and C.SWING_EOD_TIME and "swing_eod" not in self.done \
                and now.time() >= T(C.SWING_EOD_TIME):
            self.done.add("swing_eod")
            self.swing_scan(now, eod=True)
        if not between(now, C.MARKET_OPEN, C.MARKET_CLOSE):
            if self.live:
                self.live.stop()
                self.live = None
            return
        if C.ENABLE_LIVE_FEED and "live" not in self.done:
            self.done.add("live")
            self.start_live(now)
        if C.ENABLE_EXIT_ALERTS:
            self.check_positions()
        if self.paper.enabled:
            self.paper_check(now)
        if "sq" not in self.done and now.time() >= T(C.SQUARE_OFF_TIME):
            self.done.add("sq")
            px = {}
            try:
                keys = self.tracker.keys_needed()
                px = {k: v for k in keys if self.live and (v := self.live.ltp(k)) is not None}
                miss = [k for k in keys if k not in px]
                if miss:
                    px.update(self.client.ltp(miss))
            except TokenExpired:
                raise
            except Exception as e:
                log.warning("Square-off prices: %s", e)
            for m in self.tracker.square_off(px):
                notifier.send(m)
        if time.time() - self.last_scan >= C.SCAN_INTERVAL_SEC:
            self.last_scan = time.time()
            self.scan(now)

    def run(self):
        """Returns True if the workflow should start another run to continue today."""
        now = dt.datetime.now(IST)
        if not C.is_market_day(now.date()) or now.time() >= T(C.ACTIVE_END):
            log.info("Market holiday/weekend or outside 08:00–17:00 window – nothing to do.")
            return False
        self.reset_day(now.date())
        notifier.send("🔁 Bot resumed in a fresh GitHub run." if self.resumed
                      else "🤖 Upstox alert bot started. Send /help for commands.")
        if self.token_bad:
            self.send_login("Upstox login needed to start")
        try:
            return self.loop()
        finally:
            if self.live:
                self.live.stop()
            self.save_session()
            if self.paper.enabled:
                self.paper.save()

    def loop(self):
        while True:
            now = dt.datetime.now(IST)
            if now.time() >= T(C.ACTIVE_END):
                if self.paper.enabled:
                    notifier.send(self.paper.pnl_text(now))
                notifier.send("😴 Scan window closed for today.")
                self.pub.maybe(self, now, force=True)
                return False
            if time.time() - self.started >= C.MAX_RUNTIME_MIN * 60:
                log.info("Runtime limit reached – handing over to a new run.")
                self.pub.maybe(self, now, force=True)
                return True
            self.handle_commands()
            self.token_refresh()
            if now.time() < T(C.ACTIVE_START):
                time.sleep(30)
                continue
            if not self.active:
                if not self.resumed:
                    notifier.send("✅ Scanner active. Watching for setups…")
                self.active = True
            try:
                if "tokcheck" not in self.done and not self.token_bad:
                    self.done.add("tokcheck")
                    self.client.check_token()
                if self.token_bad:
                    time.sleep(C.FAST_LOOP_SEC)
                    continue
                self.tick(now)
            except TokenExpired:
                self.token_bad = True
                self.send_login("Upstox token expired – please log in")
                time.sleep(C.FAST_LOOP_SEC)
                continue
            except Exception as e:
                log.exception("Tick error: %s", e)
            time.sleep(C.FAST_LOOP_SEC)


if __name__ == "__main__":
    miss = C.missing_vars()
    if miss:
        log.error("Missing environment variables: %s", ", ".join(miss))
        sys.exit(1)
    cont = Bot().run()
    out = os.getenv("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write(f"continue={'true' if cont else 'false'}\n")
