"""Data access layer for CoinGecko on-chain data.

Two backends share the same paths (GeckoTerminal is CoinGecko's on-chain API):

* ``public``  -> https://api.geckoterminal.com/api/v2   (no key, ~30 calls/min)
* ``pro``     -> https://pro-api.coingecko.com/api/v3/onchain (header x-cg-pro-api-key)

The backend is chosen with the ``COINGECKO_API_KEY`` environment variable:
if it is set, the Pro API is used; otherwise the public API.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import httpx

PUBLIC_BASE = "https://api.geckoterminal.com/api/v2"
PRO_BASE = "https://pro-api.coingecko.com/api/v3/onchain"
DEMO_BASE = "https://api.coingecko.com/api/v3/onchain"


class CoinGeckoOnchain:
    def __init__(self, api_key: str | None = None, plan: str | None = None,
                 cache_dir: str | os.PathLike | None = None, min_interval: float | None = None):
        self.api_key = api_key if api_key is not None else os.getenv("COINGECKO_API_KEY") or None
        self.plan = (plan or os.getenv("COINGECKO_PLAN") or ("pro" if self.api_key else "public")).lower()
        if self.plan == "pro":
            self.base, self.headers = PRO_BASE, {"x-cg-pro-api-key": self.api_key or ""}
        elif self.plan == "demo":
            self.base, self.headers = DEMO_BASE, {"x-cg-demo-api-key": self.api_key or ""}
        else:
            self.base, self.headers = PUBLIC_BASE, {}
        self.headers["Accept"] = "application/json"
        # public API: ~30 req/min -> 2.1 s between calls; Analyst: 500 req/min
        default_iv = 2.1 if self.plan == "public" else 0.15
        self.min_interval = float(os.getenv("CG_MIN_INTERVAL", min_interval or default_iv))
        self.cache_dir = Path(cache_dir or os.getenv("CG_CACHE_DIR", ".cache/cg"))
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._last = 0.0
        self.calls = 0
        self._http = httpx.Client(timeout=30)

    # -- low level -------------------------------------------------------
    def get(self, path: str, params: dict[str, Any] | None = None, cache: bool = True) -> dict:
        params = {k: v for k, v in (params or {}).items() if v is not None}
        key = (path + "?" + "&".join(f"{k}={params[k]}" for k in sorted(params))).replace("/", "_")
        cpath = self.cache_dir / (key[:200] + ".json")
        if cache and cpath.exists():
            return json.loads(cpath.read_text())
        for attempt in range(6):
            wait = self.min_interval - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()
            r = self._http.get(self.base + path, params=params, headers=self.headers)
            self.calls += 1
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(10 * (attempt + 1))
                continue
            r.raise_for_status()
            data = r.json()
            if cache:
                cpath.write_text(json.dumps(data))
            return data
        raise RuntimeError(f"API failed after retries: {path}")

    # -- endpoints used by Aftershock -----------------------------------
    def pools(self, network="solana", page=1, sort=None):
        return self.get(f"/networks/{network}/pools", {"page": page, "sort": sort}, cache=False)

    def new_pools(self, network="solana", page=1):
        return self.get(f"/networks/{network}/new_pools", {"page": page}, cache=False)

    def trending_pools(self, network="solana", page=1, duration="24h"):
        return self.get(f"/networks/{network}/trending_pools", {"page": page, "duration": duration}, cache=False)

    def pools_multi(self, addresses: list[str], network="solana"):
        return self.get(f"/networks/{network}/pools/multi/{','.join(addresses)}", cache=False)

    def ohlcv(self, pool: str, timeframe="minute", aggregate=5, limit=1000,
              before_timestamp: int | None = None, network="solana", cache=True):
        return self.get(f"/networks/{network}/pools/{pool}/ohlcv/{timeframe}",
                        {"aggregate": aggregate, "limit": limit,
                         "before_timestamp": before_timestamp, "currency": "usd"}, cache=cache)

    def trades(self, pool: str, network="solana", min_usd: float | None = None):
        return self.get(f"/networks/{network}/pools/{pool}/trades",
                        {"trade_volume_in_usd_greater_than": min_usd}, cache=False)

    # Pro/Analyst only (used when COINGECKO_API_KEY is set)
    def liquidity_events(self, pool: str, network="solana"):
        if self.plan == "public":
            raise NotImplementedError("liquidity_events needs the CoinGecko Pro/Analyst API")
        return self.get(f"/networks/{network}/pools/{pool}/liquidity_events", cache=False)

    def megafilter(self, **params):
        if self.plan == "public":
            raise NotImplementedError("megafilter needs the CoinGecko Pro/Analyst API")
        return self.get("/pools/megafilter", params, cache=False)
