export const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
export const CLUSTER = process.env.NEXT_PUBLIC_SOLANA_CLUSTER || "devnet";

export type Quake = {
  pool: string; pool_name?: string; t: number; t_start: number; t_end: number;
  magnitude: number; drop_pct: number; ref_price: number; min_price: number; volume_usd: number;
};
export type Forecast = {
  id?: number; pool: string; pool_name: string; quake_t: number; window_start: number; window_end: number;
  min_magnitude: number; probability_bps: number | null; status: "committed" | "resolved";
  issued_at: number; commit_sig: string | null; reveal_sig?: string; outcome?: boolean; brier?: number;
  forecast_account?: string; commitment?: string;
};

export async function get<T>(path: string): Promise<T> {
  const r = await fetch(`${API}${path}`, { cache: "no-store" });
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}

export const solscanTx = (sig: string) => `https://solscan.io/tx/${sig}?cluster=${CLUSTER}`;
export const solscanAcc = (a: string) => `https://solscan.io/account/${a}?cluster=${CLUSTER}`;
export const gtPool = (a: string) => `https://www.geckoterminal.com/solana/pools/${a}`;

export const fmtTime = (t: number) =>
  new Date(t * 1000).toISOString().replace("T", " ").slice(0, 16) + " UTC";
export const short = (s: string, n = 4) => `${s.slice(0, n)}…${s.slice(-n)}`;
