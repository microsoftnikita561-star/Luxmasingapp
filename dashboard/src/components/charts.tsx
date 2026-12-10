// Small dependency-free SVG charts. They only plot the points they are given.
import { useRef, useState, type ReactNode } from "react";

export const SERIES = ["#338ced", "#e76624", "#00a888", "#d28e05"]; // fixed categorical order (dark-surface steps)

export interface Series {
  label: string;
  points: { x: number; y: number }[];
}

function niceTicks(min: number, max: number, count = 4): number[] {
  if (!(max > min)) return [min];
  const span = max - min;
  const step0 = span / count;
  const mag = Math.pow(10, Math.floor(Math.log10(step0)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= count) ?? step0;
  const out: number[] = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
}

function Legend({ items }: { items: string[] }) {
  if (items.length < 2) return null;
  return (
    <div className="legend">
      {items.map((l, i) => (
        <span key={l} className="legend-item">
          <span className="legend-swatch" style={{ background: SERIES[i % SERIES.length] }} />
          {l}
        </span>
      ))}
    </div>
  );
}

const W = 640;

/** Keep the tooltip inside the chart: anchor it left/centre/right depending on position. */
function tipStyle(f: number): React.CSSProperties {
  return { left: `${f * 100}%`, transform: f > 0.7 ? "translateX(calc(-100% - 8px))" : f < 0.3 ? "translateX(8px)" : "translateX(-50%)" };
}
const M = { l: 48, r: 16, t: 12, b: 28 };

/** Multi-series line chart over a numeric (e.g. time) x axis with a crosshair tooltip. */
export function LineChart(props: {
  series: Series[];
  height?: number;
  xFormat: (x: number) => string;
  yFormat: (y: number) => string;
  title: string;
  yMinZero?: boolean;
}) {
  const H = props.height ?? 220;
  const ref = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const all = props.series.flatMap((s) => s.points);
  const xs = Array.from(new Set(all.map((p) => p.x))).sort((a, b) => a - b);
  if (!all.length) return null;
  let x0 = Math.min(...all.map((p) => p.x));
  let x1 = Math.max(...all.map((p) => p.x));
  if (x0 === x1) {
    x0 -= 1;
    x1 += 1;
  }
  let y0 = props.yMinZero ? 0 : Math.min(...all.map((p) => p.y));
  let y1 = Math.max(...all.map((p) => p.y));
  if (y0 === y1) {
    y0 = y0 - Math.abs(y0 || 1) * 0.1;
    y1 = y1 + Math.abs(y1 || 1) * 0.1;
  } else if (!props.yMinZero) {
    const pad = (y1 - y0) * 0.08;
    y0 -= pad;
    y1 += pad;
  }
  const sx = (x: number) => M.l + ((x - x0) / (x1 - x0)) * (W - M.l - M.r);
  const sy = (y: number) => M.t + (1 - (y - y0) / (y1 - y0)) * (H - M.t - M.b);
  const yt = niceTicks(y0, y1);
  // x tick labels: keep only labels at least ~110 units apart so they never collide
  const xt: number[] = [];
  for (const x of xs) {
    if (!xt.length || sx(x) - sx(xt[xt.length - 1]) >= 110) xt.push(x);
  }
  if (xs.length > 1 && xt[xt.length - 1] !== xs[xs.length - 1]) {
    const close = sx(xs[xs.length - 1]) - sx(xt[xt.length - 1]) < 110;
    if (!close) xt.push(xs[xs.length - 1]);
    else if (xt.length > 1) xt.splice(xt.length - 1, 1, xs[xs.length - 1]);
  }

  const onMove = (e: React.MouseEvent<SVGSVGElement>) => {
    const r = ref.current?.getBoundingClientRect();
    if (!r) return;
    const px = ((e.clientX - r.left) / r.width) * W;
    let best = 0;
    xs.forEach((x, i) => {
      if (Math.abs(sx(x) - px) < Math.abs(sx(xs[best]) - px)) best = i;
    });
    setHover(best);
  };
  const hx = hover !== null ? xs[hover] : null;

  return (
    <figure className="chart">
      <Legend items={props.series.map((s) => s.label)} />
      <div className="chart-box">
        <svg ref={ref} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={props.title} onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
          {yt.map((v) => (
            <g key={v}>
              <line x1={M.l} x2={W - M.r} y1={sy(v)} y2={sy(v)} className="chart-grid" />
              <text x={M.l - 6} y={sy(v)} className="tick" textAnchor="end" dominantBaseline="middle">
                {props.yFormat(v)}
              </text>
            </g>
          ))}
          {xt.map((v, i) => (
            <text key={i} x={sx(v)} y={H - 8} className="tick" textAnchor={i === 0 && xt.length > 1 ? "start" : i === xt.length - 1 && xt.length > 1 ? "end" : "middle"}>
              {props.xFormat(v)}
            </text>
          ))}
          {props.series.map((s, i) => {
            const pts = [...s.points].sort((a, b) => a.x - b.x);
            const d = pts.map((p, k) => `${k ? "L" : "M"}${sx(p.x).toFixed(1)},${sy(p.y).toFixed(1)}`).join("");
            const c = SERIES[i % SERIES.length];
            return (
              <g key={s.label}>
                {pts.length > 1 && <path d={d} fill="none" stroke={c} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />}
                {pts.map((p, k) => (
                  <circle key={k} cx={sx(p.x)} cy={sy(p.y)} r={pts.length > 40 ? 2.5 : 4} fill={c} stroke="var(--chart-surface)" strokeWidth={2} />
                ))}
              </g>
            );
          })}
          {hx !== null && <line x1={sx(hx)} x2={sx(hx)} y1={M.t} y2={H - M.b} className="crosshair" />}
        </svg>
        {hx !== null && (
          <div className="tooltip" style={tipStyle(sx(hx) / W)}>
            <div className="tooltip-title">{props.xFormat(hx)}</div>
            {props.series.map((s, i) => {
              const p = s.points.find((q) => q.x === hx);
              return p ? (
                <div key={s.label} className="tooltip-row">
                  <span className="legend-swatch" style={{ background: SERIES[i % SERIES.length] }} />
                  {s.label}: <b>{props.yFormat(p.y)}</b>
                </div>
              ) : null;
            })}
          </div>
        )}
      </div>
    </figure>
  );
}

/** Stacked bar chart over categorical buckets. */
export function StackedBars(props: {
  buckets: string[];
  stacks: { label: string; values: number[] }[];
  height?: number;
  title: string;
  extra?: (i: number) => ReactNode;
}) {
  const H = props.height ?? 220;
  const [hover, setHover] = useState<number | null>(null);
  const n = props.buckets.length;
  if (!n) return null;
  const totals = props.buckets.map((_, i) => props.stacks.reduce((a, s) => a + s.values[i], 0));
  const ymax = Math.max(1, ...totals);
  const yt = niceTicks(0, ymax);
  const top = Math.max(ymax, yt[yt.length - 1]);
  const sy = (y: number) => M.t + (1 - y / top) * (H - M.t - M.b);
  const band = (W - M.l - M.r) / n;
  const bw = Math.min(56, band * 0.6);
  return (
    <figure className="chart">
      <Legend items={props.stacks.map((s) => s.label)} />
      <div className="chart-box">
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={props.title} onMouseLeave={() => setHover(null)}>
          {yt.map((v) => (
            <g key={v}>
              <line x1={M.l} x2={W - M.r} y1={sy(v)} y2={sy(v)} className="chart-grid" />
              <text x={M.l - 6} y={sy(v)} className="tick" textAnchor="end" dominantBaseline="middle">
                {v}
              </text>
            </g>
          ))}
          {props.buckets.map((b, i) => {
            const cx = M.l + band * i + band / 2;
            let acc = 0;
            return (
              <g key={b} onMouseEnter={() => setHover(i)}>
                <rect x={M.l + band * i} y={M.t} width={band} height={H - M.t - M.b} fill="transparent" />
                {props.stacks.map((s, k) => {
                  const v = s.values[i];
                  if (v <= 0) return null;
                  const yTop = sy(acc + v);
                  const yBot = sy(acc);
                  acc += v;
                  const h = Math.max(0, yBot - yTop - (k > 0 ? 2 : 0));
                  return <rect key={k} x={cx - bw / 2} y={yTop} width={bw} height={h} rx={3} fill={SERIES[k % SERIES.length]} opacity={hover === null || hover === i ? 1 : 0.55} />;
                })}
                {(n <= 12 || i % Math.ceil(n / 8) === 0) && (
                  <text x={cx} y={H - 8} className="tick" textAnchor="middle">
                    {b}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
        {hover !== null && (
          <div className="tooltip" style={tipStyle((M.l + band * hover + band / 2) / W)}>
            <div className="tooltip-title">{props.buckets[hover]}</div>
            {props.stacks.map((s, k) => (
              <div key={s.label} className="tooltip-row">
                <span className="legend-swatch" style={{ background: SERIES[k % SERIES.length] }} />
                {s.label}: <b>{s.values[hover]}</b>
              </div>
            ))}
            {props.extra?.(hover)}
          </div>
        )}
      </div>
    </figure>
  );
}
