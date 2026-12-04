"""Aftershock HTTP API (FastAPI). Run: uvicorn aftershock.api:app --port 8000"""
from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

DATA = Path(os.getenv("AFTERSHOCK_DATA", Path(__file__).resolve().parents[2] / "data"))
RESULTS = Path(os.getenv("AFTERSHOCK_RESULTS", Path(__file__).resolve().parents[2] / "docs" / "results"))
PROGRAM_ID = os.getenv("AFTERSHOCK_PROGRAM_ID", "G9RanjtCjaC52CJkNqcgfZnQLQf2UJtcvLTwVcG8j7nU")
CLUSTER = os.getenv("SOLANA_CLUSTER", "devnet")
ATTRIBUTION = "Data by CoinGecko API"

app = FastAPI(title="Aftershock API")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "*").split(","), allow_methods=["GET"])


def _read(p: Path, default):
    return json.loads(p.read_text()) if p.exists() else default


def _public(f: dict) -> dict:
    # The probability is public from the start; the on-chain hash proves it was
    # fixed before the window opened. The salt is published only after reveal.
    if f.get("status") == "resolved":
        return f
    return {k: v for k, v in f.items() if k != "salt"}


@app.get("/api/status")
def status():
    live = _read(DATA / "live.json", {})
    return {"attribution": ATTRIBUTION, "program_id": PROGRAM_ID, "cluster": CLUSTER,
            "updated_at": live.get("updated_at"), "watching": len(live.get("watch", {})),
            "model": _read(DATA / "model.json", {})}


@app.get("/api/quakes")
def quakes(limit: int = 50):
    live = _read(DATA / "live.json", {})
    q = live.get("quakes") or _read(DATA / "catalogue.json", [])
    q = sorted(q, key=lambda x: x["t"], reverse=True)[:limit]
    return {"attribution": ATTRIBUTION, "quakes": q}


@app.get("/api/catalogue")
def catalogue(limit: int = 200):
    q = sorted(_read(DATA / "catalogue.json", []), key=lambda x: x["magnitude"], reverse=True)[:limit]
    return {"attribution": ATTRIBUTION, "quakes": q}


@app.get("/api/forecasts")
def forecasts(limit: int = 50):
    live = _read(DATA / "live.json", {})
    f = sorted(live.get("forecasts", []), key=lambda x: x["issued_at"], reverse=True)[:limit]
    return {"attribution": ATTRIBUTION, "program_id": PROGRAM_ID, "cluster": CLUSTER, "forecasts": [_public(x) for x in f]}


@app.get("/api/seismograph")
def seismograph():
    live = _read(DATA / "live.json", {})
    return {"attribution": ATTRIBUTION, "series": live.get("series", {})}


@app.get("/api/backtest")
def backtest():
    return {"attribution": ATTRIBUTION, **_read(RESULTS / "backtest.json", {})}
