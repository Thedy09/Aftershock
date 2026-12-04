type Bin = { mean_forecast: number; observed_freq: number; n: number };
export default function Reliability({ bins }: { bins: Bin[] }) {
  const S = 220, P = 30;
  const sx = (v: number) => P + v * (S - P - 8), sy = (v: number) => S - P - v * (S - P - 8);
  return (
    <svg viewBox={`0 0 ${S} ${S}`} width="100%" style={{ maxWidth: 260 }} role="img" aria-label="Reliability diagram">
      <rect x={P} y={8} width={S - P - 8} height={S - P - 8} fill="#fbfaf7" stroke="#d9d5cc" />
      <line x1={sx(0)} y1={sy(0)} x2={sx(1)} y2={sy(1)} stroke="#b9b5ac" strokeDasharray="3 3" />
      {[0, 0.5, 1].map((v) => (
        <g key={v}>
          <text x={sx(v)} y={S - 14} fontSize="9" textAnchor="middle" fill="#6b6b66">{v}</text>
          <text x={P - 6} y={sy(v) + 3} fontSize="9" textAnchor="end" fill="#6b6b66">{v}</text>
        </g>
      ))}
      <polyline fill="none" stroke="#161616" strokeWidth="1.4" points={bins.map((b) => `${sx(b.mean_forecast)},${sy(b.observed_freq)}`).join(" ")} />
      {bins.map((b, i) => (
        <circle key={i} cx={sx(b.mean_forecast)} cy={sy(b.observed_freq)} r={Math.min(6, 2 + Math.log10(b.n + 1) * 1.6)} fill="#c8302b" />
      ))}
      <text x={S / 2 + 10} y={S - 2} fontSize="9" textAnchor="middle" fill="#6b6b66">forecast probability</text>
    </svg>
  );
}
