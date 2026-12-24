"""NSE news for the watchlist: upcoming results / board meetings (event calendar) and the
latest corporate announcements of a stock. Best effort: NSE often blocks cloud servers
(GitHub runners). On failure the bot simply says "news n/a" and keeps working."""
import datetime as dt
import html
import logging
import time

import requests

import config as C

log = logging.getLogger(__name__)
NSE = "https://www.nseindia.com"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
           "Accept": "application/json,text/plain,*/*", "Accept-Language": "en-IN,en;q=0.9",
           "Referer": "https://www.nseindia.com/"}


class News:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers.update(HEADERS)
        self.ready = 0.0
        self.fails = 0
        self.events = None       # symbol -> [(date, purpose)]
        self.events_day = None
        self.ann = {}            # symbol -> (fetched_at, rows)

    def _get(self, path, params=None):
        if self.fails >= 3:
            raise RuntimeError("NSE blocked for today")
        try:
            if time.time() - self.ready > 600:  # NSE needs its cookies first
                self.s.get(NSE, timeout=10)
                self.ready = time.time()
            r = self.s.get(NSE + path, params=params, timeout=12)
            r.raise_for_status()
            self.fails = 0
            return r.json()
        except Exception:
            self.fails += 1
            raise

    def reset_day(self):
        self.fails = 0

    # ---------- results / board meetings ----------
    def load_events(self, today):
        if self.events_day == today:
            return self.events
        self.events_day, self.events = today, None
        try:
            rows = self._get("/api/event-calendar")
            ev = {}
            for r in rows or []:
                try:
                    d = dt.datetime.strptime(r.get("date", ""), "%d-%b-%Y").date()
                except ValueError:
                    continue
                ev.setdefault(r.get("symbol", "").upper(), []).append(
                    (d, (r.get("purpose") or r.get("bm_desc") or "Board meeting").strip()))
            self.events = ev
            log.info("NSE event calendar: %d symbols", len(ev))
        except Exception as e:
            log.warning("NSE event calendar unavailable: %s", e)
        return self.events

    def upcoming(self, symbol, today, days=None):
        """[(date, purpose)] within the next `days` days (incl. today)."""
        days = C.RESULTS_WARN_DAYS if days is None else days
        ev = self.load_events(today) or {}
        return sorted((d, p) for d, p in ev.get(symbol.upper(), [])
                      if 0 <= (d - today).days <= days)

    def digest(self, symbols, today):
        """Morning message: watchlist stocks with results / board meetings this week."""
        if self.load_events(today) is None:
            return "📰 NSE event calendar not reachable today (news n/a)."
        lines = []
        for sym in sorted(set(symbols)):
            for d, p in self.upcoming(sym, today):
                when = "TODAY" if d == today else d.strftime("%a %d %b")
                lines.append(f"• <b>{html.escape(sym)}</b> – {when}: {html.escape(p[:60])}")
        if not lines:
            return f"📰 No results/board meetings for your watchlist in the next {C.RESULTS_WARN_DAYS} days."
        return "📰 <b>Results / board meetings ahead</b>\n" + "\n".join(lines[:25])

    # ---------- latest announcements ----------
    def announcements(self, symbol, hours=24):
        sym = symbol.upper()
        got = self.ann.get(sym)
        if not got or time.time() - got[0] > 900:
            try:
                rows = self._get("/api/corporate-announcements",
                                 {"index": "equities", "symbol": sym}) or []
            except Exception as e:
                log.info("Announcements %s: %s", sym, e)
                return None
            got = (time.time(), rows)
            self.ann[sym] = got
        out, now = [], dt.datetime.now()
        for r in got[1][:10]:
            try:
                t = dt.datetime.strptime(r.get("an_dt", ""), "%d-%b-%Y %H:%M:%S")
            except ValueError:
                continue
            if (now - t).total_seconds() <= hours * 3600:
                out.append((t, (r.get("desc") or "").strip()))
        return out

    def tag(self, symbol, today, swing):
        """Lines to add to an alert, and a skip reason (swing into results)."""
        lines, skip = [], None
        up = self.upcoming(symbol, today) if self.events is not None or self.fails < 3 else []
        if up:
            d, p = up[0]
            when = "TODAY" if d == today else f"in {(d - today).days} day(s) ({d.strftime('%d %b')})"
            lines.append(f"⚠️ {html.escape(p[:50])} {when}")
            if swing and C.SKIP_SWING_BEFORE_RESULTS:
                skip = f"results/board meeting {when}"
        ann = self.announcements(symbol)
        if ann:
            t, desc = ann[0]
            lines.append(f"📰 {t.strftime('%d %b %H:%M')}: {html.escape(desc[:70])}")
        return lines, skip
