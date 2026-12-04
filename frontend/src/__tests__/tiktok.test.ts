import { describe, expect, it } from "vitest";
import type { TikTokCreatorInfo } from "../api";
import { buildPostInput, defaultOptions, optionsFromTargets } from "../lib/compose";
import { commercialLabel, sharedPrivacyOptions, tiktokProblem } from "../lib/tiktok";

const info = (o: Partial<TikTokCreatorInfo> = {}): TikTokCreatorInfo => ({
  creator_nickname: "Acme", creator_username: "acme", creator_avatar_url: "",
  privacy_level_options: ["PUBLIC_TO_EVERYONE", "FOLLOWER_OF_CREATOR", "SELF_ONLY"],
  comment_disabled: false, duet_disabled: false, stitch_disabled: false,
  max_video_post_duration_sec: 600, ...o,
});
const video = { isPhoto: false, videoSeconds: 30 };

describe("TikTok direct-post rules", () => {
  it("starts with nothing chosen and nothing allowed", () => {
    const o = defaultOptions().tiktok;
    expect(o.privacy_level).toBe("");
    expect([o.allow_comment, o.allow_duet, o.allow_stitch, o.commercial]).toEqual([false, false, false, false]);
    expect(tiktokProblem(o, [info()], video)).toMatch(/Choose who can view/);
  });

  it("offers only privacy levels every chosen creator allows", () => {
    expect(sharedPrivacyOptions([info(), info({ privacy_level_options: ["SELF_ONLY", "PUBLIC_TO_EVERYONE"] })]))
      .toEqual(["PUBLIC_TO_EVERYONE", "SELF_ONLY"]);
    const o = { ...defaultOptions().tiktok, privacy_level: "FOLLOWER_OF_CREATOR" };
    expect(tiktokProblem(o, [info({ privacy_level_options: ["SELF_ONLY"] })], video)).toMatch(/isn't available/);
  });

  it("enforces the commercial disclosure rules", () => {
    const base = { ...defaultOptions().tiktok, privacy_level: "PUBLIC_TO_EVERYONE", commercial: true };
    expect(tiktokProblem(base, [info()], video)).toMatch(/promotes yourself/);
    expect(tiktokProblem({ ...base, brand_organic: true }, [info()], video)).toBeNull();
    expect(tiktokProblem({ ...base, brand_content: true, privacy_level: "SELF_ONLY" }, [info()], video))
      .toMatch(/cannot be set to private/);
    expect(commercialLabel({ ...base, brand_organic: true })).toMatch(/Promotional content/);
    expect(commercialLabel({ ...base, brand_organic: true, brand_content: true })).toMatch(/Paid partnership/);
  });

  it("checks video length against the creator's limit", () => {
    const o = { ...defaultOptions().tiktok, privacy_level: "SELF_ONLY" };
    expect(tiktokProblem(o, [info({ max_video_post_duration_sec: 60 })], { isPhoto: false, videoSeconds: 90 }))
      .toMatch(/up to 60 seconds/);
    expect(tiktokProblem(o, [info({ max_video_post_duration_sec: 60 })], { isPhoto: true, videoSeconds: null })).toBeNull();
  });

  it("sends the choices and reads them back for editing", () => {
    const options = defaultOptions();
    Object.assign(options.tiktok, { privacy_level: "PUBLIC_TO_EVERYONE", allow_comment: true, brand_organic: true });
    const tt = { id: 7, platform: "tiktok" } as never;
    const input = buildPostInput({ format: "reel", caption: "c", scheduledAt: null, accounts: [tt], mediaIds: [], options });
    const sent = input.target_options["7"];
    // brand flags are dropped while the disclosure toggle is off
    expect(sent).toMatchObject({ privacy_level: "PUBLIC_TO_EVERYONE", allow_comment: true, brand_organic: false });
    const back = optionsFromTargets([{ platform: "tiktok", options: { ...sent, commercial: true, brand_organic: true } }]);
    expect(back.tiktok).toMatchObject({ privacy_level: "PUBLIC_TO_EVERYONE", allow_comment: true, commercial: true, brand_organic: true });
  });
});


describe("AI label", () => {
  it("goes only to platforms whose API has one", () => {
    const options = defaultOptions();
    options.common.ai_generated = true;
    const accts = ["instagram", "facebook", "youtube", "linkedin", "tiktok"].map((p, i) => ({ id: i + 1, platform: p })) as never[];
    const input = buildPostInput({ format: "reel", caption: "c", scheduledAt: null, accounts: accts, mediaIds: [], options });
    const labelled = Object.entries(input.target_options).filter(([, o]) => o.ai_generated).map(([id]) => Number(id));
    expect(labelled).toEqual([1, 3, 5]);
    expect(optionsFromTargets([{ platform: "youtube", options: { ai_generated: true } }]).common.ai_generated).toBe(true);
  });
});
