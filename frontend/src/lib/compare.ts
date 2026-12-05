/** Change from `before` to `now` as a whole percentage; null when there's nothing to compare. */
export function pctChange(now: number | undefined, before: number | undefined): number | null {
  if (now === undefined || before === undefined || before === 0) return null;
  return Math.round(((now - before) / before) * 100);
}

export function changeTone(pct: number | null): "up" | "down" | "flat" | "none" {
  if (pct === null) return "none";
  if (pct > 0) return "up";
  if (pct < 0) return "down";
  return "flat";
}
