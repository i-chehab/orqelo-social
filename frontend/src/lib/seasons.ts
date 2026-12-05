/**
 * Holidays and seasons for the calendar, worked out in the browser.
 *
 * - Islamic dates use the Umm al-Qura calendar (Intl "islamic-umalqura").
 *   Countries announce them by moon sighting, so the real day can be a day
 *   off: these are marked approximate.
 * - Easter: Western (Gregorian) and Orthodox (Julian) computus.
 * - Fixed national days, from each country's official holiday list.
 *   Days off can move when a holiday falls on a weekend; we show the date
 *   itself, not the day off.
 */

export type SeasonSet = "islamic" | "shopping" | "lb" | "ae" | "sa" | "qa" | "kw" | "bh" | "om" | "eg" | "jo";

export const SEASON_SETS: { id: SeasonSet; label: string }[] = [
  { id: "islamic", label: "Ramadan and Eids" },
  { id: "shopping", label: "Shopping days" },
  { id: "lb", label: "Lebanon" },
  { id: "ae", label: "UAE" },
  { id: "sa", label: "Saudi Arabia" },
  { id: "qa", label: "Qatar" },
  { id: "kw", label: "Kuwait" },
  { id: "bh", label: "Bahrain" },
  { id: "om", label: "Oman" },
  { id: "eg", label: "Egypt" },
  { id: "jo", label: "Jordan" },
];

export interface Season {
  key: string;
  /** English; translate with t(). */
  title: string;
  start: string; // YYYY-MM-DD
  end: string;
  set: SeasonSet;
  /** Moon-sighting dates: may be a day off. */
  approx?: boolean;
}

const pad = (n: number) => String(n).padStart(2, "0");
const iso = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const addDays = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const ymd = (y: number, m: number, d: number) => `${y}-${pad(m)}-${pad(d)}`;

/** Western Easter Sunday (anonymous Gregorian algorithm). */
export function westernEaster(y: number): Date {
  const a = y % 19, b = Math.floor(y / 100), c = y % 100, d = Math.floor(b / 4), e = b % 4;
  const f = Math.floor((b + 8) / 25), g = Math.floor((b - f + 1) / 3);
  const h = (19 * a + b - d - g + 15) % 30, i = Math.floor(c / 4), k = c % 4;
  const l = (32 + 2 * e + 2 * i - h - k) % 7, m = Math.floor((a + 11 * h + 22 * l) / 451);
  const month = Math.floor((h + l - 7 * m + 114) / 31), day = ((h + l - 7 * m + 114) % 31) + 1;
  return new Date(y, month - 1, day);
}

/** Orthodox Easter Sunday, as a Gregorian date (valid 1900–2099). */
export function orthodoxEaster(y: number): Date {
  const a = y % 4, b = y % 7, c = y % 19;
  const d = (19 * c + 15) % 30, e = (2 * a + 4 * b - d + 34) % 7;
  const month = Math.floor((d + e + 114) / 31), day = ((d + e + 114) % 31) + 1;
  return new Date(y, month - 1, day + 13); // Julian -> Gregorian, 20th–21st century
}

/** Nth weekday (0 = Sunday) of a month; n = 1.. */
function nthWeekday(y: number, month: number, weekday: number, n: number): Date {
  const first = new Date(y, month - 1, 1);
  return new Date(y, month - 1, 1 + ((weekday - first.getDay() + 7) % 7) + 7 * (n - 1));
}

let hijriFmt: Intl.DateTimeFormat | null = null;
/** Umm al-Qura month and day of a Gregorian date, or null if the browser lacks it. */
export function hijri(d: Date): { month: number; day: number } | null {
  try {
    hijriFmt ??= new Intl.DateTimeFormat("en-u-ca-islamic-umalqura-nu-latn", { day: "numeric", month: "numeric" });
    const parts = hijriFmt.formatToParts(d);
    const month = Number(parts.find((p) => p.type === "month")?.value);
    const day = Number(parts.find((p) => p.type === "day")?.value);
    return month && day ? { month, day } : null;
  } catch {
    return null;
  }
}

const ISLAMIC: { month: number; day: number; title: string; days: number; only?: SeasonSet }[] = [
  { month: 1, day: 1, title: "Hijri New Year", days: 1 },
  { month: 1, day: 10, title: "Ashura", days: 1, only: "lb" },
  { month: 3, day: 12, title: "Prophet's Birthday", days: 1 },
  { month: 10, day: 1, title: "Eid al-Fitr", days: 3 },
  { month: 12, day: 9, title: "Arafat Day", days: 1 },
  { month: 12, day: 10, title: "Eid al-Adha", days: 3 },
];

function islamicSeasons(y: number, sets: Set<SeasonSet>): Season[] {
  const out: Season[] = [];
  const start = new Date(y, 0, 1);
  for (let i = 0; i < 366; i++) {
    const d = addDays(start, i);
    if (d.getFullYear() !== y) break;
    const h = hijri(d);
    if (!h) return [];
    if (sets.has("islamic") && h.month === 9 && h.day === 1) {
      // Ramadan runs until the day before 1 Shawwal.
      let end = d;
      for (let j = 28; j <= 30; j++) {
        const n = hijri(addDays(d, j));
        if (n && n.month === 10 && n.day === 1) { end = addDays(d, j - 1); break; }
      }
      out.push({ key: `ramadan-${y}`, title: "Ramadan", start: iso(d), end: iso(end), set: "islamic", approx: true });
    }
    for (const e of ISLAMIC) {
      if (h.month !== e.month || h.day !== e.day) continue;
      const set = e.only ?? "islamic";
      if (!sets.has(set)) continue;
      out.push({ key: `${e.title}-${y}`, title: e.title, start: iso(d), end: iso(addDays(d, e.days - 1)), set, approx: true });
    }
  }
  return out;
}

type Fixed = [month: number, day: number, title: string, days?: number];
const FIXED: Partial<Record<SeasonSet, Fixed[]>> = {
  lb: [[1, 1, "New Year's Day"], [1, 6, "Armenian Christmas"], [2, 9, "St Maroun's Day"],
    [2, 14, "Rafic Hariri Memorial Day"], [3, 25, "Annunciation Day"], [5, 1, "Labour Day"],
    [8, 15, "Assumption Day"], [11, 22, "Lebanese Independence Day"], [12, 25, "Christmas"]],
  ae: [[12, 1, "UAE Commemoration Day"], [12, 2, "UAE National Day", 2]],
  sa: [[2, 22, "Saudi Founding Day"], [9, 23, "Saudi National Day"]],
  qa: [[12, 18, "Qatar National Day"]],
  kw: [[2, 25, "Kuwait National Day"], [2, 26, "Kuwait Liberation Day"]],
  bh: [[12, 16, "Bahrain National Day", 2]],
  om: [[11, 20, "Oman National Day", 2]],
  eg: [[1, 7, "Coptic Christmas"], [1, 25, "January 25 Revolution Day"], [4, 25, "Sinai Liberation Day"],
    [6, 30, "June 30 Revolution Day"], [7, 23, "July 23 Revolution Day"], [10, 6, "Armed Forces Day"]],
  jo: [[5, 25, "Jordan Independence Day"]],
  shopping: [[2, 14, "Valentine's Day"], [3, 21, "Mother's Day"], [11, 11, "Singles' Day"], [12, 31, "New Year's Eve"]],
};

function fixedSeasons(y: number, sets: Set<SeasonSet>): Season[] {
  const out: Season[] = [];
  for (const set of sets) {
    for (const [m, d, title, days = 1] of FIXED[set] ?? []) {
      const start = new Date(y, m - 1, d);
      out.push({ key: `${set}-${title}-${y}`, title, start: ymd(y, m, d), end: iso(addDays(start, days - 1)), set });
    }
  }
  if (sets.has("lb")) {
    const we = westernEaster(y), oe = orthodoxEaster(y);
    out.push({ key: `lb-wgf-${y}`, title: "Good Friday", start: iso(addDays(we, -2)), end: iso(addDays(we, -2)), set: "lb" });
    out.push({ key: `lb-we-${y}`, title: "Easter", start: iso(we), end: iso(addDays(we, 1)), set: "lb" });
    if (iso(oe) !== iso(we)) {
      out.push({ key: `lb-ogf-${y}`, title: "Orthodox Good Friday", start: iso(addDays(oe, -2)), end: iso(addDays(oe, -2)), set: "lb" });
      out.push({ key: `lb-oe-${y}`, title: "Orthodox Easter", start: iso(oe), end: iso(addDays(oe, 1)), set: "lb" });
    }
  }
  if (sets.has("eg")) {
    const sham = addDays(orthodoxEaster(y), 1);
    out.push({ key: `eg-sham-${y}`, title: "Sham el-Nessim", start: iso(sham), end: iso(sham), set: "eg" });
  }
  if (sets.has("qa")) {
    const sport = nthWeekday(y, 2, 2, 2); // second Tuesday of February
    out.push({ key: `qa-sport-${y}`, title: "Qatar National Sport Day", start: iso(sport), end: iso(sport), set: "qa" });
  }
  if (sets.has("shopping")) {
    const friday = addDays(nthWeekday(y, 11, 4, 4), 1); // day after the 4th Thursday of November
    out.push({ key: `shop-wf-${y}`, title: "White Friday / Black Friday", start: iso(friday), end: iso(friday), set: "shopping" });
  }
  return out;
}

const cache = new Map<string, Season[]>();

/** Seasons of the chosen sets that touch [from, to] (YYYY-MM-DD, inclusive). */
export function seasonsBetween(from: string, to: string, chosen: SeasonSet[]): Season[] {
  if (!chosen.length) return [];
  const sets = new Set(chosen);
  const out: Season[] = [];
  for (let y = Number(from.slice(0, 4)); y <= Number(to.slice(0, 4)); y++) {
    const key = `${y}:${[...sets].sort().join(",")}`;
    if (!cache.has(key)) cache.set(key, [...islamicSeasons(y, sets), ...fixedSeasons(y, sets)]);
    out.push(...cache.get(key)!.filter((s) => s.start <= to && s.end >= from));
  }
  return out.sort((a, b) => a.start.localeCompare(b.start) || a.title.localeCompare(b.title));
}

/** Seasons covering each day, keyed YYYY-MM-DD. */
export function seasonsByDay(seasons: Season[], days: string[]): Map<string, Season[]> {
  const out = new Map<string, Season[]>();
  for (const day of days) {
    const here = seasons.filter((s) => s.start <= day && day <= s.end);
    if (here.length) out.set(day, here);
  }
  return out;
}
