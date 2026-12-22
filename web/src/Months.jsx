import { useState } from "react";
import { count } from "./api.js";

const W = 640, H = 200, LEFT = 40, BOTTOM = 24, TOP = 12;
const label = (m, year) =>
  new Date(`${m}-01T00:00`).toLocaleDateString("en-IN", { month: "short", ...(year && { year: "numeric" }) });

export default function Months({ months }) {
  const [hover, setHover] = useState(null);
  const [table, setTable] = useState(false);
  const most = Math.max(1, ...months.map((m) => m.high));
  const step = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000].find((s) => most / s <= 4) ?? most;
  const top = Math.ceil(most / step) * step;
  const y = (v) => TOP + (H - TOP - BOTTOM) * (1 - v / top);
  const slot = (W - LEFT) / Math.max(1, months.length);
  const bar = Math.min(24, slot * 0.6);
  const m = hover === null ? null : months[hover];

  return (
    <section className="panel">
      <div className="panel-head">
        <h2>High-risk payments by month</h2>
        <button className="link" onClick={() => setTable(!table)}>{table ? "Show chart" : "Show table"}</button>
      </div>
      {table ? (
        <table className="plain">
          <thead><tr><th>Month</th><th className="num">High risk</th><th className="num">All payments</th></tr></thead>
          <tbody>
            {months.map((r) => (
              <tr key={r.month}><td>{label(r.month, true)}</td>
                <td className="num">{count(r.high)}</td><td className="num">{count(r.payments)}</td></tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="chart">
          <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Column chart of high-risk payments in each month"
            onMouseLeave={() => setHover(null)}>
            {Array.from({ length: top / step + 1 }, (_, i) => i * step).map((v) => (
              <g key={v}>
                <line className={v ? "grid" : "axis"} x1={LEFT} x2={W} y1={y(v)} y2={y(v)} />
                <text x={LEFT - 8} y={y(v) + 4} textAnchor="end">{count(v)}</text>
              </g>
            ))}
            {months.map((r, i) => {
              const x = LEFT + slot * (i + 0.5) - bar / 2;
              const h = y(0) - y(r.high), c = Math.min(4, h);
              return (
                <g key={r.month} onMouseEnter={() => setHover(i)}>
                  <rect x={LEFT + slot * i} y={0} width={slot} height={H} fill="transparent" />
                  <path className={hover === i ? "bar on" : "bar"}
                    d={`M${x},${y(0)}v${c - h}q0,${-c} ${c},${-c}h${bar - 2 * c}q${c},0 ${c},${c}v${h - c}z`} />
                  <text x={x + bar / 2} y={H - 6} textAnchor="middle">{label(r.month)}</text>
                </g>
              );
            })}
          </svg>
          {m && (
            <div className="tip" style={{ left: `${((LEFT + slot * (hover + 0.5)) / W) * 100}%`, top: `${(y(m.high) / H) * 100}%` }}>
              <strong>{count(m.high)}</strong> high risk
              <span>{label(m.month, true)}, {count(m.payments)} payments</span>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
