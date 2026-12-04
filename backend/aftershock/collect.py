"""Build a long-tail Solana pool universe and download 5-minute OHLCV history.

Usage: python -m aftershock.collect --pages 3 --max-pools 300
Output: data/universe.json and data/ohlcv/<pool>.json
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from .client import CoinGeckoOnchain

MAJORS = {"SOL", "WSOL", "USDC", "USDT", "JUP", "JTO", "BONK", "WIF", "RAY", "PYTH", "JITOSOL",
          "MSOL", "BSOL", "ETH", "WETH", "WBTC", "CBBTC", "USDS", "PYUSD", "USD1", "EURC", "TRUMP"}


def pool_row(p: dict, source: str) -> dict:
    a = p["attributes"]
    rel = p.get("relationships", {})
    return {
        "address": a["address"],
        "name": a["name"],
        "dex": rel.get("dex", {}).get("data", {}).get("id"),
        "base_token": rel.get("base_token", {}).get("data", {}).get("id"),
        "reserve_usd": float(a["reserve_in_usd"]) if a.get("reserve_in_usd") else None,
        "fdv_usd": float(a["fdv_usd"]) if a.get("fdv_usd") else None,
        "created_at": a.get("pool_created_at"),
        "vol_h24": float(a["volume_usd"]["h24"]) if a.get("volume_usd") else None,
        "source": source,
    }


def is_long_tail(r: dict, min_res: float, max_res: float) -> bool:
    base = r["name"].split(" / ")[0].strip().upper()
    if base in MAJORS:
        return False
    res = r["reserve_usd"]
    return res is not None and min_res <= res <= max_res


def build_universe(c: CoinGeckoOnchain, min_res=5_000, max_res=2_000_000) -> list[dict]:
    rows: dict[str, dict] = {}
    feeds = [("top", lambda pg: c.pools(page=pg)),
             ("trending_24h", lambda pg: c.trending_pools(page=pg, duration="24h")),
             ("trending_6h", lambda pg: c.trending_pools(page=pg, duration="6h")),
             ("new", lambda pg: c.new_pools(page=pg))]
    for name, fn in feeds:
        for pg in range(1, 11):
            try:
                d = fn(pg)
            except Exception as e:  # noqa: BLE001
                print("feed error", name, pg, e)
                break
            if not d.get("data"):
                break
            for p in d["data"]:
                r = pool_row(p, name)
                if is_long_tail(r, min_res, max_res) and r["address"] not in rows:
                    rows[r["address"]] = r
    return list(rows.values())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="../data")
    ap.add_argument("--pages", type=int, default=3, help="OHLCV pages of 1000 x 5-min candles")
    ap.add_argument("--max-pools", type=int, default=300)
    args = ap.parse_args()
    data = Path(args.data)
    (data / "ohlcv").mkdir(parents=True, exist_ok=True)
    c = CoinGeckoOnchain(cache_dir=data / "cache")
    uni_path = data / "universe.json"
    if uni_path.exists():
        universe = json.loads(uni_path.read_text())
    else:
        universe = build_universe(c)
        universe.sort(key=lambda r: r["created_at"] or "")
        uni_path.write_text(json.dumps({"built_at": int(time.time()), "pools": universe}, indent=1))
        universe = {"pools": universe}
    # youngest pools first: they are the long tail
    pools = sorted(universe["pools"], key=lambda r: r["created_at"] or "", reverse=True)[: args.max_pools]
    print(f"universe: {len(universe['pools'])} pools, downloading {len(pools)}")
    for i, r in enumerate(pools):
        out = data / "ohlcv" / f"{r['address']}.json"
        if out.exists():
            continue
        candles: list[list[float]] = []
        before = None
        for _ in range(args.pages):
            try:
                d = c.ohlcv(r["address"], before_timestamp=before)
            except Exception as e:  # noqa: BLE001
                print("ohlcv error", r["address"], e)
                break
            lst = d.get("data", {}).get("attributes", {}).get("ohlcv_list", [])
            if not lst:
                break
            candles.extend(lst)
            before = lst[-1][0]
            if len(lst) < 1000:
                break
        candles = sorted({int(x[0]): x for x in candles}.values(), key=lambda x: x[0])
        out.write_text(json.dumps({"pool": r, "timeframe": "5m", "candles": candles}))
        if i % 5 == 0:
            print(i, r["name"], len(candles), "calls", c.calls, flush=True)


if __name__ == "__main__":
    main()
