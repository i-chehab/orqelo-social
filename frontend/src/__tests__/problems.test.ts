import { describe, expect, it } from "vitest";
import ar from "../i18n/ar";
import { KIND_INFO, KIND_ORDER } from "../lib/problems";

describe("problem explanations", () => {
  it("cover every kind and are translated", () => {
    expect([...KIND_ORDER].sort()).toEqual(Object.keys(KIND_INFO).sort());
    for (const info of Object.values(KIND_INFO))
      for (const text of [info.title, info.why, info.fix]) expect(ar[text], text).toBeTruthy();
  });
});
