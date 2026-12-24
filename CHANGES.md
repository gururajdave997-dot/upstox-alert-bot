# Update – 23 Dec 2026 (V3): signal score, market condition, more setups, performance, dashboard

Everything still runs free on GitHub Actions. Alerts only, no orders. Fixed exits kept
(no Target 1 / Target 2 partial booking).

## New
- **Signal score 0–100** (`score.py`): Trend 20, Volume 15, Momentum 15, Market 15,
  Support/Resistance 15, Risk:Reward 10, History 10. A+ 85+, A 75–84 (alerts), watchlist 65–74
  (short note, not tracked), rejected below 65. Score shown on every alert with its parts.
- **Market condition** (`market.py`): BULLISH / BEARISH / SIDEWAYS / VOLATILE from NIFTY daily
  trend + ADX, NIFTY 5-min trend and India VIX. Preferred strategies score higher; volatile
  market halves position size (or blocks: `VOLATILE_MODE=BLOCK`). `/market`.
- **New setups**: swing BREAKOUT55 and ACCUM (volume accumulation); intraday PDHL
  (previous-day high/low breakout), SWEEP (liquidity sweep), MOMENTUM (continuation), and
  Supertrend (10,3) confirmation on intraday trend setups.
- **Risk**: swing needs 1:2 (`MIN_RR_SWING`), others 1:1.5; total open risk cap (6%) and
  correlated-trade limits by NSE industry (2.5% / max 2 trades per sector). `/risk`.
- **Performance learning** (`perf.py`): win rate, average win/loss, profit factor, max drawdown,
  avg R by strategy, market condition, score band and hour. `/performance`. The bot's own
  strategy win ratio feeds the score's History part after 10+ closed trades.
- **Telegram**: `/signals`, `/top5`, `/swing`, `/intraday`, `/options`, `/market`, `/risk`,
  `/performance`, `/pause`, `/resume`, `/settings`, `/set KEY VALUE`, `/setreset`, `/start`.
- **Free dashboard** on GitHub Pages (`docs/dashboard.html`, data pushed hourly). Off by default.

## Not included (needs a paid server or months of data)
PostgreSQL, Streamlit, XGBoost / machine-learning models, Target 1 / Target 2.

# Update – 23 Dec 2026: sizing, risk limits, win ratio, NSE news, new swing setups, fixed exits

Ideas taken from the "day-trader-skill" pack (US market) and rebuilt for NSE / Upstox inside
this bot. Still alerts only: no orders are placed. GitHub Actions workflow, Secrets, daily
login and state cache are unchanged.

## New
- **Position sizing** (`sizing.py`): every alert shows Qty / Lots from `CAPITAL` and max loss
  per trade (`RISK_PER_TRADE_PCT` or `MAX_LOSS_PER_TRADE`), capped by position value.
  Setups where even 1 share / 1 lot breaks your limits are skipped.
- **Risk limits** (`risk.py`): minimum reward:risk (`MIN_RR`), and for intraday-type alerts
  a daily alert cap, a stop-loss-hits cap and a daily loss limit (estimated from tracked trades).
- **Win ratio** (`backtest.py`): the same setup is replayed on the stock's own history
  (swing: ~1 year daily; intraday: last `WIN_INTRADAY_DAYS` of 5-min bars; option swing: index
  daily). Won = closed in profit (target, or in profit at time exit / square-off); lost = SL or
  closed in loss. Shown on the alert; setups below `MIN_WIN_RATE` are blocked. Option intraday
  buys and spreads use live OI and show "n/a".
- **Live win ratio**: `/winratio` shows the bot's own win ratio on closed alert trades
  (last 30 days); intraday square-offs are now priced so they count too.
- **NSE news** (`news.py`): 08:00 digest of results / board meetings for the watchlist, warning
  line on alerts, latest announcement in the last 24 h, swing buys skipped into results.
  Best effort: NSE may block GitHub servers; the bot then says "news n/a".
- **Swing scanner**: three more setups – FLAG, RECLAIM, BOUNCE (long only).
- Commands: `/skipped` (blocked setups and why), `/news`, `/winratio`. `/status` shows today's risk numbers.

## Changed
- **Fixed exits by default** (`TRAILING_SL=false`): no SL-to-cost, no trailing, full exit at the
  target. Paper trading follows the same rule. Set `TRAILING_SL=true` for the old behaviour.
- Workflow starts at **08:00 IST** (was 07:00).
- Swing scan message counts alerts actually sent.

## Removed
- Leftover copy `upstox-alert-bot-main.zip` inside the repo.

# Update – 9 Nov 2026: scalping removed, intraday / swing / options strengthened

## Removed
- Scalping (1-min) module, its settings (`ENABLE_SCALP`, `SCALP_*`) and paper-trade type.
  The live feed now only caches prices for faster exits (`ENABLE_LIVE_FEED`, lighter `ltpc` mode).
  An old `ENABLE_SCALP` line in BOT_SETTINGS is simply ignored.

## Intraday (stocks, 5-min)
- Three setups instead of one: ORB (15-min opening range breakout, first fresh close, till 11:30,
  range ≤ 1.2%), PULLBACK (trend resumes after a dip to EMA21/VWAP), CROSS (EMA 9/21, as before).
- New filters: ADX ≥ 18 (no chop), 15-min trend must agree, RSI not stretched (≤ 72 / ≥ 28),
  relative strength vs NIFTY today, max 2 alerts per stock per day.
- Alerts now show the setup, reason, ADX, RSI and RS.

## Swing (stocks, daily)
- New PULLBACK setup: uptrend, dip to 20 EMA within 3 days with RSI cooling to 38–62, then a
  close above yesterday's high. Stop under the 5-day low, kept between 1 and 2.5 ATR.
- Relative strength filter: stock must beat NIFTY over 63 days (buy leaders, not laggards).
- Alert shows distance from 52-week high. F&O stocks get a monthly CE alternative (delta 0.50–0.70).

## Options intraday buy
- Index 5-min ADX ≥ 18 required, entries 09:45–14:00 only (theta), skips if an OI wall is
  within 0.25% ahead.
- SL/target come from the index's own swing stop mapped through delta (12–25% of premium, 1:2)
  instead of a flat 25% / 40%.

## Options swing (new, positional)
- NIFTY/BANKNIFTY daily trend + 20-day breakout or 20 EMA pullback, ADX ≥ 18 → buy a slightly
  ITM option (delta 0.50–0.70) in the first expiry ≥ 7 days away. SL 20–40% of premium, 1:2,
  exit after 5 days. Tracked with exit alerts and paper-traded as OPT_SWING.
- Command: `/closeall OPT_SWING`.
