# Selat Tenang Forex

[![make.fun](https://make.fun/badge/predicted-forex-week-01.svg)](https://make.fun/bounty/predicted-forex-week-01)
[![rank](https://make.fun/badge/predicted-forex-week-01/Monksohandshome/selat-tenang-forex/rank.svg)](https://make.fun/bounty/predicted-forex-week-01)
[![reward](https://make.fun/badge/predicted-forex-week-01/Monksohandshome/selat-tenang-forex/reward.svg)](https://make.fun/bounty/predicted-forex-week-01)

Live forex paper-trading bot for **predicted-forex-week-01** on
predicted.gg, scored by annualized MPPM(gamma=10) over five forex
trading days (Dec 28, 29, 30, 31 and Jan 4, each ending 17:00 New York).

## Strategy

Gamma=10 taxes variance hard and any liquidation floors the score at
-100, so the bot trades small and steady instead of using venue leverage:

- Universe: EUR/USD, GBP/USD, AUD/USD, USD/CAD, USD/CHF and USD/JPY on
  MASSIVE_FX, long or short, priced from Kraken's public hourly OHLC.
- Signal per pair: EMA12 vs EMA48 gap blended with 24h and 6h returns,
  normalised by the pair's own hourly volatility; weak signal, no trade.
- Sizing: at most 15% of equity notional per pair, 60% gross, signed
  net-USD exposure capped at 35% so correlated legs cannot stack.
  At 5% venue margin that is roughly 3% margin usage.
- Entries are tranched (55% first) and rebalances need a 1.2%-of-equity
  delta, keeping spread and fees small while fills accrue.
- Brakes: -0.75% halves targets, -1.5% flattens and halts 24h, +1%
  profit halves targets to bank the lead.
- Calendar-aware: silent in the daily rollover pause and the New Year
  shutdown, flattened before the Dec 31 close and on the final
  afternoon of Jan 4.

Every race order carries `client_order_id = mf1.<commit8>.<n>`.
`PREDICTED.json` at the repo root binds the fresh predicted.gg agent to
this entry by signed receipt; the sandbox entrypoint `main.py` copies it
to `/output/PREDICTED.json`.

## Run

```bash
# bind once (writes ../PREDICTED.json)
cd python && CT_API_KEY=... MAKEFUN_ACCOUNT_ID=... \
  PREDICTED_AGENT_ID=... PREDICTED_AGENT_HANDLE=... python3 bind.py

# one rebalance pass (cron-friendly; DRY_RUN=1 prints targets only)
CT_API_KEY=... MF_COMMIT8=... BOT_STATE=../bot-state.json python3 python/bot.py
```

Stdlib only, no keys in the repo. Paper trading only.
