import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { nextTick } from "vue";
import ar from "../i18n/ar";
import { locale, setLocale, t, tn } from "../i18n";

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) return f === "__tests__" ? [] : files(p);
    return /\.(vue|ts)$/.test(f) && !p.endsWith("ar.ts") ? [p] : [];
  });
}

const SINGLE = /(?<![\w.])\$?t\(\s*(["'])((?:\\.|(?!\1).)*)\1/g;
const PLURAL = /\$?tn\(\s*[^,]+,\s*(["'])((?:\\.|(?!\1).)*)\1\s*,\s*(["'])((?:\\.|(?!\3).)*)\3/g;
const unescape = (s: string) => s.replace(/\\(['"])/g, "$1");

describe("Arabic translations", () => {
  const used = new Set<string>();
  for (const f of files(join(__dirname, ".."))) {
    const src = readFileSync(f, "utf8");
    for (const m of src.matchAll(SINGLE)) used.add(unescape(m[2]));
    for (const m of src.matchAll(PLURAL)) { used.add(unescape(m[2])); used.add(unescape(m[4])); }
  }

  it("covers every literal string passed to t()/tn()", () => {
    const missing = [...used].filter((k) => k && !(k in ar));
    expect(missing).toEqual([]);
  });

  it("never introduces a placeholder the English text doesn't have", () => {
    const bad = Object.entries(ar).filter(([en, tr]) => {
      const have = new Set([...en.matchAll(/\{(\w+)\}/g)].map((m) => m[1]));
      return [...tr.matchAll(/\{(\w+)\}/g)].some((m) => !have.has(m[1]));
    });
    expect(bad).toEqual([]);
  });

  it("translates, interpolates and falls back to English", async () => {
    setLocale("ar");
    expect(t("Schedule")).toBe("جدولة");
    expect(t("Scheduled for {when}", { when: "X" })).toBe("مجدول في X");
    expect(tn(3, "In {n} post", "In {n} posts")).toBe("في 3 منشورات");
    expect(t("Not in the dictionary")).toBe("Not in the dictionary");
    await nextTick();
    expect(document.documentElement.dir).toBe("rtl");
    setLocale("en");
    expect(t("Schedule")).toBe("Schedule");
    expect(locale.value).toBe("en");
  });
});
