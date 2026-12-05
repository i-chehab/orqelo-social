import { describe, expect, it } from "vitest";
import { trackedLinks } from "../lib/utm";

describe("tracked links preview", () => {
  const D = ["acme.coffee"];
  it("finds only our untagged links", () => {
    const text = "Menu https://acme.coffee/menu, shop https://shop.acme.coffee/x. Other https://other.com/a and https://acme.coffee/?utm_source=nl";
    expect(trackedLinks(text, D)).toEqual(["https://acme.coffee/menu", "https://shop.acme.coffee/x"]);
  });
  it("is off without domains and checks link fields", () => {
    expect(trackedLinks("https://acme.coffee", [])).toEqual([]);
    expect(trackedLinks("", D, ["https://acme.coffee/l", ""])).toEqual(["https://acme.coffee/l"]);
  });
  it("trims Arabic punctuation", () => {
    expect(trackedLinks("زوروا https://acme.coffee/ar، الآن", D)).toEqual(["https://acme.coffee/ar"]);
  });
});
