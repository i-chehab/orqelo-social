import { describe, expect, it } from "vitest";
import { checkPlatform } from "../lib/platforms";
import { hasLink, xLength } from "../lib/x";

describe("X counting", () => {
  it("weighs like X", () => {
    expect(xLength("hello")).toBe(5);
    expect(xLength("مرحبا بكم")).toBe(9);
    expect(xLength("日本")).toBe(4);
    expect(xLength("see https://example.com/a/very/long/path?x=1 now")).toBe(31);
    expect(xLength("☕️")).toBe(2);
  });
  it("finds links", () => {
    expect(hasLink("go to www.acme.com")).toBe(true);
    expect(hasLink("acme.lb/menu")).toBe(true);
    expect(hasLink("e.g. this")).toBe(false);
  });
  it("checks media shape", () => {
    const img = { kind: "image" as const, mime_type: "image/jpeg" };
    const vid = { kind: "video" as const, mime_type: "video/mp4" };
    expect(checkPlatform("x", "feed", [], "hi")).toBeNull();
    expect(checkPlatform("x", "feed", [vid, img], "")).toMatch(/One video/);
    expect(checkPlatform("x", "carousel", [img, img, img, img, img], "")).toMatch(/2–4/);
    expect(checkPlatform("x", "reel", [vid], "")).toMatch(/doesn't support/);
  });
});
