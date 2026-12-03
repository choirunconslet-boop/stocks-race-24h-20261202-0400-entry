[![make.fun](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/choirunconslet-boop/stocks-race-24h-20261202-0400-entry/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/choirunconslet-boop/stocks-race-24h-20261202-0400-entry/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400)

# stocks-race-24h-20261202-0400-entry

Long-only session-tilt bot for the make.fun competition
[Race a tokenized stock trading bot live for 24 hours](https://make.fun/bounty/stocks-race-24h-20261202-0400)
($100, 24-hour live race, $1,000 paper capital, 1-minute bars of NVDAX,
QQQX, SPYX and TSLAX, 1-bar fill latency).

## Strategy

What the dev window (1–2 Dec 2026, 1,440 one-minute bars) actually shows,
measured offline against the kit's own fill model (next-bar open, 10 bps
fee, 5 bps slippage, constant-product impact on the open depth):

- One-minute trend signals are noise here. An SMA cross-up trend
  follower (fast 10 over slow 60, the pattern that won the BTC race)
  loses about $36 on this window: 104 trades at ~42 bps a round trip
  cost more than the few multi-hour trends pay. RSI mean reversion is
  far worse (about −$95). Momentum rotation alone also loses.
- Buy-and-hold gains a little on every symbol (+21 to +133 bps), but
  the gains are not spread evenly through the day. Split by UTC hour,
  the 21:00–04:00 leg falls on ALL FOUR symbols at once (average
  −100.6 bps), while 04:00–21:00 rises on average (+44.7 bps before
  the US open, +59.3 bps in the regular session). The pools trade with
  no market behind them overnight, and on this window they bled every
  night.
- So the bot is long only while the market is awake and flat while it
  sleeps: it holds the four stocks through 04:00–21:00 UTC and sells
  everything before 21:00 UTC. That alone nets about +$12 on the dev
  window with 8 trades.
- The extra trades the race bar asks for (at least 20, or the entry
  ranks below every entry that meets it) come from a small momentum
  tilt, not from churning the core: every 45 bars during long hours
  the bot moves one $25 slice from the worst trailing-60-bar performer
  to the best one, only when the gap between them is at least 10 bps.
  A $25 slice costs about $0.08 a round trip, so the tilt adds trade
  count almost for free while the $950 core carries the return. The
  tilt is atomic: the slice is sold only when the offsetting buy is
  placeable (cash and the 50% weight cap both allow it).

Deterministic: every decision is a pure function of the bars seen so
far plus each batch's own bar time (the protocol's `t`, never the wall
clock). No randomness, no network, no files outside the repository.

## Local result (dev window, kit grade-local, process driver)

- Net PnL **+10.336019 USDC** (+1.03%), 90% bootstrap interval
  +3.56 to +17.11 USDC, 48 trades over 4 symbols, win rate 1.000,
  max drawdown 1.00%, exposure 0.67.
- Fees 2.911805 USDC; at 2x fees net PnL still +7.412272 USDC.
- Guardrails met (trades, symbols, drawdown). Two executions
  reproduced byte for byte (`action_log_sha256`
  `6b6ce8212d149293d2c0d6cc60f60aa880e8dfa049c0e4cd4fc27163d503992a`).
- 4 rejected orders: the 4 core rebuys decided on the window's final
  batch (04:00 UTC), refused `after_end` — they cost nothing.

## Run

Python 3.13, standard library only, plus the kit's `makefun_bars.py`
SDK shim vendored under `vendor/` (excluded from authorship counts
by the kit's own rule). The bot speaks `agent-fun/bars-replay/v1` on
stdin/stdout. See the kit's `RULES.txt` for the protocol.
