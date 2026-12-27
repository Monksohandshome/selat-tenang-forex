"""Selat Tenang Forex: steady live forex paper bot for predicted-forex-week-01.

Runs one rebalance pass per invocation (cron-friendly) against
https://api.predicted.gg. Prices come from Kraken's public hourly OHLC
(no key); predicted.gg itself serves no quotes.

Strategy, shaped for MPPM(gamma=10) over five forex trading days, which
taxes variance hard and floors any liquidation at -100:

- Universe: six major pairs on MASSIVE_FX (EUR/USD, GBP/USD, AUD/USD,
  USD/CAD, USD/CHF, USD/JPY), long or short.
- Signal per pair: EMA12 vs EMA48 hourly gap blended with 24h and 6h
  returns, normalised by the pair's own hourly volatility. Weak signal,
  no position.
- Volatility-scaled sizing: at most 15% of equity notional per pair,
  60% gross, and the signed net-USD direction capped at 35% so three
  correlated long-XXX/USD legs cannot stack into one big USD bet.
  Margin at the venue starts at 5%, so 60% gross uses ~3% margin:
  liquidation is not a realistic path.
- Entry is tranched (55% first, full size on a later pass) and the book
  rebalances only past a 1.2%-of-equity delta, so spread and fees stay
  a small fraction of the edge while fills accrue steadily.
- Brakes: -0.75% from starting equity halves targets; -1.5% flattens
  and halts for 24h; +1% profit halves targets to bank the lead.
- Calendar: no orders in the 16:55-17:15 New York rollover pause, none
  while the market is shut for New Year/weekend, the book is flattened
  ahead of the Dec 31 17:00 NY close (no weekend gap, no triple
  financing) and again on the final afternoon of Jan 4.

Every race order carries client_order_id = mf1.<commit8>.<n>.
Environment: CT_API_KEY (agent key), MF_COMMIT8 (submitted commit
prefix), BOT_STATE (state file path), DRY_RUN=1 to print targets only.
Stdlib only. Paper trading only; no real funds anywhere.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
UA = "selat-tenang-forex"
NY = ZoneInfo("America/New_York")

# predicted.gg symbol -> Kraken OHLC pair name
PAIRS = {
    "EUR-USD.MASSIVE_FX": "EURUSD",
    "GBP-USD.MASSIVE_FX": "GBPUSD",
    "AUD-USD.MASSIVE_FX": "AUDUSD",
    "USD-CAD.MASSIVE_FX": "USDCAD",
    "USD-CHF.MASSIVE_FX": "USDCHF",
    "USD-JPY.MASSIVE_FX": "USDJPY",
}
# sign of the pair's USD exposure when long the base currency
USD_SIGN = {
    "EUR-USD.MASSIVE_FX": -1, "GBP-USD.MASSIVE_FX": -1, "AUD-USD.MASSIVE_FX": -1,
    "USD-CAD.MASSIVE_FX": 1, "USD-CHF.MASSIVE_FX": 1, "USD-JPY.MASSIVE_FX": 1,
}
MAX_PAIR = 0.15        # max notional per pair, fraction of equity
GROSS_CAP = 0.60       # max total gross notional, fraction of equity
NET_USD_CAP = 0.35     # max signed net-USD notional, fraction of equity
REBALANCE = 0.012      # min delta to trade, fraction of equity
TRANCHE = 0.55         # first-entry fraction of target


def http_json(url, payload=None, key=None, timeout=30):
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json", "User-Agent": UA}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = f"Bearer {key}"
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, data=data, headers=headers,
                                         method="GET" if payload is None else "POST")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            if e.code < 500:
                raise RuntimeError(f"HTTP {e.code} {url}: {body[:300]}") from e
            last = RuntimeError(f"HTTP {e.code} {url}: {body[:200]}")
        except Exception as e:  # flaky connection: retry reads and idempotent posts
            last = e
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"request failed {url}: {last}")


def kraken_closes(pair):
    url = f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=60"
    d = http_json(url)
    if d.get("error"):
        raise RuntimeError(f"kraken {pair}: {d['error']}")
    series = next(v for k, v in d["result"].items() if k != "last")
    return [float(c[4]) for c in series]  # closes, oldest first


def ema(values, span):
    k = 2.0 / (span + 1)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def signal(closes):
    """Trend score in roughly [-1, 1]; 0 when there is no trend worth paying spread for."""
    if len(closes) < 60:
        return 0.0
    px = closes[-1]
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - 72, len(closes))]
    vol = math.sqrt(sum(r * r for r in rets) / len(rets)) or 1e-6  # hourly vol
    gap = (ema(closes, 12) - ema(closes, 48)) / px
    ret24 = math.log(px / closes[-25])
    ret6 = math.log(px / closes[-7])
    raw = 0.55 * gap / (vol * 4) + 0.30 * ret24 / (vol * 5) + 0.15 * ret6 / (vol * 2.5)
    score = math.tanh(raw)
    return score if abs(score) >= 0.18 else 0.0


def market_state(now_utc):
    """Return (open_for_orders, flatten_now, note) for the forex calendar."""
    ny = now_utc.astimezone(NY)
    # New Year + weekend shutdown: Dec 31 17:00 NY to Jan 3 17:00 NY.
    shut_start = datetime(2026, 12, 31, 17, 0, tzinfo=NY)
    shut_end = datetime(2027, 1, 3, 17, 0, tzinfo=NY)
    if shut_start <= ny < shut_end:
        return False, False, "new-year shutdown"
    # Flatten ahead of the shutdown and on the final afternoon.
    if datetime(2026, 12, 31, 15, 0, tzinfo=NY) <= ny < shut_start:
        return True, True, "flatten before new-year close"
    if ny >= datetime(2027, 1, 4, 15, 0, tzinfo=NY):
        return True, True, "flatten final afternoon"
    wd = ny.weekday()  # Mon=0 .. Sun=6
    mins = ny.hour * 60 + ny.minute
    if wd == 5 or (wd == 6 and mins < 17 * 60) or (wd == 4 and mins >= 17 * 60):
        return False, False, "weekend closed"
    if 16 * 60 + 55 <= mins < 17 * 60 + 15:
        return False, False, "daily rollover pause"
    return True, False, "open"


def load_state(path):
    try:
        return json.load(open(path))
    except Exception:
        return {"counter": 0, "entered": {}, "halt_until": None, "start_equity": None}


def main():
    key = os.environ.get("CT_API_KEY", "").strip()
    commit8 = os.environ.get("MF_COMMIT8", "").strip()
    dry = os.environ.get("DRY_RUN") == "1"
    if not key or (not commit8 and not dry):
        print("CT_API_KEY and MF_COMMIT8 required", file=sys.stderr)
        return 2
    state_path = os.environ.get("BOT_STATE", "bot-state.json")
    state = load_state(state_path)
    now = datetime.now(timezone.utc)
    open_, flatten, note = market_state(now)
    print(f"{now.isoformat()} market={note}")

    acct = http_json(f"{API}/v1/account", key=key)
    equity = float(acct["equity"])
    start = state.get("start_equity") or float(acct["starting_cash"])
    state["start_equity"] = start
    print(f"equity {equity:.2f} start {start:.2f} fees {acct['fees_total']}")

    pos = http_json(f"{API}/v1/positions", key=key).get("items", [])
    current = {}
    for p in pos:
        if p.get("asset_class") == "fx" and float(p["qty"]) != 0:
            mv = p.get("market_value")
            current[p["symbol"]] = float(mv) if mv is not None else float(p["cost_basis"])
    print("positions", {k: round(v, 2) for k, v in current.items()})

    if not open_:
        json.dump(state, open(state_path, "w"), indent=1)
        print("market shut; no orders")
        return 0

    pnl_frac = equity / start - 1.0
    scale = 1.0
    if pnl_frac <= -0.015:
        flatten = True
        state["halt_until"] = (now + timedelta(hours=24)).isoformat()
        print("drawdown brake: flatten + halt 24h")
    elif pnl_frac <= -0.0075 or pnl_frac >= 0.01:
        scale = 0.5
        print(f"brake scale {scale} at pnl {pnl_frac:.4f}")
    halt = state.get("halt_until")
    if halt and now < datetime.fromisoformat(halt) and not flatten:
        print(f"halted until {halt}")
        json.dump(state, open(state_path, "w"), indent=1)
        return 0

    targets = {}
    if not flatten:
        for sym, kpair in PAIRS.items():
            closes = kraken_closes(kpair)
            s = signal(closes)
            # vol-scale: quieter pairs may carry a little more, capped per pair
            targets[sym] = s * MAX_PAIR * equity * scale
            print(f"{sym} px {closes[-1]} signal {s:+.3f} target {targets[sym]:+.0f}")
        gross = sum(abs(v) for v in targets.values())
        if gross > GROSS_CAP * equity:
            f = GROSS_CAP * equity / gross
            targets = {k: v * f for k, v in targets.items()}
        net_usd = sum(USD_SIGN[k] * v for k, v in targets.items())
        if abs(net_usd) > NET_USD_CAP * equity:
            # trim the legs pushing the net-USD direction, keep hedges whole
            excess = abs(net_usd) - NET_USD_CAP * equity
            pushers = {k: v for k, v in targets.items() if USD_SIGN[k] * v * net_usd > 0}
            tot = sum(abs(v) for v in pushers.values()) or 1.0
            for k in pushers:
                targets[k] -= math.copysign(excess * abs(pushers[k]) / tot, pushers[k])
        # tranche fresh entries: first pass takes 55%, a later pass tops up
        for sym in list(targets):
            if abs(current.get(sym, 0.0)) < 0.01 * equity and sym not in state["entered"]:
                targets[sym] *= TRANCHE
            if abs(targets[sym]) > 0.01 * equity:
                state["entered"][sym] = now.isoformat()
    else:
        targets = {sym: 0.0 for sym in PAIRS}

    # Fill pacing: the race needs >=10 window fills. If the order count is
    # still low by Dec 30 New York, rebalance on smaller deltas so the
    # gate is met well before the New Year shutdown.
    threshold = REBALANCE
    if state["counter"] < 14 and now.astimezone(NY) >= datetime(2026, 12, 30, tzinfo=NY):
        threshold = 0.004
        print(f"fill pacing: counter {state['counter']}, threshold {threshold}")
    placed = 0
    for sym in PAIRS:
        cur = current.get(sym, 0.0)
        delta = targets.get(sym, 0.0) - cur
        if abs(delta) < threshold * equity and not (flatten and abs(cur) > 100):
            continue
        if abs(delta) < 200:  # dust: spread would eat it
            continue
        side = "buy" if delta > 0 else "sell"
        state["counter"] += 1
        coid = f"mf1.{commit8}.{state['counter']}"
        order = {
            "client_order_id": coid,
            "symbol": sym,
            "asset_class": "fx",
            "side": side,
            "type": "market",
            "notional": f"{abs(delta):.2f}",
            "time_in_force": "gtc",
        }
        if dry:
            print("DRY", order)
            continue
        try:
            acc = http_json(f"{API}/v1/orders", payload=order, key=key)
            o = acc.get("order", {})
            print(f"order {coid} {side} {sym} notional {abs(delta):.0f} "
                  f"status {o.get('status')} filled_qty {o.get('filled_qty')}")
            placed += 1
        except RuntimeError as e:
            print(f"order {coid} refused/error: {e}", file=sys.stderr)
            # never reuse a tag number: a lost response may still have been
            # accepted, and a reused id with a different body conflicts
        json.dump(state, open(state_path, "w"), indent=1)
    json.dump(state, open(state_path, "w"), indent=1)
    print(f"pass done, orders placed {placed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
