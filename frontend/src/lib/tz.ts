import { ref } from "vue";

/** Times are shown and entered in the business's time zone (from Orqelo),
 *  falling back to the browser's. */
export const browserTimeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
export const timeZone = ref<string>(browserTimeZone);

export function isValidTimeZone(name: string): boolean {
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: name });
    return true;
  } catch {
    return false;
  }
}

/** Use this IANA zone for the whole UI; "" or an unknown zone means the browser's. */
export function setTimeZone(name: string | null | undefined) {
  timeZone.value = name && isValidTimeZone(name) ? name : browserTimeZone;
}

export interface WallTime { y: number; m: number; d: number; hh: number; mm: number; ss: number }

const partsFmt = new Map<string, Intl.DateTimeFormat>();
function formatterFor(tz: string) {
  let f = partsFmt.get(tz);
  if (!f) {
    f = new Intl.DateTimeFormat("en-US", {
      timeZone: tz, hourCycle: "h23",
      year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
    });
    partsFmt.set(tz, f);
  }
  return f;
}

/** The wall-clock date and time of an instant in a zone. */
export function wallTime(at: Date | string | number, tz = timeZone.value): WallTime {
  const p: Record<string, number> = {};
  for (const x of formatterFor(tz).formatToParts(new Date(at))) if (x.type !== "literal") p[x.type] = Number(x.value);
  return { y: p.year, m: p.month, d: p.day, hh: p.hour % 24, mm: p.minute, ss: p.second };
}

/** Offset of a zone from UTC at an instant, in ms (Beirut in winter: +2 h). */
function offsetAt(ms: number, tz: string): number {
  const w = wallTime(ms, tz);
  return Date.UTC(w.y, w.m - 1, w.d, w.hh, w.mm, w.ss) - Math.floor(ms / 1000) * 1000;
}

/** The instant when the wall clock in `tz` shows this date and time. In a
 *  spring-forward gap it lands after the gap; in a fall-back hour, on the first one. */
export function fromWallTime(w: Omit<WallTime, "ss"> & { ss?: number }, tz = timeZone.value): Date {
  const guess = Date.UTC(w.y, w.m - 1, w.d, w.hh, w.mm, w.ss ?? 0);
  let t = guess - offsetAt(guess, tz);
  t = guess - offsetAt(t, tz); // second pass: right offset across a DST change
  return new Date(t);
}

const pad = (n: number) => String(n).padStart(2, "0");

/** "YYYY-MM-DD" of an instant in the zone. */
export function dayKey(at: Date | string, tz = timeZone.value): string {
  const w = wallTime(at, tz);
  return `${w.y}-${pad(w.m)}-${pad(w.d)}`;
}

/** "YYYY-MM-DD" of a calendar date (a Date used only for its local Y/M/D). */
export function calendarKey(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** Today in the zone, as a calendar date. */
export function todayIn(tz = timeZone.value, now = new Date()): Date {
  const w = wallTime(now, tz);
  return new Date(w.y, w.m - 1, w.d);
}

/** The instant a calendar day starts in the zone. */
export function startOfDayIn(d: Date, tz = timeZone.value): Date {
  return fromWallTime({ y: d.getFullYear(), m: d.getMonth() + 1, d: d.getDate(), hh: 0, mm: 0 }, tz);
}

/** The same wall-clock time as `iso`, on another calendar day, in the zone. */
export function sameTimeOnDay(iso: string, day: Date, tz = timeZone.value): Date {
  const w = wallTime(iso, tz);
  return fromWallTime({ y: day.getFullYear(), m: day.getMonth() + 1, d: day.getDate(), hh: w.hh, mm: w.mm, ss: w.ss }, tz);
}
