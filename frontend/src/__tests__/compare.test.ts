import { describe, expect, it } from "vitest";
import { changeTone, pctChange } from "../lib/compare";

describe("period comparison", () => {
  it("computes whole-percent change", () => {
    expect(pctChange(20, 5)).toBe(300);
    expect(pctChange(5, 20)).toBe(-75);
    expect(pctChange(3, 3)).toBe(0);
  });
  it("has nothing to say without a base", () => {
    expect(pctChange(5, 0)).toBeNull();
    expect(pctChange(undefined, 3)).toBeNull();
    expect(changeTone(null)).toBe("none");
    expect([changeTone(4), changeTone(-1), changeTone(0)]).toEqual(["up", "down", "flat"]);
  });
});
