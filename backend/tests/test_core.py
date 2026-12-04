import hashlib
import struct

import numpy as np
from solders.pubkey import Pubkey

from aftershock import etas
from aftershock.quakes import detect
from aftershock.sealer import commitment


def candles_from(prices, t0=1_700_000_000, vol=1000.0):
    return [[t0 + 300 * i, p, p, p, p, vol] for i, p in enumerate(prices)]


def test_halving_is_magnitude_one():
    prices = [1.0] * 20 + [0.5] + [0.5] * 20
    q = detect("pool", candles_from(prices), mc=0.5)
    assert len(q) == 1
    assert abs(q[0].magnitude - 1.0) < 1e-9
    assert abs(q[0].drop_pct - 50.0) < 1e-9


def test_flat_series_has_no_quake():
    assert detect("pool", candles_from([1.0] * 100), mc=0.5) == []


def test_episode_is_merged_and_reference_resets():
    prices = [1.0] * 20 + [0.6, 0.4, 0.25] + [0.25] * 30 + [0.1] + [0.1] * 10
    q = detect("pool", candles_from(prices), mc=0.5)
    assert len(q) == 2
    assert abs(q[0].magnitude - 2.0) < 1e-9           # 1.0 -> 0.25
    assert abs(q[1].magnitude - np.log2(2.5)) < 1e-3  # 0.25 -> 0.1, reference after quake 1


def test_low_volume_drop_is_ignored():
    prices = [1.0] * 20 + [0.3] + [0.3] * 5
    assert detect("pool", candles_from(prices, vol=1.0), mc=0.5) == []


def test_window_probability_increases_after_a_quake():
    prm = etas.ETASParams(b0=np.log(0.01), b1=0, log_k=np.log(0.5), alpha=1.0, log_c=np.log(0.1), log_pm1=np.log(0.2), mc=0.5)
    p0 = etas.background_prob(prm, 0, 100, 106)
    p1 = etas.window_prob(prm, [99.9], [2.0], 0, 100, 106)
    assert 0 < p0 < p1 < 1


def test_kernel_integrates_to_one():
    assert abs(etas._G(0.0, 1e12, 0.1, 1.3) - 1.0) < 1e-3


def test_commitment_layout_matches_program():
    pool = Pubkey.from_string("DWMGPfqv88GdZaSqKJCSmNeNuC4SnjekH54iqVBXoASi")
    salt = bytes(range(32))
    expected = hashlib.sha256(struct.pack("<Q", 7) + bytes(pool) + struct.pack("<q", 10) + struct.pack("<q", 20)
                              + struct.pack("<H", 50) + struct.pack("<H", 3700) + salt).digest()
    assert commitment(7, pool, 10, 20, 50, 3700, salt) == expected
