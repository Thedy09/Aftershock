"""Honest out-of-sample backtest of the ETAS aftershock forecasts.

* Global time split: the cutoff is the time of the quake at the 60th
  percentile of all quakes. Parameters are fitted on data before the cutoff;
  every scored forecast is issued after it.
* Pool activity (background rate covariate) uses training data for the fit
  and only the 24 hours before each forecast at test time (no look-ahead).
* A forecast is issued at the end of every test-period quake for windows of
  1 h, 6 h and 24 h: "will another quake with M >= M_c hit this pool?".
  Windows that run past the end of the pool's data are dropped (censored).
* Scores: Brier score, Brier skill score against climatology (the training
  base rate), log loss, ROC AUC and a 10-bin reliability table.

Usage: python -m aftershock.backtest --data ../data --mc 0.5
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import numpy as np

from . import etas
from .quakes import detect, to_grid

H = 3600.0


def load(data: Path, mc: float):
    pools = []
    for f in sorted((data / "ohlcv").glob("*.json")):
        d = json.loads(f.read_text())
        c = d["candles"]
        if len(c) < 100:
            continue
        grid, close, vol = to_grid(c)
        q = detect(d["pool"]["address"], c, mc=mc)
        pools.append({"meta": d["pool"], "grid": grid, "vol": vol, "quakes": q,
                      "t0": float(grid[0]), "t1": float(grid[-1])})
    return pools


def auc(y, p):
    y, p = np.asarray(y), np.asarray(p)
    pos, neg = p[y == 1], p[y == 0]
    if len(pos) == 0 or len(neg) == 0:
        return None
    order = np.argsort(np.concatenate([pos, neg]))
    ranks = np.empty(len(order)); ranks[order] = np.arange(1, len(order) + 1)
    return float((ranks[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def reliability(y, p, bins=10):
    y, p = np.asarray(y), np.asarray(p)
    edges = np.linspace(0, 1, bins + 1)
    out = []
    for i in range(bins):
        m = (p >= edges[i]) & (p < edges[i + 1] if i < bins - 1 else p <= edges[i + 1])
        if m.sum():
            out.append({"bin": [round(edges[i], 2), round(edges[i + 1], 2)], "n": int(m.sum()),
                        "mean_forecast": float(p[m].mean()), "observed_freq": float(y[m].mean())})
    return out


def run(data: Path, mc=0.5, split=0.6, windows=(1, 6, 24)):
    pools = load(data, mc)
    t_min = min(p["t0"] for p in pools); t_max = max(p["t1"] for p in pools)
    # global time split on the quake clock: the first `split` share of all
    # quakes (in time order) is training data, everything after is test data
    all_t = np.sort([q.t for p in pools for q in p["quakes"]])
    cutoff = float(all_t[int(split * (len(all_t) - 1))]) if len(all_t) else t_min + split * (t_max - t_min)

    def act(vol_sum, bars):
        return np.log10(vol_sum / max(bars, 1) * 288 + 1)  # log10 of daily USD volume

    acts = {}
    for p in pools:
        m = p["grid"] < cutoff
        if m.sum() >= 12:
            acts[p["meta"]["address"]] = act(p["vol"][m].sum(), m.sum())
    vals = np.array(list(acts.values())) if acts else np.array([0.0])
    mu_a, sd_a = float(vals.mean()), float(vals.std() or 1.0)
    fit_pools, test_pools = [], []
    for p in pools:
        a = p["meta"]["address"]
        t = np.array([q.t for q in p["quakes"]], float) / H
        m = np.array([q.magnitude for q in p["quakes"]], float)
        base = {"t": t, "m": m, "t0": p["t0"] / H, "pool": p}
        if a in acts:
            fit_pools.append(dict(base, z=(acts[a] - mu_a) / sd_a, t1=min(p["t1"], cutoff) / H))
        test_pools.append(dict(base, z=None, t1=p["t1"] / H))
    prm, info = etas.fit(fit_pools, mc, t_min / H, cutoff / H)

    # climatology: training-period quakes followed by >=1 quake within X hours
    results = {}
    for X in windows:
        clim_y = []
        for r in fit_pools:
            qs = r["pool"]["quakes"]
            for i, q in enumerate(qs):
                te = q.t_end / H
                if te + X > r["t1"]:
                    continue
                clim_y.append(int(any(te < q2.t_start / H <= te + X for q2 in qs[i + 1:])))
        clim = float(np.mean(clim_y)) if clim_y else 0.0
        y, pe, pb, rows = [], [], [], []
        for r in test_pools:
            qs = r["pool"]["quakes"]
            for i, q in enumerate(qs):
                te = q.t_end / H
                if te * H < cutoff or te + X > r["t1"]:
                    continue
                hist = [(qq.t / H, qq.magnitude) for qq in qs[: i + 1]]
                g, v = r["pool"]["grid"], r["pool"]["vol"]
                w24 = (g > q.t_end - 86400) & (g <= q.t_end)   # causal: last 24 h only
                z = (act(v[w24].sum(), max(w24.sum(), 1)) - mu_a) / sd_a
                p_hat = etas.window_prob(prm, [h[0] for h in hist], [h[1] for h in hist], z, te, te + X)
                out = int(any(te < q2.t_start / H <= te + X for q2 in qs[i + 1:]))
                y.append(out); pe.append(p_hat); pb.append(etas.background_prob(prm, z, te, te + X))
                rows.append({"pool": q.pool, "t": q.t_end, "M": q.magnitude, "p": round(p_hat, 4), "y": out})
        y, pe, pb = np.array(y), np.array(pe), np.array(pb)
        if len(y) == 0:
            results[f"{X}h"] = {"n": 0}
            continue
        eps = 1e-6
        bs = float(np.mean((pe - y) ** 2)); bs_c = float(np.mean((clim - y) ** 2)); bs_b = float(np.mean((pb - y) ** 2))
        ll = float(-np.mean(y * np.log(np.clip(pe, eps, 1)) + (1 - y) * np.log(np.clip(1 - pe, eps, 1))))
        results[f"{X}h"] = {
            "n_forecasts": int(len(y)), "observed_rate": float(y.mean()), "climatology_p": clim,
            "n_train_cases": len(clim_y),
            "brier_etas": bs, "brier_climatology": bs_c, "brier_background_only": bs_b,
            "brier_skill_vs_climatology": float(1 - bs / bs_c) if bs_c > 0 else None,
            "log_loss_etas": ll, "auc_etas": auc(y, pe), "reliability": reliability(y, pe),
            "sample": rows[:5]}
    n_q = sum(len(p["quakes"]) for p in pools)
    mags = np.array([q.magnitude for p in pools for q in p["quakes"]])
    summary = {
        "generated_at": int(time.time()), "mc": mc, "n_pools": len(pools), "n_pools_used": len(fit_pools),
        "n_quakes": n_q, "quakes_by_magnitude": {f">={k}": int((mags >= k).sum()) for k in (0.5, 1, 2, 3)},
        "data_span_utc": [int(t_min), int(t_max)], "cutoff_utc": int(cutoff),
        "n_train_quakes": int(sum(((r["t"] * H) < cutoff).sum() for r in fit_pools)),
        "params": prm.as_dict(), "fit": info, "activity_norm": {"mean": float(mu_a), "sd": float(sd_a)}, "windows": results,
        "data_hash": hashlib.sha256(b"".join(sorted(f.name.encode() for f in (data / "ohlcv").glob("*.json")))).hexdigest(),
    }
    return summary, pools, prm


def _fmt(x):
    return 'n/a' if x is None else f'{x:.3f}'


def plot(summary: dict, out: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(5.2, 5.2), dpi=150)
    ax.plot([0, 1], [0, 1], color="#999", lw=1, ls="--", label="perfect calibration")
    colors = {"1h": "#1f4e79", "6h": "#c0504d", "24h": "#4f7f3a"}
    for w, r in summary["windows"].items():
        rel = r.get("reliability") or []
        if not rel:
            continue
        ax.plot([b["mean_forecast"] for b in rel], [b["observed_freq"] for b in rel], marker="o",
                color=colors.get(w, "k"), lw=1.5, label=f"{w}  (n={r['n_forecasts']}, BSS={_fmt(r['brier_skill_vs_climatology'])})")
    ax.set_xlabel("forecast probability"); ax.set_ylabel("observed frequency")
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.grid(alpha=.25)
    ax.set_title("Aftershock: out-of-sample reliability", fontsize=10)
    ax.legend(fontsize=7, loc="upper left", frameon=False)
    fig.text(0.99, 0.01, "Data by CoinGecko API", ha="right", fontsize=6, color="#666")
    fig.tight_layout(); fig.savefig(out); plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="../data")
    ap.add_argument("--mc", type=float, default=0.5)
    ap.add_argument("--out", default="../docs/results")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    summary, pools, prm = run(Path(a.data), a.mc)
    (out / "backtest.json").write_text(json.dumps(summary, indent=1))
    catalogue = [q.to_dict() | {"pool_name": p["meta"]["name"]} for p in pools for q in p["quakes"]]
    (Path(a.data) / "catalogue.json").write_text(json.dumps(catalogue))
    raw = [prm.b0, prm.b1, prm.log_k, prm.alpha, prm.log_c, prm.log_pm1]
    model = prm.as_dict() | {"raw": raw, "act_mean": summary["activity_norm"]["mean"], "act_sd": summary["activity_norm"]["sd"],
                             "cutoff_utc": summary["cutoff_utc"]}
    model["model_hash"] = hashlib.sha256(json.dumps(model, sort_keys=True).encode()).hexdigest()
    (Path(a.data) / "model.json").write_text(json.dumps(model, indent=1))
    plot(summary, out / "reliability.png")
    print(json.dumps({k: v for k, v in summary.items() if k != "windows"}, indent=1))
    for w, r in summary["windows"].items():
        print(w, {k: v for k, v in r.items() if k not in ("reliability", "sample")})


if __name__ == "__main__":
    main()
