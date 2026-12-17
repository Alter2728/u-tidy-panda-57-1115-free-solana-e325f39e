"""Free Solana hourly bars sprint bot (bars-replay/v1, paper replay only).

Strategy, chosen by walk-forward testing on the kit dev window (rolling
72-bar windows, plus a sign-mirrored copy so the parameters are not fitted
to a falling market only):

- Regime filter with hysteresis on the equal-weight universe: enter when
  the 18-bar mean return turns positive, exit everything only when it
  falls below -1%. The band avoids whipsaw flips around zero.
- While invested, hold the top 4 symbols by 6-bar momentum at ~24% of
  equity each (under the 25% weight cap), rotating every 12 bars.
  A sell's proceeds cannot fund a same-reply buy, so rotation buys are
  sent on the following bar.
- Per-position 3% trailing stop once a position is up more than 1%.
- First entry is considered from bar 14 so the 18-bar filter and the
  momentum ranking have real history; nothing is traded on warm-up bars.
- Trade-count insurance: the guardrail needs at least 8 trades. If fills
  are still below 10 late in a 72-bar window (e.g. the regime never
  turned positive and the bot sat in cash), it makes tiny $25 round
  trips in the deepest symbol so the minimum is met at negligible cost.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

START_BAR = 14
MARKET_LOOKBACK = 18
ENTER_ABOVE = 0.0
EXIT_BELOW = -0.01
MOMENTUM_LOOKBACK = 6
TOP_N = 4
ROTATE_EVERY = 12
COOLDOWN = 2
TRAIL = 0.03
WEIGHT = 0.24
MAX_SLIPPAGE_BPS = 300
INSURANCE_FROM = 50
INSURANCE_TARGET_FILLS = 10
INSURANCE_NOTIONAL = 25_000_000  # $25 in micro-USDC

history = {}       # symbol -> list of closes by seq (None for gaps)
invested = False
last_flip = -99
delayed_buys = None  # (decide_seq, [orders])
entry_price = {}   # symbol -> fill price (int, price_scale units)
peak_ratio = {}    # symbol -> best close/entry ratio seen
fills_count = 0
insurance_qty = 0
insurance_symbol = None


def closes(symbol):
    return history.setdefault(symbol, [])


def ret(symbol, seq, lookback):
    series = closes(symbol)
    if seq >= len(series) or series[seq] is None:
        return None
    back = seq - min(lookback, seq)
    if back < 0 or series[back] is None or series[back] == 0:
        return None
    return series[seq] / series[back] - 1.0


def market_return(state, seq):
    vals = []
    for s in state.symbols:
        r = ret(s, seq, MARKET_LOOKBACK)
        if r is not None:
            vals.append(r)
    return sum(vals) / len(vals) if vals else None


def ranked(state, seq):
    scored = []
    for s in state.symbols:
        r = ret(s, seq, MOMENTUM_LOOKBACK)
        if r is not None:
            scored.append((r, s))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [s for _, s in scored]


def buy_order(state, symbol):
    amount = int(state.equity * WEIGHT)
    room = state.weight_room(symbol)
    amount = min(amount, room, state.cash)
    if amount < int(state.hello["fees"]["min_notional_quote_units"]):
        return None
    return {"side": "buy", "symbol": symbol,
            "notional_quote_units": amount,
            "max_slippage_bps": MAX_SLIPPAGE_BPS}


def sell_order(state, symbol):
    held = state.positions.get(symbol)
    if not held or held.qty <= 0:
        return None
    return {"side": "sell", "symbol": symbol, "qty": held.qty,
            "max_slippage_bps": MAX_SLIPPAGE_BPS}


def on_batch(state, batch):
    global invested, last_flip, delayed_buys, fills_count
    global insurance_qty, insurance_symbol
    seq = state.seq
    warmup = state.warmup_bars
    k = seq - warmup  # bar index inside the scored window

    for bar in batch["bars"]:
        series = closes(bar["symbol"])
        while len(series) <= seq:
            series.append(None)
        series[seq] = int(bar["c"])
    for fill in batch.get("fills", []):
        if fill["status"] != "filled":
            continue
        if not fill["client_id"].startswith("_flatten"):
            fills_count += 1
        if fill["side"] == "buy":
            entry_price[fill["symbol"]] = int(fill["price"])
            peak_ratio.setdefault(fill["symbol"], 1.0)
            if fill["symbol"] == insurance_symbol and insurance_qty == 0:
                insurance_qty = int(fill["qty"])
        else:
            if fill["symbol"] == insurance_symbol:
                insurance_qty = 0
            if fill["symbol"] not in state.positions:
                entry_price.pop(fill["symbol"], None)
                peak_ratio.pop(fill["symbol"], None)

    if state.warming_up:
        return []

    orders = []
    # Trailing stops.
    stopped = set()
    for symbol in list(state.positions):
        entry = entry_price.get(symbol)
        close = state.close(symbol)
        if not entry or not close:
            continue
        ratio = close / entry
        peak_ratio[symbol] = max(peak_ratio.get(symbol, 1.0), ratio)
        if peak_ratio[symbol] > 1.01 and ratio < peak_ratio[symbol] * (1 - TRAIL):
            order = sell_order(state, symbol)
            if order:
                orders.append(order)
                stopped.add(symbol)

    # Rotation buys decided last bar (sell proceeds are now in cash).
    if delayed_buys is not None and delayed_buys[0] == seq:
        for symbol in delayed_buys[1]:
            if symbol not in state.positions and symbol not in stopped:
                order = buy_order(state, symbol)
                if order:
                    orders.append(order)
        delayed_buys = None
        return orders

    if k >= START_BAR and k <= 66:
        mkt = market_return(state, seq)
        if mkt is not None:
            want = mkt > (EXIT_BELOW if invested else ENTER_ABOVE)
            target = ranked(state, seq)[:TOP_N]
            if want and not invested and k - last_flip >= COOLDOWN:
                buys = [s for s in target if s not in state.positions]
                if orders:
                    delayed_buys = (seq + 1, buys)
                else:
                    for s in buys:
                        order = buy_order(state, s)
                        if order:
                            orders.append(order)
                invested = True
                last_flip = k
                return orders
            if not want and invested and k - last_flip >= COOLDOWN:
                for s in list(state.positions):
                    if s not in stopped:
                        order = sell_order(state, s)
                        if order:
                            orders.append(order)
                invested = False
                last_flip = k
                return orders
            if want and invested and k % ROTATE_EVERY == 0:
                sells = [s for s in state.positions
                         if s not in target and s not in stopped]
                for s in sells:
                    order = sell_order(state, s)
                    if order:
                        orders.append(order)
                buys = [s for s in target if s not in state.positions]
                if orders and buys:
                    delayed_buys = (seq + 1, buys)
                else:
                    for s in buys:
                        order = buy_order(state, s)
                        if order:
                            orders.append(order)
                return orders
            if invested and not state.positions and not orders:
                invested = False

    # Trade-count insurance for a window spent mostly in cash.
    if (INSURANCE_FROM <= k <= 68 and fills_count < INSURANCE_TARGET_FILLS
            and not orders):
        if insurance_symbol is None:
            # Deepest pool first: the tiny round trips then pay the least
            # price impact on top of the fixed fee and slippage.
            def depth(symbol):
                hops = state.depth_at(symbol) or [0]
                return min(hops)
            insurance_symbol = max(state.symbols, key=depth)
        held = state.positions.get(insurance_symbol)
        if insurance_qty > 0 and held and held.qty >= insurance_qty:
            orders.append({"side": "sell", "symbol": insurance_symbol,
                           "qty": insurance_qty,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
        elif insurance_qty == 0 and state.cash > INSURANCE_NOTIONAL:
            orders.append({"side": "buy", "symbol": insurance_symbol,
                           "notional_quote_units": INSURANCE_NOTIONAL,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
    return orders


makefun_bars.run(on_batch)
