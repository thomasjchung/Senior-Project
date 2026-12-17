export const SERIES_COLORS = ["#3b82f6", "#f59e0b", "#22c55e", "#a855f7", "#ec4899", "#06b6d4", "#94a3b8"];

export function num(v: number | null | undefined, decimals = 2, signed = false): string {
  if (v == null || Number.isNaN(v)) return "–";
  const s = v.toFixed(decimals);
  return signed && v > 0 ? `+${s}` : s;
}

export function pct(v: number | null | undefined, decimals = 1, signed = true): string {
  return v == null ? "–" : `${num(v, decimals, signed)}%`;
}

export function tone(v: number | null | undefined, neutral = 0): string {
  if (v == null) return "var(--color-text)";
  return v > neutral ? "var(--color-green)" : v < neutral ? "var(--color-red)" : "var(--color-text)";
}
