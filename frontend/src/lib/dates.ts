import { intlLocale } from "../i18n";

/** Date helpers. Everything is shown in the browser's local time zone. */

export function startOfMonth(d: Date): Date {
  return new Date(d.getFullYear(), d.getMonth(), 1);
}

export function addMonths(d: Date, n: number): Date {
  return new Date(d.getFullYear(), d.getMonth() + n, 1);
}

export function sameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
}

/**
 * The 6x7 grid of days shown for a month, weeks starting on `weekStart`
 * (0 = Sunday, 1 = Monday).
 */
export function monthGrid(month: Date, weekStart = 1): Date[] {
  const first = startOfMonth(month);
  const offset = (first.getDay() - weekStart + 7) % 7;
  const start = new Date(first.getFullYear(), first.getMonth(), 1 - offset);
  return Array.from({ length: 42 }, (_, i) => new Date(start.getFullYear(), start.getMonth(), start.getDate() + i));
}

/** Value for <input type="datetime-local"> from an ISO string, in local time. */
export function toLocalInput(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** ISO (UTC) string from a datetime-local value, or null when empty. */
export function fromLocalInput(value: string): string | null {
  return value ? new Date(value).toISOString() : null;
}

// Formatters follow the UI language (reactive through intlLocale()).
const fmt = (opts: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(intlLocale(), opts);

export const fmtTime = (iso: string) => fmt({ hour: "2-digit", minute: "2-digit" }).format(new Date(iso));
export const fmtDateTime = (iso: string) => fmt({ dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));
export const fmtMonth = (d: Date) => fmt({ month: "long", year: "numeric" }).format(d);
export const fmtWeekday = (d: Date, style: "short" | "long" = "short") => fmt({ weekday: style }).format(d);
