"""Quake detection on 5-minute pool price series.

Definition (documented in docs/METHOD.md):

* Prices are put on a regular 5-minute grid (a bar with no trade keeps the
  previous close; CoinGecko/GeckoTerminal omits empty candles).
* Reference price  P_ref(t) = max close over the previous 12 bars (1 hour),
  never reaching back before the end of the previous quake in the same pool.
* Drop ratio       r(t) = P_ref(t) / close(t)
* Magnitude        M(t) = log2 r(t)   -> M = 1 means the price halved within an
  hour, M = 2 means it lost 75 %, M = 3.32 means -90 %.
* A quake starts when M >= M_c and at least MIN_VOLUME_USD traded during the
  falling bars. The episode lasts while the price keeps making new lows and
  ends after 15 minutes without a new low; its magnitude is the maximum M
  reached and its time is the bar of the lowest price. The next quake's
  reference window starts after that bar.

When the Pro/Analyst key is available the same scale is applied to pool
liquidity (reserve) with ``liquidity_events``: M_liq = log2(L_before/L_after).
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

import numpy as np

BAR = 300  # seconds
LOOKBACK = 12
MIN_REF_BARS = 3
QUIET_BARS = 3


@dataclass
class Quake:
    pool: str
    t: int            # unix seconds, bar of maximum magnitude
    t_start: int
    t_end: int
    magnitude: float  # log2 drop ratio
    drop_pct: float
    ref_price: float
    min_price: float
    volume_usd: float

    def to_dict(self):
        return asdict(self)


def to_grid(candles: list[list[float]]):
    """candles: [ts, o, h, l, c, v] sorted ascending -> (ts, close, volume) on 5-min grid."""
    if not candles:
        return np.array([]), np.array([]), np.array([])
    c = np.asarray(candles, dtype=float)
    ts = c[:, 0].astype(np.int64)
    t0, t1 = ts[0], ts[-1]
    grid = np.arange(t0, t1 + BAR, BAR, dtype=np.int64)
    idx = ((ts - t0) // BAR).astype(int)
    close = np.full(len(grid), np.nan)
    vol = np.zeros(len(grid))
    close[idx] = c[:, 4]
    vol[idx] = c[:, 5]
    # forward fill
    mask = np.isnan(close)
    if mask.any():
        last = np.maximum.accumulate(np.where(~mask, np.arange(len(close)), 0))
        close = close[last]
    return grid, close, vol


def detect(pool: str, candles: list[list[float]], mc: float = 0.5,
           min_volume_usd: float = 100.0) -> list[Quake]:
    grid, close, vol = to_grid(candles)
    n = len(grid)
    quakes: list[Quake] = []
    floor = 0  # first bar allowed in the reference window
    i = 0
    while i < n:
        lo = max(floor, i - LOOKBACK)
        if i - lo < MIN_REF_BARS or close[i] <= 0:
            i += 1
            continue
        window = close[lo:i]
        ref = float(window.max())
        m = float(np.log2(ref / close[i])) if ref > 0 else 0.0
        if m < mc:
            i += 1
            continue
        # quake episode: keeps going while the price makes new lows, and ends
        # once 3 bars (15 min) pass without a new low. The quake time and its
        # end are the bar of the lowest price.
        j = i
        best_m, best_k = m, i
        ref_k = lo + int(np.argmax(window))
        while j + 1 < n and (j + 1 - best_k) <= QUIET_BARS:
            j += 1
            if close[j] > 0:
                mj = float(np.log2(ref / close[j]))
                if mj > best_m:
                    best_m, best_k = mj, j
        j = best_k
        v = float(vol[ref_k + 1: best_k + 1].sum())
        if v >= min_volume_usd:
            quakes.append(Quake(pool=pool, t=int(grid[best_k]), t_start=int(grid[i]), t_end=int(grid[j]),
                                magnitude=round(best_m, 4), drop_pct=round(100 * (1 - 2 ** -best_m), 2),
                                ref_price=ref, min_price=float(close[best_k]), volume_usd=round(v, 2)))
        floor = j + 1
        i = j + 1
    return quakes
