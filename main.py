"""Session-tilt bot for make.fun stocks-race-24h-20261202-0400.

Long-only bot trading the four tokenized stocks (NVDAX, QQQX, SPYX, TSLAX)
on 1-minute bars, $1,000 paper capital. Speaks agent-fun/bars-replay/v1
on stdin/stdout via the vendored SDK shim (standard library only).

What the dev window (1-2 Dec 2026, 1,440 one-minute bars) actually shows,
measured offline against the kit's own fill model (next-bar open, 10 bps
fee, 5 bps slippage, constant-product impact on the open depth):

- One-minute trend signals are noise here. An SMA cross-up trend
  follower (fast 10 over slow 60, the pattern that won the BTC race)
  loses about $36 on this window: 104 trades at ~42 bps a round trip
  cost more than the few multi-hour trends pay. RSI mean reversion is
  far worse (about -$95). Momentum rotation alone also loses.
- Buy-and-hold gains a little on every symbol (+21 to +133 bps), but
  the gains are not spread evenly through the day. Split by UTC hour,
  the 21:00-04:00 leg falls on ALL FOUR symbols at once (average
  -100.6 bps), while 04:00-21:00 rises on average (+44.7 bps before
  the US open, +59.3 bps in the regular session). The pools trade with
  no market behind them overnight, and on this window they bled every
  night.
- So the bot is long only while the market is awake and flat while it
  sleeps: it holds the four stocks through 04:00-21:00 UTC and sells
  everything before 21:00 UTC. That alone nets about +$12 on the dev
  window with 8 trades.

The extra trades the race bar asks for (at least 20, or the entry ranks
below every entry that meets it) come from a small momentum tilt, not
from churning the core: every 45 bars during long hours the bot moves
one $25 slice from the worst trailing-60-bar performer to the best one,
only when the gap between them is at least 10 bps. A $25 slice costs
about $0.08 a round trip, so the tilt adds trade count almost for
free while the $950 core carries the return.

Deterministic: every decision is a pure function of the bars seen so
far plus each batch's own bar time (the protocol's t, never the wall
clock). No randomness, no network, no files outside the repository.
"""

import datetime
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOLS = ("NVDAX", "QQQX", "SPYX", "TSLAX")
# Long while the market is awake (UTC); flat overnight.
LONG_START_HOUR = 4.0
LONG_END_HOUR = 21.0
# Core holding per symbol, in quote units (USDC, 6 decimals). Four of
# these leave a $50 cash reserve that funds the tilt buys, because a
# sell's proceeds never fund a buy of the same reply.
CORE_EACH = 237_500_000
RESERVE = 50_000_000
# One tilt slice, in quote units.
SLICE = 25_000_000
MIN_NOTIONAL = 1_000_000  # $1, the harness's minimum
# Tilt every this many bars, ranked on the trailing this many closes.
REBAL_EVERY = 45
LOOKBACK = 60
# Only tilt when the best beats the worst by at least this much (bps).
GAP_BPS = 10
MAX_SLIPPAGE_BPS = 200


def _utc_hour(ms):
    """UTC hour (with minutes as a fraction) of a bar timestamp in ms."""
    dt = datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc)
    return dt.hour + dt.minute / 60.0


def _is_long(ms):
    h = _utc_hour(ms)
    return LONG_START_HOUR <= h < LONG_END_HOUR


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.closes = {s: [] for s in SYMBOLS}
        self.bars_seen = 0  # scored batches answered (warm-up excluded)

    def _trailing_return(self, symbol):
        cl = self.closes[symbol]
        return (cl[-1] - cl[-1 - LOOKBACK]) / cl[-1 - LOOKBACK]

    def _qty_for_value(self, state, symbol, quote_units):
        """Token qty worth about quote_units at the symbol's latest close."""
        sym = state.symbols[symbol]
        price = state.close(symbol)
        if price is None or price <= 0:
            return 0
        return (quote_units * 10 ** (int(sym["qty_scale"]) + int(sym["price_scale"]))
                // (price * 10 ** int(state.hello["capital"]["quote_scale"])))

    def on_batch(self, state, batch):
        if state.warming_up:
            return []
        self.bars_seen += 1
        for s in SYMBOLS:
            c = state.close(s)
            if c is not None:
                self.closes[s].append(c)

        t = batch["t"]
        long_now = _is_long(t)
        long_next = _is_long(t + 60_000)
        orders = []
        spent = 0  # quote units of buys already decided in this reply

        def cash_left():
            return state.cash - spent

        if long_now and not long_next:
            # Night is coming: sell everything, in symbol order.
            for s in SYMBOLS:
                held = state.positions.get(s)
                if held is not None and held.qty > 0:
                    orders.append({"side": "sell", "symbol": s,
                                   "qty": held.qty,
                                   "max_slippage_bps": MAX_SLIPPAGE_BPS})
            return orders

        if not long_now:
            return []

        # Long hours: (re)build the four-symbol core, keeping the reserve.
        for s in SYMBOLS:
            if s not in state.positions:
                room = cash_left() - RESERVE
                if room < MIN_NOTIONAL:
                    continue
                size = min(CORE_EACH, room, state.weight_room(s))
                if size >= MIN_NOTIONAL:
                    orders.append({"side": "buy", "symbol": s,
                                   "notional_quote_units": size,
                                   "max_slippage_bps": MAX_SLIPPAGE_BPS})
                    spent += size

        # Momentum tilt: one small slice from the worst to the best
        # trailing-60 performer, every REBAL_EVERY bars.
        if self.bars_seen % REBAL_EVERY == 0 and len(self.closes[SYMBOLS[0]]) > LOOKBACK:
            rets = {s: self._trailing_return(s) for s in SYMBOLS}
            best = max(SYMBOLS, key=lambda s: rets[s])
            worst = min(SYMBOLS, key=lambda s: rets[s])
            gap_bps = (rets[best] - rets[worst]) * 10000
            if best != worst and gap_bps >= GAP_BPS:
                held_worst = state.positions.get(worst)
                if held_worst is not None and held_worst.qty > 0:
                    worst_value = state.value(worst, held_worst.qty)
                    if worst_value > SLICE + MIN_NOTIONAL:
                        # The tilt is atomic: only sell the slice when the
                        # offsetting buy can be placed too (cash and the
                        # 50% weight cap both allow it). Otherwise a lone
                        # sell would strand cash and shrink exposure for
                        # no reason — e.g. when the best symbol is already
                        # at its weight cap.
                        buy_size = min(SLICE, cash_left(), state.weight_room(best))
                        if buy_size >= MIN_NOTIONAL:
                            sell_qty = self._qty_for_value(state, worst, SLICE)
                            if 0 < sell_qty < held_worst.qty:
                                orders.append({"side": "sell", "symbol": worst,
                                               "qty": sell_qty,
                                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                                orders.append({"side": "buy", "symbol": best,
                                               "notional_quote_units": buy_size,
                                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                                spent += buy_size
        return orders


def main():
    bot = None

    def on_batch(state, batch):
        return bot.on_batch(state, batch)

    def on_hello(state):
        nonlocal bot
        bot = Bot(state.hello)

    makefun_bars.run(on_batch, on_hello=on_hello)


if __name__ == "__main__":
    main()
