"""Reserve-crossing paper trader for the pump.fun 6H replay.

What the dev window taught (and what this bot encodes):
  * Buying "strong recent flow" at any moment buys tops: by the time flow
    looks broad and obvious, the move is usually over.
  * The first upward crossing of a real-reserve threshold is different,
    but only if we do not chase it: if reserve has already run far past
    the threshold by the time we can act (bundled launches), the entry
    price is gone and the trade is skipped.
  * Sizing is asymmetric on purpose. The 12 SOL crossing is a small
    ticket (0.02 SOL): frequent enough to clear the 20-round-trip
    guardrail inside 6 hours, cheap when it fails. The 45 SOL crossing
    -- a coin deep on the graduation path -- gets the real stake, where
    forward returns are convex, so exits let winners run (wide
    take-profit / trailing stop) while cutting failures at a fixed stop.
  * Very broad retail buying (many distinct small buyers in a few minutes)
    marked tops, not strength, so entries require concentrated flow:
    buy-dominated recent volume without a crowd of distinct buyers.

Mechanics: tiered entries on first crossings only (never chase a coin that
already crossed and fell back), stake capped by the harness 1%-of-reserve
order cap with a safety margin for the 2-slot latency, at most 5 coins,
mechanical exits. No clock, no randomness, no network: identical batches
produce identical orders, as the double-execution check requires.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- entry: first upward reserve crossings, tiered stake ---------------------
TIERS = ((12 * SOL, 2 * SOL // 100),       # (reserve threshold, max stake)
         (45 * SOL, 50 * SOL // 100))
CAP_FRACTION = 0.90          # stay under the 1% cap: reserve can dip in 2 slots
MIN_STAKE = 2 * SOL // 100   # 0.02 SOL (guardrail round trip is 0.01)
MAX_AGE_SLOTS = 30_000       # ~3.3 h; a slow grind to the threshold is not a launch
WINDOW = 600                 # recent-flow window, slots (~4 min)
MIN_BUY_SHARE = 0.60         # buy share of recent volume
MAX_RECENT_BUYERS = 24       # crowd = top; concentrated flow continues
MAX_OVERSHOOT = 1.15          # reserve already >1.15x threshold: we missed it, don't chase
BUY_SLIPPAGE_BPS = 3_000

# --- exit --------------------------------------------------------------------
TAKE_PROFIT = 0.80           # sell half here; convexity pays for the losers
TP_FRACTION = 0.5
TRAIL_ARM = 0.50
TRAIL_DROP = 0.25
STOP_LOSS = -0.30
RESERVE_DROP = 0.45          # real reserve down 45% from its peak: path broken
QUIET_SLOTS = 750          # no trades ~5 min while held: leave
TIME_STOP = 3_000            # ~20 min: leave unless winning
MAX_HOLD = 6_000            # ~40 min hard cap
SELL_SLIPPAGE_BPS = 10_000   # exits must fill


class Coin:
    __slots__ = ("created", "flow", "last_trade", "prev_reserve", "tiers_done",
                 "entry_slot", "peak_price", "peak_reserve", "tp_done",
                 "exit_sent", "closed")

    def __init__(self, created):
        self.created = created
        self.flow = deque()          # (slot, is_buy, quote_lamports, user)
        self.last_trade = created or 0
        self.prev_reserve = 0
        self.tiers_done = 0          # how many tier thresholds already crossed
        self.entry_slot = 0
        self.peak_price = 0.0
        self.peak_reserve = 0
        self.tp_done = False
        self.exit_sent = False
        self.closed = False          # fully exited once: never re-enter


coins = {}


def price_of(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def flow_ok(coin, slot):
    while coin.flow and coin.flow[0][0] < slot - WINDOW:
        coin.flow.popleft()
    buy_vol = sell_vol = 0
    buyers = set()
    for _, is_buy, quote, user in coin.flow:
        if is_buy:
            buy_vol += quote
            buyers.add(user)
        else:
            sell_vol += quote
    if buy_vol + sell_vol <= 0:
        return False
    if buy_vol / (buy_vol + sell_vol) < MIN_BUY_SHARE:
        return False
    return len(buyers) <= MAX_RECENT_BUYERS


def exit_orders(state, slot, budget):
    orders = []
    for mint in sorted(state.positions):
        if len(orders) >= budget:
            break
        coin = coins.get(mint)
        curve = state.curves.get(mint)
        if coin is None or curve is None or coin.exit_sent or coin.closed:
            continue
        if any(p.order["mint"] == mint for p in state.pending.values()):
            continue
        price = price_of(curve)
        holding = state.positions[mint]
        if price <= 0 or holding.token_amount <= 0 or holding.cost_lamports <= 0:
            continue
        avg_cost = holding.cost_lamports / holding.token_amount
        pnl = price / avg_cost - 1.0
        coin.peak_price = max(coin.peak_price, price)
        coin.peak_reserve = max(coin.peak_reserve, curve.real_quote_reserves)
        held = slot - coin.entry_slot
        sell_all = (
            pnl <= STOP_LOSS
            or (coin.peak_price >= avg_cost * (1 + TRAIL_ARM)
                and price <= coin.peak_price * (1 - TRAIL_DROP))
            or (coin.peak_reserve > 0
                and curve.real_quote_reserves <= coin.peak_reserve * (1 - RESERVE_DROP))
            or slot - coin.last_trade >= QUIET_SLOTS
            or held >= MAX_HOLD
            or (held >= TIME_STOP and pnl < 0.0)
        )
        if sell_all:
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": holding.token_amount,
                           "max_slippage_bps": SELL_SLIPPAGE_BPS})
            coin.exit_sent = True
            coin.closed = True
        elif pnl >= TAKE_PROFIT and not coin.tp_done:
            part = int(holding.token_amount * TP_FRACTION)
            if part > 0:
                orders.append({"side": "sell", "mint": mint, "token_amount": part,
                               "max_slippage_bps": SELL_SLIPPAGE_BPS})
                coin.tp_done = True
    return orders


def on_batch(state, batch):
    slot = batch["slot"]
    touched = []
    for e in batch["events"]:
        mint = e["mint"]
        coin = coins.get(mint)
        if coin is None:
            coin = coins[mint] = Coin(e["slot"] if e["event"] == "CreateEvent" else None)
        if e["event"] == "CreateEvent":
            if coin.created is None:
                coin.created = e["slot"]
        elif e["event"] == "TradeEvent":
            coin.last_trade = e["slot"]
            coin.flow.append((e["slot"], bool(e["is_buy"]),
                              int(e["quote_amount"]), e["user"]))
            touched.append(mint)

    caps = state.hello["caps"]
    orders = exit_orders(state, slot, caps["max_orders_per_batch"])
    slots_free = caps["max_open_positions"] - state.committed_position_count()
    free = state.free_cash_lamports()
    tx = state.tx_fee_lamports()

    # Candidate tier crossings among coins touched this batch. A threshold
    # counts as crossed the first time reserve reaches it, whether or not
    # we buy: falling back and crossing again is not a fresh signal.
    candidates = []
    seen = set()
    for mint in touched:
        if mint in seen:
            continue
        seen.add(mint)
        coin = coins[mint]
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        reserve = curve.real_quote_reserves
        old_tiers = coin.tiers_done
        # consume every threshold this reserve level has passed
        while coin.tiers_done < len(TIERS) and reserve >= TIERS[coin.tiers_done][0]:
            coin.tiers_done += 1
        coin.prev_reserve = reserve
        if coin.tiers_done == old_tiers or coin.closed or coin.exit_sent:
            continue
        # Highest threshold crossed this batch is the signal; if reserve has
        # already run far past it (bundled launch), the entry price is gone.
        tier = coin.tiers_done - 1
        if reserve > TIERS[tier][0] * MAX_OVERSHOOT:
            continue
        if coin.created is None or slot - coin.created > MAX_AGE_SLOTS:
            continue
        held = mint in state.positions
        pending_buy = any(p.order["mint"] == mint and p.order["side"] == "buy"
                          for p in state.pending.values())
        if not held and not pending_buy and slots_free <= 0:
            continue
        if not flow_ok(coin, slot):
            continue
        stake = min(int(state.max_buy_lamports(mint) * CAP_FRACTION), TIERS[tier][1])
        if stake < MIN_STAKE or free < stake + tx:
            continue
        # Higher tiers first: they are the stronger graduation signal.
        candidates.append((-tier, mint, stake, held or pending_buy))

    candidates.sort()
    for _, mint, stake, already in candidates:
        if len(orders) >= caps["max_orders_per_batch"]:
            break
        if not already and slots_free <= 0:
            continue
        if free < stake + tx:
            continue
        orders.append({"side": "buy", "mint": mint, "quote_lamports": stake,
                       "max_slippage_bps": BUY_SLIPPAGE_BPS})
        coin = coins[mint]
        if not already:
            coin.entry_slot = slot
            coin.peak_price = price_of(state.curves[mint])
            coin.peak_reserve = state.curves[mint].real_quote_reserves
            coin.tp_done = False
            slots_free -= 1
        free -= stake + tx
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
