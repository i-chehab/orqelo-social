import { describe, expect, it } from "vitest";
import { croppedName, cropRect, outputSize } from "../lib/crop";

describe("crop", () => {
  it("fits the largest window of the ratio, centred", () => {
    expect(cropRect(4000, 3000, 1, 1)).toEqual({ x: 500, y: 0, w: 3000, h: 3000 });
    expect(cropRect(4000, 3000, 9, 16)).toEqual({ x: 1156, y: 0, w: 1688, h: 3000 });
    expect(cropRect(3000, 4000, 16, 9)).toEqual({ x: 0, y: 1156, w: 3000, h: 1688 });
  });
  it("zooms and slides inside the image", () => {
    expect(cropRect(4000, 3000, 1, 1, 2, 0, 1)).toEqual({ x: 0, y: 1500, w: 1500, h: 1500 });
    expect(cropRect(4000, 3000, 1, 1, 1, 7, -3)).toEqual({ x: 1000, y: 0, w: 3000, h: 3000 }); // clamped
  });
  it("caps output size and names the file", () => {
    expect(outputSize({ x: 0, y: 0, w: 3000, h: 3750 })).toEqual({ w: 1728, h: 2160 });
    expect(outputSize({ x: 0, y: 0, w: 800, h: 800 })).toEqual({ w: 800, h: 800 });
    expect(croppedName("Eid sale.PNG", "4x5")).toBe("Eid sale-4x5.jpg");
  });
});
