import { afterEach, describe, expect, it } from "vitest";
import { fmtTime, fromLocalInput, toLocalInput } from "../lib/dates";
import { calendarKey, dayKey, fromWallTime, sameTimeOnDay, setTimeZone, startOfDayIn, todayIn, wallTime } from "../lib/tz";

afterEach(() => setTimeZone(null));

describe("business time zone", () => {
  it("reads and writes datetime-local values in the business zone", () => {
    setTimeZone("Asia/Beirut");               // UTC+2 in December
    expect(fromLocalInput("2026-12-20T18:30")).toBe("2026-12-20T16:30:00.000Z");
    expect(toLocalInput("2026-12-20T16:30:00Z")).toBe("2026-12-20T18:30");
    setTimeZone("Asia/Dubai");                // UTC+4
    expect(fromLocalInput("2026-12-20T18:30")).toBe("2026-12-20T14:30:00.000Z");
  });

  it("handles daylight saving changes", () => {
    // New York: 2026-03-08 02:00 -> 03:00 (spring forward); 2026-11-01 02:00 -> 01:00
    expect(fromWallTime({ y: 2026, m: 3, d: 8, hh: 1, mm: 30 }, "America/New_York").toISOString()).toBe("2026-03-08T06:30:00.000Z");
    expect(fromWallTime({ y: 2026, m: 3, d: 8, hh: 3, mm: 30 }, "America/New_York").toISOString()).toBe("2026-03-08T07:30:00.000Z");
    expect(fromWallTime({ y: 2026, m: 7, d: 1, hh: 12, mm: 0 }, "America/New_York").toISOString()).toBe("2026-07-01T16:00:00.000Z");
    const w = wallTime("2026-11-01T06:30:00Z", "America/New_York"); // first 01:30
    expect([w.hh, w.mm]).toEqual([1, 30]);
  });

  it("puts a late-evening UTC post on the right business day", () => {
    // 23:30 UTC on Dec 31 is already Jan 1 in Beirut
    expect(dayKey("2026-12-31T23:30:00Z", "Asia/Beirut")).toBe("2027-01-01");
    expect(dayKey("2026-12-31T23:30:00Z", "America/New_York")).toBe("2026-12-31");
    expect(calendarKey(new Date(2027, 0, 1))).toBe("2027-01-01");
  });

  it("day boundaries and today follow the zone", () => {
    expect(startOfDayIn(new Date(2026, 11, 20), "Asia/Beirut").toISOString()).toBe("2026-12-19T22:00:00.000Z");
    const now = new Date("2026-12-31T23:30:00Z");
    expect(calendarKey(todayIn("Asia/Beirut", now))).toBe("2027-01-01");
    expect(calendarKey(todayIn("UTC", now))).toBe("2026-12-31");
  });

  it("formats times in the zone and ignores unknown zones", () => {
    setTimeZone("Asia/Beirut");
    expect(fmtTime("2026-12-20T16:30:00Z")).toMatch(/06:30\s?PM|18:30/);
    setTimeZone("Not/AZone");
    expect(toLocalInput("2026-12-20T16:30:00Z")).toBe(toLocalInput("2026-12-20T16:30:00Z", Intl.DateTimeFormat().resolvedOptions().timeZone));
  });
});


describe("moving a post to another day", () => {
  it("keeps the wall-clock time in the business zone, across DST", () => {
    // 18:30 Beirut on Dec 20 -> Dec 24 at 18:30 Beirut
    expect(sameTimeOnDay("2026-12-20T16:30:00Z", new Date(2026, 11, 24), "Asia/Beirut").toISOString())
      .toBe("2026-12-24T16:30:00.000Z");
    // 09:00 New York before the March change stays 09:00 after it (UTC shifts by an hour)
    expect(sameTimeOnDay("2026-03-06T14:00:00Z", new Date(2026, 2, 10), "America/New_York").toISOString())
      .toBe("2026-03-10T13:00:00.000Z");
  });
});
