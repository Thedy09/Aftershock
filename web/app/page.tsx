"use client";
import { useEffect, useState } from "react";
import Seismograph from "@/components/Seismograph";
import Reliability from "@/components/Reliability";
import { get, fmtTime, gtPool, short, solscanAcc, solscanTx, type Forecast, type Quake } from "@/lib/api";

type Status = { program_id: string; cluster: string; updated_at: number | null; watching: number; model: { mc?: number; K?: number; p?: number; c_hours?: number; alpha?: number } };
type Window = { n_forecasts?: number; observed_rate?: number; climatology_p?: number; brier_etas?: number; brier_climatology?: number; brier_skill_vs_climatology?: number | null; auc_etas?: number | null; reliability?: { mean_forecast: number; observed_freq: number; n: number }[] };
type Backtest = { n_pools?: number; n_quakes?: number; cutoff_utc?: number; data_span_utc?: number[]; windows?: Record<string, Window> };

const ATTR = <div className="attr">Data by <a href="https://www.coingecko.com/en/api" target="_blank" rel="noreferrer">CoinGecko API</a></div>;
const f3 = (v?: number | null) => (v === null || v === undefined ? "—" : v.toFixed(3));

export default function Home() {
  const [status, setStatus] = useState<Status | null>(null);
  const [quakes, setQuakes] = useState<Quake[]>([]);
  const [forecasts, setForecasts] = useState<Forecast[]>([]);
  const [series, setSeries] = useState({});
  const [bt, setBt] = useState<Backtest>({});
  const [err, setErr] = useState<string | null>(null);
  const [win, setWin] = useState("6h");

  useEffect(() => {
    const load = async () => {
      try {
        const [s, q, f, g, b] = await Promise.all([
          get<Status>("/api/status"), get<{ quakes: Quake[] }>("/api/quakes?limit=40"),
          get<{ forecasts: Forecast[] }>("/api/forecasts"), get<{ series: object }>("/api/seismograph"), get<Backtest>("/api/backtest"),
        ]);
        setStatus(s); setQuakes(q.quakes); setForecasts(f.forecasts); setSeries(g.series); setBt(b); setErr(null);
      } catch (e) { setErr(String(e)); }
    };
    load(); const id = setInterval(load, 30000); return () => clearInterval(id);
  }, []);

  const mc = status?.model?.mc ?? 0.5;
  const w = bt.windows?.[win];

  return (
    <main className="wrap">
      <header className="top">
        <div>
          <div className="brand">AFTERSHOCK</div>
          <div className="tag">Quakes and aftershock forecasts for the long tail of Solana. Every forecast is sealed on Solana before the outcome.</div>
        </div>
        <div className="meta">
          <div><span className="dot" />live · watching {status?.watching ?? "—"} pools</div>
          <div>updated {status?.updated_at ? fmtTime(status.updated_at) : "—"}</div>
          {status && <div>program <a href={solscanAcc(status.program_id)} target="_blank" rel="noreferrer">{short(status.program_id, 5)}</a> · {status.cluster}</div>}
        </div>
      </header>
      {err && <p className="note">API unreachable: {err}</p>}

      <section>
        <h2>Seismograph <span className="sub">drawdown magnitude M = log2(1h high / price) · red = quake (M ≥ {mc})</span></h2>
        <div className="panel"><Seismograph series={series} mc={mc} />{ATTR}</div>
      </section>

      <section className="grid2">
        <div>
          <h2>Latest quakes <span className="sub">5-min candles</span></h2>
          <div className="panel">
            <table>
              <thead><tr><th>Time</th><th>Pool</th><th className="num">M</th><th className="num">Drop</th><th className="num">Vol $</th></tr></thead>
              <tbody>
                {quakes.slice(0, 14).map((q) => (
                  <tr key={q.pool + q.t}>
                    <td style={{ fontFamily: "var(--mono)", fontSize: 12 }}>{fmtTime(q.t)}</td>
                    <td><a href={gtPool(q.pool)} target="_blank" rel="noreferrer">{q.pool_name ?? short(q.pool)}</a></td>
                    <td className={`num mag ${q.magnitude >= 1 ? "hi" : ""}`}>{q.magnitude.toFixed(2)}</td>
                    <td className="num">−{q.drop_pct.toFixed(0)}%</td>
                    <td className="num">{Math.round(q.volume_usd).toLocaleString("en-US")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!quakes.length && <div className="empty">No quake recorded yet.</div>}
            {ATTR}
          </div>
        </div>
        <div>
          <h2>Sealed forecasts <span className="sub">P(aftershock M ≥ {mc})</span></h2>
          <div className="panel">
            <table>
              <thead><tr><th>Pool</th><th className="num">P</th><th>Window</th><th>Seal</th><th>Result</th></tr></thead>
              <tbody>
                {forecasts.slice(0, 12).map((f) => (
                  <tr key={f.pool + f.issued_at}>
                    <td>{f.pool_name}</td>
                    <td className="num">{f.probability_bps === null ? "sealed" : `${(f.probability_bps / 100).toFixed(0)}%`}</td>
                    <td style={{ fontFamily: "var(--mono)", fontSize: 11.5 }}>{Math.round((f.window_end - f.window_start) / 3600)}h → {fmtTime(f.window_end).slice(11)}</td>
                    <td>{f.commit_sig ? <a href={solscanTx(f.commit_sig)} target="_blank" rel="noreferrer">commit</a> : <span className="pill">off-chain</span>}
                      {f.reveal_sig && <> · <a href={solscanTx(f.reveal_sig)} target="_blank" rel="noreferrer">reveal</a></>}</td>
                    <td>{f.status === "resolved" ? <span className={`pill ${f.outcome ? "hit" : "miss"}`}>{f.outcome ? "aftershock" : "quiet"}</span> : <span className="pill">open</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!forecasts.length && <div className="empty">No forecast issued yet. A forecast is issued and sealed within minutes of each new quake.</div>}
            {ATTR}
          </div>
        </div>
      </section>

      <section>
        <h2>Out-of-sample track record <span className="sub">
          {["1h", "6h", "24h"].map((k) => <a key={k} onClick={() => setWin(k)} style={{ cursor: "pointer", marginLeft: 10, fontWeight: win === k ? 600 : 400 }}>{k}</a>)}
        </span></h2>
        <div className="panel">
          <div className="grid2" style={{ gap: 0 }}>
            <div>
              <div className="kpis">
                <div className="kpi"><div className="v">{w?.n_forecasts ?? "—"}</div><div className="l">scored forecasts</div></div>
                <div className="kpi"><div className="v">{f3(w?.brier_etas)}</div><div className="l">Brier, ETAS</div></div>
                <div className="kpi"><div className="v">{f3(w?.brier_climatology)}</div><div className="l">Brier, climatology</div></div>
                <div className="kpi"><div className="v">{f3(w?.brier_skill_vs_climatology)}</div><div className="l">skill score (&gt;0 beats base rate)</div></div>
              </div>
              <p className="note">
                Parameters fitted on quakes before {bt.cutoff_utc ? fmtTime(bt.cutoff_utc) : "the cutoff"}; every forecast scored here was issued after it.
                Observed aftershock rate {w?.observed_rate !== undefined ? `${(w.observed_rate * 100).toFixed(1)}%` : "—"} · AUC {f3(w?.auc_etas)} ·
                {" "}{bt.n_quakes ?? "—"} quakes across {bt.n_pools ?? "—"} pools. Numbers are reported as measured, including when the model is weak.
              </p>
            </div>
            <div style={{ display: "flex", justifyContent: "center", alignItems: "center", padding: 12 }}>
              {w?.reliability?.length ? <Reliability bins={w.reliability} /> : <div className="empty">No reliability data yet.</div>}
            </div>
          </div>
          {ATTR}
        </div>
      </section>

      <footer>
        <div>Aftershock · built for Long Tail (CoinGecko API × Superteam)</div>
        <div>Data by <a href="https://www.coingecko.com/en/api" target="_blank" rel="noreferrer">CoinGecko API</a> · not financial advice</div>
      </footer>
    </main>
  );
}
