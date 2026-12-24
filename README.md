# Upstox Alert Bot V3 – Smart Signals (free on GitHub Actions)

Telegram alerts for NSE stocks and NIFTY/BANKNIFTY options. **Alerts only – no orders are placed.**

Every setup goes through: pause check → market condition → **position size** → **risk limits**
(daily, open risk, same-sector risk) → **win ratio** (same setup replayed on history) →
**signal score 0–100** → NSE **results/news** check. Only **A (75+) and A+ (85+)** signals become
alerts; **65–74** are sent as short *watchlist* notes (not tracked); below 65 are rejected.
Exits are **fixed** (full exit at SL or target) unless `TRAILING_SL=true`.

**Score = Trend 20 · Volume 15 · Momentum 15 · Market alignment 15 · Support/Resistance 15 ·
Risk:Reward 10 · History 10.** It is a rule-based quality rating, **not** a probability of winning.
History = win ratio of the same setup on the stock's own past data, blended with the bot's own
results for that strategy once it has 10+ closed trades (performance learning).

**Market condition** (NIFTY daily trend + ADX, NIFTY 5-min trend, India VIX): BULLISH, BEARISH,
SIDEWAYS or VOLATILE. Preferred strategies for the condition score higher; VOLATILE halves the
size (`VOLATILE_MODE=REDUCE`), or blocks new alerts (`BLOCK`).

| Module | Timeframe | Logic |
|---|---|---|
| Swing | Daily, scanned 08:30 + 15:40 | **BREAKOUT** (20-day high on 1.5× volume; **BREAKOUT55** if it is also a 55-day high), **ACCUM** (volume accumulation: up-day volume ≥ 2× down-day volume over 10 days, OBV at a 50-day high, within 3% of the 50-day high, close above the 5-day high), **PULLBACK** (dip to 20 EMA in an uptrend, then reversal), **FLAG** (>10% run, tight 5-day base, base high broken), **RECLAIM** (close back above the 20-day average in an uptrend) or **BOUNCE** (RSI < 30 yesterday, close above yesterday's high, above 200 DMA). Needs 50/200 DMA trend, NIFTY regime, relative strength vs NIFTY (3 months), liquidity. Target 1:2. F&O stocks also get a monthly call option alternative |
| Intraday | 5-min | **ORB** (15-min opening-range breakout, till 11:30), **PDHL** (previous-day high/low breakout), **SWEEP** (liquidity sweep: poke beyond previous-day low/high, then reclaim), **PULLBACK** (dip to EMA21/VWAP, trend resumes), **MOMENTUM** (new day high/low, ADX ≥ 25, ±1% day) or **CROSS** (EMA 9/21). Filters: volume, VWAP side, ADX trend strength, **Supertrend (10,3) confirmation**, 15-min trend, RSI not stretched, stronger/weaker than NIFTY today, NIFTY trend. Max 2 alerts per stock per day. Target 1:2 |
| Options buy (intraday) | Chain every 120s, 09:45–14:00 | PCR + OI change bias, confirmed by index 5-min trend with ADX ≥ 18, room before the next OI wall. Strike delta 0.40–0.65, liquid. SL/target from the index's own swing, mapped through delta (12–25% of premium, 1:2) |
| Options swing (positional) | Daily, with the swing scans | NIFTY/BANKNIFTY daily trend (close > 20 EMA > 50 DMA, ADX ≥ 18) + 20-day breakout or 20 EMA pullback. Expiry ≥ 7 days out, slightly ITM (delta 0.50–0.70). SL 20–40% of premium from the index stop, 1:2, time exit 5 days |
| Options sell | Chain, 09:45–14:00 | Bullish → Bull Put Spread, Bearish → Bear Call Spread, Neutral → Iron Condor. Short strike: OTM delta 0.15–0.30 at/beyond OI wall, hedged 4 strikes away |
| Exits | Every 5s | Fixed: full exit at SL or target, opposite signal, spread profit/SL, spot breach, 15:15 square-off (intraday only), time exits. `TRAILING_SL=true` brings back SL-to-cost at +1R, book 50% and trailing |

Turn setups on/off with `INTRA_SETUPS=ORB,PULLBACK,CROSS`, `SWING_SETUPS=BREAKOUT,PULLBACK`,
`ENABLE_OPTIONS_SWING=false`, `SWING_OPTION_ALT=false`. All other settings are in `config.py`.

### New settings (add to BOT_SETTINGS, one per line)

V3 additions:

| Setting | Default | Meaning |
|---|---|---|
| `MIN_SCORE` / `WATCH_SCORE` | 75 / 65 | Alert at 75+, watchlist 65–74, reject below |
| `SEND_WATCHLIST` | true | Send a short note for 65–74 signals |
| `MIN_RR_SWING` / `MIN_RR` | 2 / 1.5 | Reward:risk for swing / everything else |
| `MAX_OPEN_RISK_PCT` | 6 | All open tracked trades together, % of capital |
| `MAX_SECTOR_RISK_PCT` / `MAX_PER_SECTOR` | 2.5 / 2 | Correlated trades: same NSE industry |
| `VIX_HIGH` / `VIX_JUMP_PCT` | 20 / 12 | India VIX level / jump that means VOLATILE |
| `VOLATILE_MODE` / `VOLATILE_SIZE_MULT` | REDUCE / 0.5 | REDUCE size, BLOCK alerts, or IGNORE |
| `INTRA_SUPERTREND` | true | Supertrend must agree (intraday) |
| `ENABLE_DASHBOARD` / `DASHBOARD_EVERY_MIN` | false / 60 | Free dashboard on GitHub Pages |

Most settings can also be changed from Telegram: `/set MIN_SCORE 70` (saved for later runs),
`/settings` to see them, `/setreset` to clear.

| Setting | Default | Meaning |
|---|---|---|
| `CAPITAL` | 500000 | Your capital, Rs (for quantity) |
| `RISK_PER_TRADE_PCT` / `MAX_LOSS_PER_TRADE` | 1 / 0 | Max loss per trade: % of capital, or a fixed Rs amount |
| `MAX_POSITION_PCT_SWING` / `_INTRADAY` | 20 / 50 | Max value of one stock position, % of capital |
| `MAX_OPTION_PREMIUM_PCT` | 10 | Max premium paid on one option buy, % of capital |
| `MAX_ALERTS_PER_DAY` | 8 | New intraday + option-intraday alerts per day |
| `MAX_SL_HITS_PER_DAY` | 3 | Stop intraday alerts after this many stop-losses |
| `DAILY_LOSS_LIMIT_PCT` | 2 | Stop intraday alerts after this estimated loss today |
| `MIN_RR` | 1.5 | Minimum reward:risk |
| `ENABLE_WIN_RATIO` | true | Replay the setup on history and show its win ratio (won = closed in profit) |
| `MIN_WIN_RATE` | 50 | Block setups whose past win ratio is lower (0 = show only) |
| `MIN_WIN_SAMPLES` / `WIN_FILTER_FEW_SAMPLES` | 6 / WARN | Fewer past trades = only a warning (`SKIP` to block) |
| `ENABLE_NEWS` | true | NSE results calendar + latest announcements (best effort) |
| `RESULTS_WARN_DAYS` / `SKIP_SWING_BEFORE_RESULTS` | 5 / true | Warn / skip swing buys into results |
| `TRAILING_SL` | false | Fixed exits; `true` = old trailing behaviour |

Telegram commands: `/start`, `/help`, `/login`, `/code XXXX`, `/status`, `/signals`, `/top5`,
`/swing`, `/intraday`, `/options`, `/market`, `/risk`, `/performance [days]`, `/winratio`,
`/skipped`, `/news`, `/positions`, `/close N`, `/closeall`, `/pause`, `/resume`, `/settings`,
`/set KEY VALUE`, `/setreset`, `/paper`, `/pnl`.

## Free dashboard (optional)
Add `ENABLE_DASHBOARD=true` to BOT_SETTINGS. The bot writes `docs/data.json` and pushes it
every hour and at the end of the day; open `https://<username>.github.io/<repo>/dashboard.html`.
It shows market condition, today's risk, top 5, all signals with scores, open trades, 90-day
performance by strategy and the rejected signals with reasons. **In a public repo anyone with
the link can see it** – leave it off if that matters to you.

## Deploy on GitHub Actions (free, no server)
1. Create a **public** GitHub repo and push this folder. (Public = unlimited free Actions
   minutes; your keys stay hidden in Secrets. A private repo gets only 2,000 free min/month,
   and this bot uses ~9 h per trading day.)
2. **Settings → Pages** → Source: *Deploy from a branch*, branch `main`, folder `/docs`.
   Your helper page will be `https://<username>.github.io/<repo>/`.
3. **Upstox developer app** → set Redirect URL to exactly that page address.
4. **Settings → Secrets and variables → Actions → Secrets**, add:
   `UPSTOX_API_KEY`, `UPSTOX_SECRET`, `UPSTOX_REDIRECT_URI` (same URL as step 3),
   `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.
5. Optional: under **Variables**, add `BOT_SETTINGS` with one `KEY=VALUE` per line, e.g.
   `STOCK_WATCHLIST=NSE_EQ|INE002A01018:RELIANCE` or `ENABLE_OPTIONS_SWING=false`.
6. **Actions** tab → enable workflows → *Upstox Alert Bot* → **Run workflow** to test.

It then starts by itself at 08:00 IST on weekdays (GitHub can be 5–30 min late; the 08:30 swing scan catches up), skips NSE holidays, runs 08:00–17:00 IST,
and restarts itself once mid-day (GitHub caps a job at 6 h). Token, positions and today's alerts are carried
over in the Actions cache (token encrypted).

## Daily login
Upstox tokens expire every night. When the bot sends **🔑 Login needed**:
tap the link → log in → Telegram opens → press **Start**. Done.
No GitHub Pages? Use `https://127.0.0.1/` as the redirect URL, and after login copy the
address from the browser bar (it shows an error page – that's fine) and send it to the bot.

## Notes
- The live feed only speeds up exit alerts. If it fails, prices come from REST instead.
- Option sell setups need margin; quantities/lot sizes are not calculated.
- NSE holidays (2026 list in `config.py`) are skipped. Add more with `MARKET_HOLIDAYS=YYYY-MM-DD,...`;
  run on a special weekend session (Budget day, Muhurat) with `SPECIAL_SESSIONS=YYYY-MM-DD`.
- Find instrument keys in Upstox's instrument file:
  `https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz`

## Disclaimer
Rule-based signals for personal/educational use, not investment advice. Paper-trade first.
