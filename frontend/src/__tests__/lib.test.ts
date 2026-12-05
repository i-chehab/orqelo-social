import { describe, expect, it } from "vitest";
import { ApiError, type SocialAccount } from "../api";
import { buildPostInput, defaultOptions, optionsFromTargets } from "../lib/compose";
import { fromLocalInput, monthGrid, toLocalInput } from "../lib/dates";
import { checkFile } from "../lib/media";
import { checkPlatform, daysUntil } from "../lib/platforms";

const img = { kind: "image" as const };
const vid = { kind: "video" as const };

describe("checkPlatform mirrors the backend adapters", () => {
  it.each([
    ["instagram", "feed", [img], "", null],
    ["instagram", "feed", [], "hi", "Needs an image or video"],
    ["instagram", "carousel", [img], "", "Carousel takes 2–10 items"],
    ["instagram", "reel", [img], "", "Reels need a video"],
    ["facebook", "feed", [], "hello", null],
    ["facebook", "feed", [], "", "Write something or add an image"],
    ["facebook", "feed", [vid], "", null],
    ["facebook", "carousel", [img, vid], "", "Needs 2+ images, no videos"],
    ["linkedin", "story", [img], "", "LinkedIn doesn't support stories"],
    ["linkedin", "carousel", [img, img], "", null],
    ["youtube", "reel", [vid], "", null],
    ["youtube", "feed", [img], "", "Needs exactly one video"],
    ["tiktok", "reel", [vid, vid], "", "Needs one video, or images for a photo post"],
    ["tiktok", "carousel", [img, img], "", null],
    ["tiktok", "reel", [img], "", "Needs one video, or images for a photo post"],
  ] as const)("%s %s", (platform, format, media, caption, expected) => {
    expect(checkPlatform(platform, format, [...media], caption)).toBe(expected);
  });
});

describe("buildPostInput", () => {
  const acc = (id: number, platform: SocialAccount["platform"]) =>
    ({ id, platform }) as SocialAccount;

  it("sends only options that apply to each platform and format", () => {
    const opts = defaultOptions();
    opts.facebook.link = " https://orqelo.com ";
    opts.youtube.title = "My video";
    const input = buildPostInput({
      format: "feed", caption: "c", scheduledAt: null, mediaIds: [7],
      accounts: [acc(1, "facebook"), acc(2, "youtube"), acc(3, "instagram"), acc(4, "linkedin")],
      options: opts,
    });
    expect(input.account_ids).toEqual([1, 2, 3, 4]);
    expect(input.target_options).toEqual({
      "1": { link: "https://orqelo.com" },
      "2": { privacy: "public", made_for_kids: false, title: "My video" },
    });
  });

  it("round-trips options from saved targets", () => {
    const o = optionsFromTargets([
      { platform: "youtube", options: { privacy: "unlisted", title: "T" } },
      { platform: "tiktok", options: { privacy_level: "PUBLIC_TO_EVERYONE" } },
    ]);
    expect(o.youtube.privacy).toBe("unlisted");
    expect(o.youtube.title).toBe("T");
    expect(o.tiktok.privacy_level).toBe("PUBLIC_TO_EVERYONE");
  });
});

describe("dates", () => {
  it("builds a 6-week grid starting on Monday", () => {
    const grid = monthGrid(new Date(2026, 11, 15)); // December 2026 starts on a Tuesday
    expect(grid).toHaveLength(42);
    expect(grid[0].getDay()).toBe(1);
    expect(grid[0].getDate()).toBe(30); // Mon 30 Nov
    expect(grid[1].getDate()).toBe(1);
  });

  it("converts datetime-local values both ways", () => {
    const iso = fromLocalInput("2026-12-24T18:30")!;
    expect(toLocalInput(iso)).toBe("2026-12-24T18:30");
    expect(fromLocalInput("")).toBeNull();
  });

  it("counts days until expiry", () => {
    const now = new Date("2026-12-01T00:00:00Z");
    expect(daysUntil("2026-12-08T00:00:00Z", now)).toBe(7);
    expect(daysUntil(null, now)).toBeNull();
  });
});

describe("checkFile", () => {
  it("rejects unsupported types and oversized images", () => {
    expect(checkFile({ type: "image/gif", size: 10 })).toMatch(/JPEG/);
    expect(checkFile({ type: "image/png", size: 9 * 1024 * 1024 })).toMatch(/Too large/);
    expect(checkFile({ type: "video/mp4", size: 50 * 1024 * 1024 })).toBeNull();
  });
});

describe("ApiError", () => {
  it("summarizes DRF errors and exposes per-account errors", () => {
    const e = new ApiError(400, { targets: { "5": "Reels need a video." }, scheduled_at: ["in the past"] });
    expect(e.message).toBe("scheduled_at: in the past");
    expect(e.targetErrors).toEqual({ "5": "Reels need a video." });
    expect(new ApiError(503, { detail: "not configured" }).message).toBe("not configured");
  });
});

describe("per-account captions", () => {
  it("sends only real overrides", () => {
    const input = buildPostInput({
      format: "feed", caption: "main", scheduledAt: null, mediaIds: [],
      accounts: [{ id: 1, platform: "instagram" }, { id: 2, platform: "linkedin" }, { id: 3, platform: "facebook" }] as SocialAccount[],
      options: defaultOptions(),
      captions: { 1: "IG text", 2: "  ", 3: "main" },
    });
    expect(input.target_captions).toEqual({ "1": "IG text" });
  });
});

describe("posting time slots", () => {
  it("groups by weekday and round-trips", async () => {
    const { byWeekday, toSlots } = await import("../lib/slots");
    const grid = byWeekday([
      { weekday: 0, time: "18:00:00", timezone: "Asia/Beirut" },
      { weekday: 0, time: "09:30:00", timezone: "Asia/Beirut" },
      { weekday: 0, time: "09:30", timezone: "Asia/Beirut" },
    ]);
    expect(grid[0]).toEqual(["09:30", "18:00"]);
    expect(grid[3]).toEqual([]);
    expect(toSlots(grid, "Asia/Beirut")).toHaveLength(2);
  });
});

describe("csv template", () => {
  it("quotes fields that need it", async () => {
    const { csvField, csvTemplate } = await import("../lib/csv");
    expect(csvField('say "hi", ok')).toBe('"say ""hi"", ok"');
    expect(csvField("plain")).toBe("plain");
    const t = csvTemplate("instagram:acme", "a.jpg", "2026-12-20 18:30");
    expect(t.split("\r\n")[0]).toBe("scheduled_at,accounts,caption,format,media");
    expect(t).toContain("instagram:acme");
  });
});

import { mediaSpecProblem } from "../lib/platforms";

describe("platform media specs", () => {
  const img = (o = {}) => ({ kind: "image" as const, mime_type: "image/jpeg", ...o });
  const vid = (o = {}) => ({ kind: "video" as const, mime_type: "video/mp4", ...o });
  it("Instagram: JPEG only, 4:5 to 1.91:1 for feed", () => {
    expect(mediaSpecProblem("instagram", "feed", [img({ mime_type: "image/png" })])).toMatch(/JPEG/);
    expect(mediaSpecProblem("instagram", "feed", [img({ width: 1000, height: 1300 })])).toMatch(/4:5/);
    expect(mediaSpecProblem("instagram", "feed", [img({ width: 1080, height: 1350 })])).toBeNull();
    expect(mediaSpecProblem("instagram", "story", [img({ width: 1080, height: 1920 })])).toBeNull();
  });
  it("durations and sizes", () => {
    expect(mediaSpecProblem("instagram", "story", [vid({ duration_seconds: 75 })])).toMatch(/60 seconds/);
    expect(mediaSpecProblem("instagram", "reel", [vid({ size_bytes: 400 * 1024 * 1024 })])).toMatch(/300 MB/);
    expect(mediaSpecProblem("facebook", "reel", [vid({ duration_seconds: 120 })])).toMatch(/90 seconds/);
    expect(mediaSpecProblem("facebook", "reel", [vid({ width: 480, height: 854 })])).toMatch(/540×960/);
    expect(mediaSpecProblem("facebook", "reel", [vid({ width: 1080, height: 1920, duration_seconds: 30 })])).toBeNull();
  });
  it("unknown values never block", () => {
    expect(mediaSpecProblem("instagram", "reel", [vid()])).toBeNull();
  });
});

import { insertSnippet } from "../lib/snippets";

describe("saved text", () => {
  it("puts a caption at the cursor with a space if needed", () => {
    expect(insertSnippet("Hello world", "caption", "brave new", 5)).toEqual({ caption: "Hello brave new world", cursor: 15 });
    expect(insertSnippet("", "caption", "Hi", null)).toEqual({ caption: "Hi", cursor: 2 });
  });
  it("adds hashtags on a new line, skipping ones already there", () => {
    expect(insertSnippet("Open late #Coffee", "hashtags", "#coffee #beirut", 3).caption).toBe("Open late #Coffee\n#beirut");
    expect(insertSnippet("x #a", "hashtags", "#A", null).caption).toBe("x #a");
    expect(insertSnippet("", "hashtags", "#a #b", null).caption).toBe("#a #b");
  });
});


import { linkProblem } from "../lib/compose";

describe("link posts", () => {
  const opts = () => defaultOptions();
  it("checks the address and the platform's rules", () => {
    const o = opts();
    o.facebook.link = "acme.coffee";
    expect(linkProblem("facebook", "feed", o, [])).toMatch(/full web address/);
    o.facebook.link = "https://acme.coffee";
    expect(linkProblem("facebook", "feed", o, [])).toBeNull();
    expect(linkProblem("facebook", "feed", o, [{ kind: "image" }])).toMatch(/can't also have/);
    o.linkedin.link = "https://acme.coffee/menu";
    expect(linkProblem("linkedin", "feed", o, [{ kind: "image" }])).toMatch(/title/);
    o.linkedin.link_title = "Menu";
    expect(linkProblem("linkedin", "feed", o, [{ kind: "image" }])).toBeNull();
    expect(linkProblem("linkedin", "feed", o, [{ kind: "video" }])).toMatch(/not a video/);
    expect(linkProblem("linkedin", "carousel", o, [{ kind: "video" }])).toBeNull();
  });
  it("sends LinkedIn link fields only for feed posts with a link", () => {
    const o = opts();
    Object.assign(o.linkedin, { link: " https://a.b ", link_title: " T ", link_description: "" });
    const li = { id: 3, platform: "linkedin" } as never;
    const feed = buildPostInput({ format: "feed", caption: "", scheduledAt: null, accounts: [li], mediaIds: [], options: o });
    expect(feed.target_options["3"]).toEqual({ link: "https://a.b", link_title: "T" });
    const car = buildPostInput({ format: "carousel", caption: "", scheduledAt: null, accounts: [li], mediaIds: [], options: o });
    expect(car.target_options["3"]).toBeUndefined();
  });
});

import { optionsFor } from "../lib/compose";

describe("instagram cover frame", () => {
  it("sends cover_ms only when set, for reels and video feed posts", () => {
    const o = defaultOptions();
    expect(optionsFor("instagram", "reel", o)).toEqual({ share_to_feed: true });
    o.instagram.cover_ms = 2500.4;
    expect(optionsFor("instagram", "reel", o)).toEqual({ share_to_feed: true, cover_ms: 2500 });
    expect(optionsFor("instagram", "feed", o)).toEqual({ cover_ms: 2500 });
    expect(optionsFor("instagram", "story", o)).toEqual({});
  });
  it("reads cover_ms back", () => {
    const o = optionsFromTargets([{ platform: "instagram", options: { share_to_feed: false, cover_ms: 1200 } }]);
    expect(o.instagram).toMatchObject({ share_to_feed: false, cover_ms: 1200 });
  });
});

describe("repeat in post input", () => {
  it("sends repeat only with a week count", () => {
    const base = { format: "feed" as const, caption: "x", scheduledAt: null, accounts: [], mediaIds: [], options: defaultOptions() };
    expect(buildPostInput({ ...base, repeatWeeks: 2, repeatUntil: "2027-01-31" })).toMatchObject({ repeat_weeks: 2, repeat_until: "2027-01-31" });
    expect(buildPostInput({ ...base, repeatWeeks: null, repeatUntil: "2027-01-31" })).toMatchObject({ repeat_weeks: null, repeat_until: null });
  });
});

describe("instagram first comment", () => {
  it("is sent trimmed, never for stories, and read back", () => {
    const o = defaultOptions();
    o.instagram.first_comment = "  #coffee ";
    expect(optionsFor("instagram", "feed", o)).toEqual({ first_comment: "#coffee" });
    expect(optionsFor("instagram", "story", o)).toEqual({});
    const back = optionsFromTargets([{ platform: "instagram", options: { first_comment: "#x" } }]);
    expect(back.instagram.first_comment).toBe("#x");
  });
});
