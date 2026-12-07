import type { ReactNode } from "react";

import { num } from "./format";

export function Section({ title, subtitle, children }: { title: string; subtitle?: ReactNode; children: ReactNode }) {
  return (
    <section style={{ marginBottom: "28px" }}>
      <h3 style={{ fontSize: "14px", fontWeight: 600, margin: "0 0 4px" }}>{title}</h3>
      {subtitle && <p style={{ fontSize: "12px", color: "var(--color-muted)", margin: "0 0 10px", lineHeight: 1.5, maxWidth: "860px" }}>{subtitle}</p>}
      {children}
    </section>
  );
}

export function Card({ label, value, color, hint }: { label: string; value: string; color?: string; hint?: string }) {
  return (
    <div style={{ background: "var(--color-surface)", border: "1px solid var(--color-border)", borderRadius: "6px", padding: "10px 12px", minWidth: "140px" }}>
      <div style={{ fontSize: "11px", color: "var(--color-muted)", marginBottom: "4px" }}>{label}</div>
      <div style={{ fontSize: "16px", fontWeight: 600, color: color ?? "var(--color-text)" }}>{value}</div>
      {hint && <div style={{ fontSize: "11px", color: "var(--color-muted)", marginTop: "3px" }}>{hint}</div>}
    </div>
  );
}

export function Cards({ children }: { children: ReactNode }) {
  return <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", marginBottom: "12px" }}>{children}</div>;
}

export interface Column<T> {
  label: string;
  render: (row: T) => ReactNode;
  align?: "left" | "right";
  title?: string;
}

export function Table<T>({ columns, rows, highlight }: { columns: Column<T>[]; rows: T[]; highlight?: (row: T) => boolean }) {
  const cell: React.CSSProperties = { padding: "5px 10px", borderBottom: "1px solid var(--color-border)", whiteSpace: "nowrap" };
  return (
    <div style={{ overflowX: "auto", border: "1px solid var(--color-border)", borderRadius: "6px" }}>
      <table style={{ borderCollapse: "collapse", width: "100%", fontSize: "12px", fontVariantNumeric: "tabular-nums" }}>
        <thead>
          <tr style={{ background: "var(--color-surface)" }}>
            {columns.map((c) => (
              <th key={c.label} title={c.title} style={{ ...cell, textAlign: c.align ?? "right", color: "var(--color-muted)", fontWeight: 500 }}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} style={{ background: highlight?.(r) ? "rgba(59,130,246,0.12)" : undefined }}>
              {columns.map((c) => (
                <td key={c.label} style={{ ...cell, textAlign: c.align ?? "right" }}>{c.render(r)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Horizontal bars for a ranked list (feature or parameter importance). */
export function Bars({ items, format = (v) => num(v, 3) }: {
  items: { label: string; value: number; title?: string }[];
  format?: (v: number) => string;
}) {
  const max = Math.max(...items.map((i) => Math.abs(i.value)), 1e-9);
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(120px, 180px) 1fr 64px", gap: "4px 10px", fontSize: "12px", maxWidth: "720px" }}>
      {items.map((it) => (
        <div key={it.label} style={{ display: "contents" }} title={it.title}>
          <span style={{ color: "var(--color-muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{it.label}</span>
          <div style={{ background: "var(--color-surface)", borderRadius: "3px", height: "14px", alignSelf: "center" }}>
            <div style={{
              width: `${(Math.abs(it.value) / max) * 100}%`, height: "100%", borderRadius: "3px",
              background: it.value >= 0 ? "var(--color-accent)" : "var(--color-red)",
            }} />
          </div>
          <span style={{ textAlign: "right", fontVariantNumeric: "tabular-nums" }}>{format(it.value)}</span>
        </div>
      ))}
    </div>
  );
}

export function Note({ children }: { children: ReactNode }) {
  return (
    <div style={{ fontSize: "12px", color: "var(--color-muted)", background: "var(--color-surface)", border: "1px solid var(--color-border)", borderRadius: "6px", padding: "10px 12px", lineHeight: 1.55, maxWidth: "860px" }}>
      {children}
    </div>
  );
}
