"""Live monitor: detect new quakes, issue + seal forecasts, resolve + reveal them.

Run: python -m aftershock.live --data ../data
Environment: COINGECKO_API_KEY (optional), SOLANA_KEYPAIR (optional; without it
forecasts are kept off-chain and flagged as unsealed), WINDOW_HOURS (default 6).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from pathlib import Path

import numpy as np

from . import etas
from .client import CoinGeckoOnchain
from .collect import is_long_tail, pool_row
from .quakes import detect, to_grid
from .voice import bulletin_text

H = 3600.0


class Store:
    def __init__(self, data: Path):
        self.path = data / "live.json"
        self.state = json.loads(self.path.read_text()) if self.path.exists() else \
            {"watch": {}, "quakes": [], "forecasts": [], "series": {}, "updated_at": 0}

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        tmp.replace(self.path)


def load_model(data: Path) -> tuple[etas.ETASParams, dict]:
    m = json.loads((data / "model.json").read_text())
    r = m["raw"]
    return etas.ETASParams(*r, mc=m["mc"]), m


def refresh_watchlist(c: CoinGeckoOnchain, st: Store, size: int):
    rows = []
    for fn in (lambda: c.trending_pools(duration="1h"), lambda: c.trending_pools(duration="6h"), lambda: c.new_pools()):
        try:
            rows += [pool_row(p, "live") for p in fn()["data"]]
        except Exception as e:  # noqa: BLE001
            print("watchlist error", e)
    rows = [r for r in rows if is_long_tail(r, 5_000, 2_000_000)]
    for r in rows:
        st.state["watch"].setdefault(r["address"], r)
    # keep the most recently added `size` pools plus any with open forecasts
    open_pools = {f["pool"] for f in st.state["forecasts"] if f["status"] == "committed"}
    keys = list(st.state["watch"].keys())
    keep = set(keys[-size:]) | open_pools
    st.state["watch"] = {k: v for k, v in st.state["watch"].items() if k in keep}


def activity_z(vol_5m: np.ndarray, model_meta: dict) -> float:
    daily = vol_5m[-288:].sum() if len(vol_5m) else 0.0
    a = np.log10(daily + 1)
    return float((a - model_meta.get("act_mean", 4.0)) / model_meta.get("act_sd", 1.0))


def tick(c, st: Store, prm, meta, sealer, window_h: float, out_audio: Path | None):
    now = int(time.time())
    for addr, row in list(st.state["watch"].items()):
        try:
            d = c.ohlcv(addr, limit=300, cache=False)
        except Exception as e:  # noqa: BLE001
            print("ohlcv error", addr, e)
            continue
        candles = sorted(d["data"]["attributes"]["ohlcv_list"], key=lambda x: x[0])
        if len(candles) < 5:
            continue
        grid, close, vol = to_grid(candles)
        qs = detect(addr, candles, mc=prm.mc)
        # seismograph series: per-bar drawdown magnitude vs trailing 1h max (last 24h)
        lb = 12
        mags = [max(0.0, float(np.log2(close[max(0, i - lb):i].max() / close[i]))) if i > 0 and close[i] > 0 else 0.0
                for i in range(len(close))]
        st.state["series"][addr] = {"t": grid[-288:].tolist(), "m": [round(x, 3) for x in mags[-288:]],
                                    "name": row["name"]}
        known = {(q["pool"], q["t"]) for q in st.state["quakes"]}
        for q in qs:
            if (q.pool, q.t) in known:
                continue
            qd = q.to_dict() | {"pool_name": row["name"], "detected_at": now}
            st.state["quakes"].append(qd)
            # only forecast fresh quakes (ended within the last 30 minutes)
            if now - q.t_end > 1800:
                continue
            z = activity_z(vol, meta)
            hist = [x for x in qs if x.t <= q.t]
            ws, we = now + 60, now + 60 + int(window_h * H)
            p = etas.window_prob(prm, [x.t / H for x in hist], [x.magnitude for x in hist], z, ws / H, we / H)
            rec = {"pool": addr, "pool_name": row["name"], "quake_t": q.t, "window_start": ws, "window_end": we,
                   "min_magnitude": prm.mc, "probability_bps": int(round(p * 10_000)), "status": "committed",
                   "issued_at": now, "commit_sig": None}
            if sealer:
                try:
                    rec |= sealer.commit(addr, ws, we, prm.mc, p)
                except Exception as e:  # noqa: BLE001
                    print("seal error", e)
            st.state["forecasts"].append(rec)
            qd["bulletin"] = bulletin_text(qd, rec)
            print("FORECAST", row["name"], q.magnitude, rec["probability_bps"], rec.get("commit_sig"))
        # resolve forecasts whose window closed
        for f in st.state["forecasts"]:
            if f["pool"] != addr or f["status"] != "committed" or now < f["window_end"] + 300:
                continue
            inside = [x for x in candles if f["window_start"] - 3600 <= x[0] <= f["window_end"]]
            outcome = any(f["window_start"] < x.t_start <= f["window_end"] for x in qs)
            ev = hashlib.sha256(json.dumps(inside).encode()).digest()
            f |= {"status": "resolved", "outcome": outcome, "evidence_hash": ev.hex(), "resolved_at": now,
                  "brier": ((f["probability_bps"] / 1e4) - (1.0 if outcome else 0.0)) ** 2}
            if sealer and f.get("salt"):
                try:
                    f["reveal_sig"] = sealer.reveal(f, outcome, ev)
                except Exception as e:  # noqa: BLE001
                    print("reveal error", e)
    st.state["quakes"] = st.state["quakes"][-500:]
    st.state["updated_at"] = now
    st.save()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="../data")
    ap.add_argument("--interval", type=int, default=300)
    ap.add_argument("--watch", type=int, default=12)
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    data = Path(a.data)
    c = CoinGeckoOnchain(cache_dir=data / "cache")
    prm, meta = load_model(data)
    sealer = None
    if os.getenv("SOLANA_KEYPAIR"):
        from .sealer import Sealer
        sealer = Sealer()
        if sealer.forecaster_state() is None:
            sealer.init_forecaster(bytes.fromhex(meta.get("model_hash", "00" * 32)))
    st = Store(data)
    window_h = float(os.getenv("WINDOW_HOURS", "6"))
    last_refresh = 0
    while True:
        if time.time() - last_refresh > 1800:
            refresh_watchlist(c, st, a.watch)
            last_refresh = time.time()
        tick(c, st, prm, meta, sealer, window_h, None)
        if a.once:
            break
        time.sleep(a.interval)


if __name__ == "__main__":
    main()
