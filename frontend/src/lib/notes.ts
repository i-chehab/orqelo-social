import type { CalendarNote } from "../api";

/** Notes covering each calendar day, keyed YYYY-MM-DD (as lib/tz calendarKey). */
export function notesByDay(notes: CalendarNote[], days: string[]): Map<string, CalendarNote[]> {
  const out = new Map<string, CalendarNote[]>();
  for (const day of days) {
    // ISO dates compare correctly as strings
    const here = notes.filter((n) => n.start_date <= day && day <= n.end_date);
    if (here.length) out.set(day, here);
  }
  return out;
}

/** Where a day sits in a note, for rounded ends of the bar. */
export function notePart(n: CalendarNote, day: string): "single" | "start" | "end" | "middle" {
  if (n.start_date === n.end_date) return "single";
  if (day === n.start_date) return "start";
  if (day === n.end_date) return "end";
  return "middle";
}
