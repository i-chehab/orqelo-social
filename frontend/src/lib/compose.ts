import type { Platform, PostFormat, PostInput, SocialAccount } from "../api";
import { t } from "../i18n";

/** Options the composer collects per platform, applied to every account on it. */
export interface PlatformOptions {
  /** Applies to every platform that has an AI label in its API. */
  common: { ai_generated: boolean };
  facebook: { link: string };
  /** LinkedIn doesn't read the page, so the preview's title is ours to send. */
  linkedin: { link: string; link_title: string; link_description: string };
  /** cover_ms: cover frame of a reel/video, ms from the start (0 = first frame). */
  instagram: { share_to_feed: boolean; cover_ms: number; first_comment: string };
  youtube: { title: string; privacy: "public" | "unlisted" | "private"; made_for_kids: boolean };
  tiktok: TikTokOptions;
}

/** TikTok direct-post choices. TikTok's rules: no default privacy, interactions
 *  off until the user turns them on, commercial content declared explicitly. */
export interface TikTokOptions {
  privacy_level: string; // "" = not chosen yet
  allow_comment: boolean;
  allow_duet: boolean;
  allow_stitch: boolean;
  commercial: boolean;
  brand_organic: boolean; // "Your brand": labeled Promotional content
  brand_content: boolean; // "Branded content": labeled Paid partnership
}

export function defaultOptions(): PlatformOptions {
  return {
    common: { ai_generated: false },
    facebook: { link: "" },
    linkedin: { link: "", link_title: "", link_description: "" },
    instagram: { share_to_feed: true, cover_ms: 0, first_comment: "" },
    youtube: { title: "", privacy: "public", made_for_kids: false },
    tiktok: {
      privacy_level: "", allow_comment: false, allow_duet: false, allow_stitch: false,
      commercial: false, brand_organic: false, brand_content: false,
    },
  };
}

/** Platforms whose API can label a post as AI-generated (Instagram is_ai_generated,
 *  YouTube containsSyntheticMedia, TikTok is_aigc on direct posts). */
export const AI_LABEL_PLATFORMS: Platform[] = ["instagram", "youtube", "tiktok", "x"];

/** Only send options that mean something for this platform and format. */
export function optionsFor(platform: Platform, format: PostFormat, opts: PlatformOptions): Record<string, unknown> {
  const o = platformOptions(platform, format, opts);
  if (opts.common.ai_generated && AI_LABEL_PLATFORMS.includes(platform)) o.ai_generated = true;
  return o;
}

function platformOptions(platform: Platform, format: PostFormat, opts: PlatformOptions): Record<string, unknown> {
  switch (platform) {
    case "facebook":
      return format === "feed" && opts.facebook.link.trim() ? { link: opts.facebook.link.trim() } : {};
    case "linkedin": {
      const l = opts.linkedin;
      if (format !== "feed" || !l.link.trim()) return {};
      const o: Record<string, unknown> = { link: l.link.trim(), link_title: l.link_title.trim() };
      if (l.link_description.trim()) o.link_description = l.link_description.trim();
      return o;
    }
    case "instagram": {
      const o: Record<string, unknown> = format === "reel" ? { share_to_feed: opts.instagram.share_to_feed } : {};
      if ((format === "reel" || format === "feed") && opts.instagram.cover_ms > 0)
        o.cover_ms = Math.round(opts.instagram.cover_ms);
      if (format !== "story" && opts.instagram.first_comment.trim()) o.first_comment = opts.instagram.first_comment.trim();
      return o;
    }
    case "youtube": {
      const o: Record<string, unknown> = { privacy: opts.youtube.privacy, made_for_kids: opts.youtube.made_for_kids };
      if (opts.youtube.title.trim()) o.title = opts.youtube.title.trim();
      return o;
    }
    case "tiktok": {
      const { privacy_level, ...rest } = opts.tiktok;
      const o: Record<string, unknown> = { ...rest };
      if (!rest.commercial) o.brand_organic = o.brand_content = false;
      if (privacy_level) o.privacy_level = privacy_level;
      return o;
    }
    default:
      return {};
  }
}

export function buildPostInput(args: {
  format: PostFormat;
  caption: string;
  scheduledAt: string | null;
  accounts: SocialAccount[];
  mediaIds: number[];
  options: PlatformOptions;
  /** Per-account caption overrides keyed by account id. */
  captions?: Record<number, string>;
  /** Alt text per image, keyed by media id. */
  alts?: Record<number, string>;
  repeatWeeks?: number | null;
  repeatUntil?: string | null;
  utmCampaign?: string;
}): PostInput {
  const target_options: PostInput["target_options"] = {};
  for (const a of args.accounts) {
    const o = optionsFor(a.platform, args.format, args.options);
    if (Object.keys(o).length) target_options[String(a.id)] = o;
  }
  const target_captions: PostInput["target_captions"] = {};
  for (const a of args.accounts) {
    const c = args.captions?.[a.id]?.trim();
    if (c && c !== args.caption.trim()) target_captions[String(a.id)] = args.captions![a.id];
  }
  return {
    format: args.format,
    caption: args.caption,
    scheduled_at: args.scheduledAt,
    account_ids: args.accounts.map((a) => a.id),
    media_ids: args.mediaIds,
    target_options,
    target_captions,
    media_alt: Object.fromEntries(
      args.mediaIds.map((id) => [String(id), (args.alts?.[id] ?? "").trim()]).filter(([, v]) => v)),
    repeat_weeks: args.repeatWeeks || null,
    repeat_until: args.repeatWeeks ? args.repeatUntil || null : null,
    utm_campaign: (args.utmCampaign ?? "").trim(),
  };
}

/** Read options back from an existing post's targets (for editing). */
export function optionsFromTargets(
  targets: { platform: Platform; options: Record<string, unknown> }[],
): PlatformOptions {
  const o = defaultOptions();
  for (const t of targets) {
    const v = t.options;
    if (v.ai_generated === true) o.common.ai_generated = true;
    if (t.platform === "facebook" && typeof v.link === "string") o.facebook.link = v.link;
    if (t.platform === "linkedin" && typeof v.link === "string") {
      o.linkedin.link = v.link;
      o.linkedin.link_title = typeof v.link_title === "string" ? v.link_title : "";
      o.linkedin.link_description = typeof v.link_description === "string" ? v.link_description : "";
    }
    if (t.platform === "instagram" && typeof v.share_to_feed === "boolean") o.instagram.share_to_feed = v.share_to_feed;
    if (t.platform === "instagram" && typeof v.cover_ms === "number") o.instagram.cover_ms = v.cover_ms;
    if (t.platform === "instagram" && typeof v.first_comment === "string") o.instagram.first_comment = v.first_comment;
    if (t.platform === "youtube") {
      if (typeof v.title === "string") o.youtube.title = v.title;
      if (v.privacy === "public" || v.privacy === "unlisted" || v.privacy === "private") o.youtube.privacy = v.privacy;
      if (typeof v.made_for_kids === "boolean") o.youtube.made_for_kids = v.made_for_kids;
    }
    if (t.platform === "tiktok") {
      if (typeof v.privacy_level === "string") o.tiktok.privacy_level = v.privacy_level;
      for (const k of ["allow_comment", "allow_duet", "allow_stitch", "commercial", "brand_organic", "brand_content"] as const) {
        if (typeof v[k] === "boolean") o.tiktok[k] = v[k] as boolean;
      }
    }
  }
  return o;
}


/** Link rules the platforms enforce, checked before posting. */
export function linkProblem(
  platform: Platform, format: PostFormat, opts: PlatformOptions, media: { kind: "image" | "video" }[],
): string | null {
  if (format !== "feed") return null;
  const link = platform === "facebook" ? opts.facebook.link.trim() : platform === "linkedin" ? opts.linkedin.link.trim() : "";
  if (!link) return null;
  if (!/^https?:\/\/[^\s/]+\.[^\s]+$/i.test(link)) return t("The link must be a full web address starting with https://");
  if (platform === "facebook" && media.length) return t("Facebook link posts can't also have an image or video");
  if (platform === "linkedin") {
    if (!opts.linkedin.link_title.trim()) return t("Give the LinkedIn link a title");
    if (media.some((m) => m.kind === "video")) return t("A LinkedIn link post can take an image, not a video");
  }
  return null;
}
