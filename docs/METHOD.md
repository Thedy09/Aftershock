# Method

## 1. Data

All market data comes from CoinGecko's on-chain API (GeckoTerminal).

| Use | Endpoint (path under `/onchain` on the Pro API) |
| --- | --- |
| Universe of long-tail Solana pools | `/networks/solana/pools`, `/networks/solana/trending_pools`, `/networks/solana/new_pools` |
| Price history (5-minute candles) | `/networks/solana/pools/{pool}/ohlcv/minute?aggregate=5` |
| Live monitoring | same OHLCV endpoint, polled every 5 minutes |
| With the Analyst key (planned) | `/pools/megafilter`, `/networks/solana/pools/{pool}/liquidity_events`, `/networks/solana/pools/{pool}/trades`, `/networks/solana/tokens/{token}/holders_chart` |

"Long tail" filter: the base token is not one of the Solana majors (SOL, USDC,
USDT, JUP, BONK, WIF, …) and the pool reserve is between $5,000 and $2,000,000.

## 2. What is a quake

Prices are placed on a regular 5-minute grid (an empty candle keeps the last
close). For every bar:

* `P_ref` = highest close over the previous hour (12 bars), never reaching back
  before the bottom of the previous quake in the same pool;
* magnitude `M = log2(P_ref / close)`.

**One magnitude unit is one halving of the price.** M = 1 is a 50 % drop
within the hour, M = 2 a 75 % drop, M = 3.32 a 90 % drop.

A quake starts when `M >= M_c` (default `M_c = 0.5`, about −29 %) and at least
$100 traded during the fall (to ignore single dust trades). It lasts while
the price keeps making new lows and ends after 15 minutes without a new low.
Its magnitude is the largest M reached; its time is the bar of the lowest
price.

The same scale applies to liquidity once `liquidity_events` is available:
`M_liq = log2(L_before / L_after)`.

## 3. Aftershock model (ETAS)

For pool *i*, the rate of quakes with `M >= M_c` is

```
λ_i(t) = μ_i + Σ_{t_j < t} K · exp(α (m_j − M_c)) · (p − 1) c^(p−1) (t − t_j + c)^(−p)
μ_i    = exp(b0 + b1 · z_i)      z_i = standardised log10 daily USD volume
```

This is the Epidemic-Type Aftershock Sequence model used in seismology
(Ogata, 1988): each quake raises the short-term chance of more quakes, more so
when it is large (α), and the effect fades as a power law in time (Omori–Utsu).
The six parameters are shared by all pools and fitted by maximum likelihood.

The forecast for a window `(a, b]` is `P = 1 − exp(−∫_a^b λ_i)`, using only the
history known at time `a` (first-generation aftershocks only).

## 4. Backtest

* Time split on the quake clock: the cutoff is the time of the 60th percentile
  quake. Parameters are fitted only on data before it.
* After every test quake, a forecast is issued for 1 h, 6 h and 24 h windows.
  Windows running past the end of the data are dropped.
* Scores: Brier score, Brier skill score against climatology (the training
  base rate), log loss, ROC AUC and a reliability table. Results are written
  to `docs/results/backtest.json` exactly as computed.

## 5. Sealing on Solana

Each live forecast is committed on Solana before its window opens:
`sha256(id ‖ pool ‖ window_start ‖ window_end ‖ min_magnitude ‖ probability ‖ salt)`.
After the window closes, the program checks the reveal against the hash,
records the outcome, the hash of the candles used as evidence, and the Brier
score, and keeps a running score for the forecaster account.

## Known limits

* The universe is a snapshot of pools that exist and trade today; pools that
  died before the snapshot are missing until the megafilter (Analyst key) is
  used to sample by creation time.
* Several pools of the same token are treated as independent.
* The outcome is published by the forecaster from CoinGecko data; the evidence
  hash lets anyone re-download the candles and check it, but the program
  itself does not read market data.
