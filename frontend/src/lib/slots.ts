import { intlLocale } from "../i18n";
import type { QueueSlot } from "../api";

export const WEEKDAYS = [0, 1, 2, 3, 4, 5, 6];

export function weekdayName(i: number, style: "short" | "long" = "long"): string {
  // 2024-01-01 was a Monday, so day i of that week is weekday i (0 = Monday).
  return new Intl.DateTimeFormat(intlLocale(), { weekday: style }).format(new Date(2024, 0, 1 + i));
}

export const hhmm = (t: string) => t.slice(0, 5);

/** Group slots by weekday, times sorted. */
export function byWeekday(slots: QueueSlot[]): Record<number, string[]> {
  const out: Record<number, string[]> = {};
  for (const d of WEEKDAYS) out[d] = [];
  for (const s of slots) out[s.weekday].push(hhmm(s.time));
  for (const d of WEEKDAYS) out[d] = [...new Set(out[d])].sort();
  return out;
}

export function toSlots(grid: Record<number, string[]>, timezone: string): QueueSlot[] {
  return WEEKDAYS.flatMap((weekday) => grid[weekday].map((time) => ({ weekday, time, timezone })));
}
