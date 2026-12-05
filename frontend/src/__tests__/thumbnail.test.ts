import { describe, expect, it } from "vitest";
import { fit } from "../lib/thumbnail";

describe("thumbnail size", () => {
  it("keeps the ratio with the longest side capped", () => {
    expect(fit(1080, 1920, 480)).toEqual({ w: 270, h: 480 });
    expect(fit(1920, 1080, 480)).toEqual({ w: 480, h: 270 });
    expect(fit(320, 240, 480)).toEqual({ w: 320, h: 240 });
  });
  it("copes with unknown sizes", () => {
    expect(fit(0, 0, 480)).toEqual({ w: 480, h: 480 });
  });
});
