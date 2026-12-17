import { useEffect, useRef } from "react";
import { createChart, LineSeries, type UTCTimestamp } from "lightweight-charts";
import type { EquityPoint } from "../../types/backtest";
import { SERIES_COLORS, num } from "./format";

export interface Series {
  label: string;
  points: EquityPoint[];
  color?: string;
}

/** Several equity curves on one chart, as % return from each curve's start. */
export function EquityChart({ series, height = 260 }: { series: Series[]; height?: number }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!ref.current) return;
    const chart = createChart(ref.current, {
      layout: { background: { color: "#0f1117" }, textColor: "#94a3b8" },
      grid: { vertLines: { color: "#1e2130" }, horzLines: { color: "#1e2130" } },
      rightPriceScale: { borderColor: "#2a2d3e" },
      timeScale: { borderColor: "#2a2d3e" },
      localization: { priceFormatter: (v: number) => `${v.toFixed(1)}%` },
      width: ref.current.clientWidth,
      height,
    });
    series.forEach((s, i) => {
      if (!s.points.length) return;
      const line = chart.addSeries(LineSeries, { color: s.color ?? SERIES_COLORS[i % SERIES_COLORS.length], lineWidth: 2, title: s.label });
      const start = s.points[0].equity;
      line.setData(s.points.map((p) => ({ time: p.t as UTCTimestamp, value: (p.equity / start - 1) * 100 })));
    });
    chart.timeScale().fitContent();
    const observer = new ResizeObserver(() => ref.current && chart.applyOptions({ width: ref.current.clientWidth }));
    observer.observe(ref.current);
    return () => {
      observer.disconnect();
      chart.remove();
    };
  }, [series, height]);

  return (
    <div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "12px", fontSize: "11px", marginBottom: "6px" }}>
        {series.map((s, i) => (
          <span key={s.label} style={{ display: "flex", alignItems: "center", gap: "5px", color: "var(--color-muted)" }}>
            <span style={{ width: "10px", height: "3px", background: s.color ?? SERIES_COLORS[i % SERIES_COLORS.length] }} />
            {s.label}
          </span>
        ))}
      </div>
      <div ref={ref} style={{ width: "100%", height, border: "1px solid var(--color-border)", borderRadius: "6px", overflow: "hidden" }} />
    </div>
  );
}

/**
 * A small line chart of y against ordered x labels (e.g. mean R as one
 * parameter is swept), with a zero line and the base value marked.
 */
export function SweepChart({ points, title, width = 260, height = 120 }: {
  points: { x: string; y: number | null; base?: boolean; note?: string }[];
  title: string;
  width?: number;
  height?: number;
}) {
  const pad = { l: 34, r: 8, t: 18, b: 22 };
  const ys = points.map((p) => p.y).filter((y): y is number => y != null);
  const lo = Math.min(0, ...ys);
  const hi = Math.max(0, ...ys);
  const span = hi - lo || 1;
  const x = (i: number) => pad.l + (points.length > 1 ? (i / (points.length - 1)) * (width - pad.l - pad.r) : 0);
  const y = (v: number) => pad.t + (1 - (v - lo) / span) * (height - pad.t - pad.b);
  const path = points
    .map((p, i) => (p.y == null ? null : `${x(i)},${y(p.y)}`))
    .filter(Boolean)
    .join(" ");

  return (
    <svg width={width} height={height} style={{ background: "var(--color-surface)", border: "1px solid var(--color-border)", borderRadius: "6px" }}>
      <text x={pad.l} y={12} fontSize="11" fill="#e2e8f0">{title}</text>
      <line x1={pad.l} x2={width - pad.r} y1={y(0)} y2={y(0)} stroke="#475569" strokeDasharray="3 3" />
      <text x={pad.l - 4} y={y(hi) + 4} fontSize="9" fill="#64748b" textAnchor="end">{num(hi, 2)}</text>
      <text x={pad.l - 4} y={y(lo) + 4} fontSize="9" fill="#64748b" textAnchor="end">{num(lo, 2)}</text>
      <polyline points={path} fill="none" stroke="#3b82f6" strokeWidth="2" />
      {points.map((p, i) => p.y != null && (
        <circle key={i} cx={x(i)} cy={y(p.y)} r={p.base ? 4 : 2.5} fill={p.base ? "#f59e0b" : "#3b82f6"}>
          <title>{`${p.x}: ${num(p.y, 3)}${p.note ? ` (${p.note})` : ""}${p.base ? " — midterm value" : ""}`}</title>
        </circle>
      ))}
      {points.map((p, i) => (i === 0 || i === points.length - 1 || p.base) && (
        <text key={`l${i}`} x={x(i)} y={height - 6} fontSize="9" fill={p.base ? "#f59e0b" : "#64748b"} textAnchor="middle">{p.x}</text>
      ))}
    </svg>
  );
}
