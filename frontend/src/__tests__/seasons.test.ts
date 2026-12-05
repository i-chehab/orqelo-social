import { describe, expect, it } from "vitest";
import { orthodoxEaster, seasonsBetween, seasonsByDay, westernEaster } from "../lib/seasons";

const iso = (d: Date) => d.toISOString().slice(0, 10);
const find = (list: { title: string; start: string; end: string }[], title: string) => list.find((s) => s.title === title);

describe("seasons", () => {
  it("computes Easter", () => {
    expect([westernEaster(2026), orthodoxEaster(2026)].map((d) => d.toDateString()))
      .toEqual(["Sun Apr 05 2026", "Sun Apr 12 2026"]);
    expect(westernEaster(2025).toDateString()).toBe(orthodoxEaster(2025).toDateString()); // same day in 2025
    expect(orthodoxEaster(2027).toDateString()).toBe("Sun May 02 2027");
  });
  it("finds Umm al-Qura dates, marked approximate", () => {
    const s = seasonsBetween("2026-01-01", "2026-12-31", ["islamic"]);
    expect(find(s, "Ramadan")).toMatchObject({ start: "2026-02-18", end: "2026-03-19", approx: true });
    expect(find(s, "Eid al-Adha")).toMatchObject({ start: "2026-05-27", end: "2026-05-29" });
    expect(find(s, "Ashura")).toBeUndefined(); // only with Lebanon
  });
  it("adds fixed and computed national days", () => {
    const s = seasonsBetween("2026-11-01", "2026-12-31", ["om", "ae", "shopping"]);
    expect(find(s, "Oman National Day")).toMatchObject({ start: "2026-11-20", end: "2026-11-21" });
    expect(find(s, "UAE National Day")).toMatchObject({ start: "2026-12-02", end: "2026-12-03" });
    expect(find(s, "White Friday / Black Friday")?.start).toBe("2026-11-27");
    expect(seasonsBetween("2026-04-01", "2026-04-30", ["eg"]).map((x) => x.title)).toContain("Sham el-Nessim");
  });
  it("maps to days and does nothing without sets", () => {
    expect(seasonsBetween("2026-01-01", "2026-12-31", [])).toEqual([]);
    const s = seasonsBetween("2026-03-01", "2026-03-31", ["islamic"]);
    const m = seasonsByDay(s, ["2026-03-19", "2026-03-20"]);
    expect(m.get("2026-03-19")!.map((x) => x.title)).toEqual(["Ramadan"]);
    expect(m.get("2026-03-20")!.map((x) => x.title)).toEqual(["Eid al-Fitr"]);
    expect(iso(new Date(Date.UTC(2026, 0, 1)))).toBe("2026-01-01");
  });
});
