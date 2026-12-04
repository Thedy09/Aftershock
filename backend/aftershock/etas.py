"""Pooled temporal ETAS (marked Hawkes) model for pool quakes.

Intensity of quakes with magnitude >= M_c in pool i (time in hours):

    lambda_i(t) = mu_i + sum_{t_j < t, j in i} K * exp(alpha (m_j - M_c)) * g(t - t_j)
    g(s)        = (p - 1) c^(p-1) (s + c)^(-p)          (normalised Omori-Utsu kernel)
    mu_i        = exp(b0 + b1 * z_i)                     (z_i = standardised log activity)

K is the expected number of direct aftershocks of an M_c quake (branching ratio
for alpha = 0). Parameters are shared across pools and fitted by maximum
likelihood on the training period only.

Forecast for a window (a, b] given history up to a (first-generation only):

    P(N >= 1) = 1 - exp(-Lambda),   Lambda = mu_i (b - a) + sum_j K e^{alpha(m_j-M_c)} G(a,b)
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import minimize


@dataclass
class ETASParams:
    b0: float
    b1: float
    log_k: float
    alpha: float
    log_c: float
    log_pm1: float  # log(p - 1)
    mc: float

    @property
    def K(self): return float(np.exp(self.log_k))
    @property
    def c(self): return float(np.exp(self.log_c))
    @property
    def p(self): return float(1 + np.exp(self.log_pm1))

    def as_dict(self):
        return {"mu_b0": self.b0, "mu_b1": self.b1, "K": self.K, "alpha": self.alpha,
                "c_hours": self.c, "p": self.p, "mc": self.mc}


def _G(a, b, c, p):
    """integral of g over (a, b] (a,b = elapsed time since parent, a>=0)."""
    return c ** (p - 1) * ((a + c) ** (1 - p) - (b + c) ** (1 - p))


def neg_loglik(theta, pools, mc, t_start, t_end):
    b0, b1, log_k, alpha, log_c, log_pm1 = theta
    K, c, p = np.exp(log_k), np.exp(log_c), 1 + np.exp(log_pm1)
    if p > 3 or c > 12 or alpha > 4 or alpha < -2 or K > 5:
        return 1e12
    ll = 0.0
    for pl in pools:
        t, m, z = pl["t"], pl["m"], pl["z"]
        a, b = max(t_start, pl["t0"]), min(t_end, pl["t1"])
        if b <= a:
            continue
        mu = np.exp(b0 + b1 * z)
        prod = K * np.exp(alpha * (m - mc))
        in_w = (t > a) & (t <= b)
        for idx in np.nonzero(in_w)[0]:
            dt = t[idx] - t[:idx]
            lam = mu + np.sum(prod[:idx] * (p - 1) * c ** (p - 1) * (dt + c) ** (-p))
            ll += np.log(lam)
        # compensator over (a, b]
        comp = mu * (b - a)
        before = t <= b
        tj, pj = t[before], prod[before]
        lo = np.maximum(a - tj, 0.0)
        comp += np.sum(pj * _G(lo, b - tj, c, p))
        ll -= comp
    return -ll


def fit(pools, mc, t_start, t_end, x0=None) -> tuple[ETASParams, dict]:
    x0 = x0 or [np.log(0.01), 0.3, np.log(0.3), 0.5, np.log(0.2), np.log(0.3)]
    best = None
    for start in [x0, [np.log(0.005), 0.5, np.log(0.6), 1.0, np.log(0.05), np.log(0.1)],
                  [np.log(0.02), 0.0, np.log(0.1), 0.0, np.log(1.0), np.log(1.0)]]:
        r = minimize(neg_loglik, start, args=(pools, mc, t_start, t_end), method="Nelder-Mead",
                     options={"maxiter": 4000, "xatol": 1e-4, "fatol": 1e-4})
        if best is None or r.fun < best.fun:
            best = r
    prm = ETASParams(*best.x, mc=mc)
    return prm, {"neg_loglik": float(best.fun), "success": bool(best.success), "nit": int(best.nit)}


def window_prob(prm: ETASParams, t_hist, m_hist, z, a, b) -> float:
    mu = np.exp(prm.b0 + prm.b1 * z)
    lam = mu * (b - a)
    if len(t_hist):
        tj, mj = np.asarray(t_hist), np.asarray(m_hist)
        lam += np.sum(prm.K * np.exp(prm.alpha * (mj - prm.mc)) * _G(a - tj, b - tj, prm.c, prm.p))
    return float(1 - np.exp(-lam))


def background_prob(prm: ETASParams, z, a, b) -> float:
    return float(1 - np.exp(-np.exp(prm.b0 + prm.b1 * z) * (b - a)))
