import { describe, expect, it } from "vitest";
import { notePart, notesByDay } from "../lib/notes";

const n = (id: number, start_date: string, end_date: string) => ({ id, title: `n${id}`, start_date, end_date, color: "blue" as const });

describe("calendar notes", () => {
  it("places notes on every day they cover, including month edges", () => {
    const m = notesByDay([n(1, "2027-02-27", "2027-03-02"), n(2, "2027-03-01", "2027-03-01")],
      ["2027-02-26", "2027-02-27", "2027-03-01", "2027-03-02", "2027-03-03"]);
    expect(m.get("2027-02-26")).toBeUndefined();
    expect(m.get("2027-03-01")?.map((x) => x.id)).toEqual([1, 2]);
    expect(m.get("2027-03-02")?.map((x) => x.id)).toEqual([1]);
    expect(m.has("2027-03-03")).toBe(false);
  });
  it("knows the ends of a bar", () => {
    const x = n(1, "2027-03-01", "2027-03-03");
    expect([notePart(x, "2027-03-01"), notePart(x, "2027-03-02"), notePart(x, "2027-03-03")]).toEqual(["start", "middle", "end"]);
    expect(notePart(n(2, "2027-03-01", "2027-03-01"), "2027-03-01")).toBe("single");
  });
});
