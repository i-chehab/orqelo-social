import { intlLocale } from "../i18n";
import { fromWallTime, timeZone, wallTime } from "./tz";

/** Date helpers. Instants (ISO strings) are shown and entered in the business
 *  time zone (lib/tz). Calendar dates are plain Dates used only for their
 *  local year/month/day, so they never shift between zones. */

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

const pad = (n: number) => String(n).padStart(2, "0");

/** Value for <input type="datetime-local"> from an ISO string, in the business zone. */
export function toLocalInput(iso: string | null, tz = timeZone.value): string {
  if (!iso) return "";
  const w = wallTime(iso, tz);
  return `${w.y}-${pad(w.m)}-${pad(w.d)}T${pad(w.hh)}:${pad(w.mm)}`;
}

/** ISO (UTC) string from a datetime-local value read in the business zone, or null. */
export function fromLocalInput(value: string, tz = timeZone.value): string | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(value);
  if (!m) return null;
  const [y, mo, d, hh, mm] = m.slice(1).map(Number);
  return fromWallTime({ y, m: mo, d, hh, mm }, tz).toISOString();
}

// Formatters follow the UI language and the business zone (both reactive).
const fmt = (opts: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(intlLocale(), opts);
const fmtTz = (opts: Intl.DateTimeFormatOptions) => fmt({ ...opts, timeZone: timeZone.value });

export const fmtTime = (iso: string) => fmtTz({ hour: "2-digit", minute: "2-digit" }).format(new Date(iso));
export const fmtDateTime = (iso: string) => fmtTz({ dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));
export const fmtMonth = (d: Date) => fmt({ month: "long", year: "numeric" }).format(d);
export const fmtWeekday = (d: Date, style: "short" | "long" = "short") => fmt({ weekday: style }).format(d);
