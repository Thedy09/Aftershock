# Aftershock

**Seismic forecasts for the long tail of Solana.** Aftershock watches small
Solana pools, detects price "quakes" on a magnitude scale, and forecasts the
chance of an aftershock in the next hours with an ETAS model taken from
seismology. Every live forecast is sealed on Solana *before* its window opens,
then revealed and scored, so the track record cannot be edited after the fact.

Built for **Long Tail**, the CoinGecko API × Superteam hackathon on Solana.

> Status: work in progress (MVP, 4 Dec 2026). Numbers below are produced by
> the code in this repository; see `docs/results/backtest.json`.

![reliability](docs/results/reliability.png)

## How it works

1. **Universe**: long-tail Solana pools (no majors, reserve between $5k and $2M)
   from CoinGecko's on-chain trending, new and top pools.
2. **Quakes**: on 5-minute candles, magnitude `M = log2(1-hour high / price)`.
   One unit of magnitude is one halving of the price. Full definition in
   [`docs/METHOD.md`](docs/METHOD.md).
3. **Aftershock model**: a pooled ETAS (marked Hawkes) model fitted by maximum
   likelihood. It outputs `P(another quake with M ≥ M_c in the next X hours)`.
4. **Honest backtest**: time split, Brier score, Brier skill score against the
   base rate, AUC and a reliability curve, reported as measured.
5. **Sealing**: an Anchor program stores a SHA-256 commitment of each forecast
   on devnet, then verifies the reveal, records the outcome and scores it.
6. **Dashboard**: live seismograph, latest quakes, sealed forecasts with
   Solscan links, and the track record.

## How CoinGecko API is used

CoinGecko's on-chain data is the only market data source.

| What | Endpoint |
| --- | --- |
| Pool universe | `/onchain/networks/solana/trending_pools`, `/new_pools`, `/pools` |
| Quake detection, model fitting, outcomes | `/onchain/networks/solana/pools/{pool}/ohlcv/minute?aggregate=5` |
| Live monitor | same OHLCV endpoint every 5 minutes |
| Next (Analyst key) | `/onchain/pools/megafilter` (sample pools by creation time, including dead ones), `/pools/{pool}/liquidity_events` (liquidity quakes), `/pools/{pool}/trades`, `/tokens/{token}/holders_chart` |

`backend/aftershock/client.py` talks to the free public API
(`api.geckoterminal.com/api/v2`) when no key is set, and to
`pro-api.coingecko.com/api/v3/onchain` when `COINGECKO_API_KEY` is set. The
paths are identical, so switching is one environment variable. Data is
credited as "Data by CoinGecko API" wherever it appears.

## How Solana is used

* **On-chain data**: every pool watched is a Solana DEX pool.
* **Program** (`programs/aftershock`, Anchor): a commit–reveal registry.
  * `init_forecaster(model_hash)` creates the forecaster account.
  * `commit(pool, window_start, window_end, min_magnitude, commitment)` seals a
    forecast; it refuses windows that already started (Solana clock).
  * `reveal(probability, salt, outcome, evidence_hash)` is accepted only after
    the window closes and only if it matches the commitment; it stores the
    Brier score and updates the forecaster's running score.
* Program id: `G9RanjtCjaC52CJkNqcgfZnQLQf2UJtcvLTwVcG8j7nU` (devnet).

## Run it

Requirements: Python 3.11+, Node 20+, and (for the program) Solana CLI + Anchor 0.32.

```bash
cp .env.example .env            # fill in what you have; every key is optional

# backend
python -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements.txt
cd backend
python -m aftershock.collect --data ../data --pages 2      # download history (~15 min on the free API)
python -m aftershock.backtest --data ../data              # detect quakes, fit ETAS, score it
python -m aftershock.live --data ../data &                # live monitor (seals if SOLANA_KEYPAIR is set)
uvicorn aftershock.api:app --port 8000                    # API
python -m pytest -q tests                                 # tests

# web
cd ../web && npm install && NEXT_PUBLIC_API_URL=http://localhost:8000 npm run dev

# program
anchor build && anchor deploy --provider.cluster devnet
```

## Repository

```
backend/aftershock/  client.py (CoinGecko layer) · quakes.py · etas.py · backtest.py
                     live.py · sealer.py (Solana) · voice.py (bulletin hook) · api.py
programs/aftershock/ Anchor commit–reveal program
web/                 Next.js dashboard
docs/                METHOD.md · results/
```

## Limits

See the end of [`docs/METHOD.md`](docs/METHOD.md). Not financial advice.

Data by [CoinGecko API](https://www.coingecko.com/en/api).
