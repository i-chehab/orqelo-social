import type { MediaAsset, Platform, PostFormat, Provider, TargetStatus } from "../api";
import { t } from "../i18n";

export interface PlatformInfo {
  label: string;
  provider: Provider;
  /** A neutral accent per platform for dots and chips (not brand artwork). */
  color: string;
  formats: PostFormat[];
  /** Soft caption limit shown as a hint; the platform enforces the real one. */
  captionLimit: number;
}

export const PLATFORMS: Record<Platform, PlatformInfo> = {
  instagram: { label: "Instagram", provider: "meta", color: "#C2417A", formats: ["feed", "carousel", "reel", "story"], captionLimit: 2200 },
  facebook: { label: "Facebook Page", provider: "meta", color: "#3B5FC0", formats: ["feed", "carousel", "reel", "story"], captionLimit: 63206 },
  linkedin: { label: "LinkedIn", provider: "linkedin", color: "#1F6FA8", formats: ["feed", "carousel"], captionLimit: 3000 },
  youtube: { label: "YouTube", provider: "youtube", color: "#C23B32", formats: ["feed", "reel"], captionLimit: 5000 },
  tiktok: { label: "TikTok", provider: "tiktok", color: "#2B2B33", formats: ["feed", "carousel", "reel"], captionLimit: 2200 },
  x: { label: "X", provider: "x", color: "#14171A", formats: ["feed", "carousel"], captionLimit: 280 },
};

export const PROVIDERS: { id: Provider; label: string; covers: string }[] = [
  { id: "meta", label: "Meta", covers: "Facebook Pages + linked Instagram accounts" },
  { id: "linkedin", label: "LinkedIn", covers: "Your personal profile" },
  { id: "youtube", label: "YouTube", covers: "Your channel" },
  { id: "tiktok", label: "TikTok", covers: "Your account (posts arrive as drafts until the app is audited)" },
  { id: "x", label: "X", covers: "Your account" },
];

export const FORMAT_LABELS: Record<PostFormat, string> = {
  feed: "Post",
  carousel: "Carousel",
  reel: "Reel / Short",
  story: "Story",
};

const FORMAT_PLURAL: Record<PostFormat, string> = {
  feed: "posts",
  carousel: "carousels",
  reel: "reels",
  story: "stories",
};

export const STATUS_LABELS: Record<TargetStatus, string> = {
  draft: "Draft",
  scheduled: "Scheduled",
  queued: "Queued",
  publishing: "Publishing",
  processing: "Processing",
  published: "Published",
  in_inbox: "Sent to app inbox",
  failed: "Failed",
  cancelled: "Cancelled",
};

export type Tone = "neutral" | "info" | "good" | "warn" | "bad";

export const STATUS_TONE: Record<TargetStatus, Tone> = {
  draft: "neutral",
  scheduled: "info",
  queued: "info",
  publishing: "info",
  processing: "info",
  published: "good",
  in_inbox: "warn",
  failed: "bad",
  cancelled: "neutral",
};

/**
 * Client-side check that mirrors the backend adapters, so the composer can
 * explain problems before submitting. The server stays the source of truth.
 * Returns null when OK, else a short reason.
 */
/** What the composer knows about a file; size fields are null until known. */
export type MediaInfo = Pick<MediaAsset, "kind"> &
  Partial<Pick<MediaAsset, "mime_type" | "width" | "height" | "duration_seconds" | "size_bytes">>;

const MB = 1024 * 1024;

/** Platform file specs (Meta's IG media reference, Facebook Reels API). Same
 *  rules as the server; checked only for values we know. */
export function mediaSpecProblem(platform: Platform, format: PostFormat, media: MediaInfo[]): string | null {
  for (const m of media) {
    const d = m.duration_seconds, w = m.width, h = m.height;
    if (platform === "instagram") {
      if (m.kind === "image") {
        if (m.mime_type && m.mime_type !== "image/jpeg") return t("Instagram only accepts JPEG images");
        if ((format === "feed" || format === "carousel") && w && h && (w / h < 0.795 || w / h > 1.915))
          return t("Instagram images must be between 4:5 and 1.91:1 ({w}×{h})", { w, h });
      } else if (format === "story") {
        if (d && (d < 3 || d > 60)) return t("Instagram stories: 3 to 60 seconds");
        if (m.size_bytes && m.size_bytes > 100 * MB) return t("Instagram stories: up to {n} MB", { n: 100 });
      } else if (format === "reel" || format === "feed") {
        if (d && (d < 3 || d > 900)) return t("Instagram reels: 3 seconds to 15 minutes");
        if (m.size_bytes && m.size_bytes > 300 * MB) return t("Instagram reels: up to {n} MB", { n: 300 });
      }
    }
    if (platform === "facebook" && m.kind === "video") {
      if (format === "reel") {
        if (d && (d < 3 || d > 90)) return t("Facebook reels: 3 to 90 seconds");
        if (w && h && (Math.min(w, h) < 540 || Math.max(w, h) < 960))
          return t("Facebook reels need at least 540×960 ({w}×{h})", { w, h });
      }
      if (format === "story" && d && d > 60) return t("Facebook video stories: up to 60 seconds");
    }
  }
  return null;
}

export function checkPlatform(platform: Platform, format: PostFormat, media: MediaInfo[], caption: string): string | null {
  return checkShape(platform, format, media, caption) ?? mediaSpecProblem(platform, format, media);
}

function checkShape(platform: Platform, format: PostFormat, media: MediaInfo[], caption: string): string | null {
  const info = PLATFORMS[platform];
  if (!info.formats.includes(format))
    return t("{platform} doesn't support {formats}", { platform: t(info.label), formats: t(FORMAT_PLURAL[format]) });
  const n = media.length;
  const videos = media.filter((m) => m.kind === "video").length;
  const images = n - videos;

  switch (platform) {
    case "instagram":
      if (n === 0) return t("Needs an image or video");
      if (format === "carousel") return n >= 2 && n <= 10 ? null : t("Carousel takes 2–10 items");
      if (n > 1) return t("Use carousel for several items");
      if (format === "reel" && videos !== 1) return t("Reels need a video");
      return null;
    case "facebook":
      if (format === "feed") {
        if (n > 1) return t("Use carousel for several images");
        return n === 0 && !caption.trim() ? t("Write something or add an image") : null;
      }
      if (format === "carousel") return images >= 2 && videos === 0 ? null : t("Needs 2+ images, no videos");
      if (format === "reel") return n === 1 && videos === 1 ? null : t("Reels need one video");
      return n === 1 ? null : t("A story takes one image or video");
    case "linkedin":
      if (format === "carousel") return images >= 2 && images <= 20 && videos === 0 ? null : t("Needs 2–20 images");
      if (n > 1) return t("Use carousel for several images");
      return n === 0 && !caption.trim() ? t("Write something") : null;
    case "youtube":
      return n === 1 && videos === 1 ? null : t("Needs exactly one video");
    case "tiktok":
      // Photo posts (1–35 images) need TikTok domain verification on the server.
      if (format !== "reel" && n >= 1 && n <= 35 && videos === 0) return null;
      if (format === "carousel") return t("Needs 1–35 images");
      return n === 1 && videos === 1 ? null : t("Needs one video, or images for a photo post");
    case "x": {
      const gifs = media.filter((m) => m.mime_type === "image/gif").length;
      if (n === 0 && !caption.trim()) return t("Write something or add media");
      if ((videos || gifs) && n > 1) return t("One video or GIF on its own, or up to 4 images");
      if (format === "carousel") return images >= 2 && images <= 4 && videos === 0 ? null : t("Needs 2–4 images");
      return n > 4 ? t("Up to 4 images") : null;
    }
  }
}

/** Days until a token expires, or null if it doesn't expire / isn't known. */
export function daysUntil(iso: string | null, now = new Date()): number | null {
  if (!iso) return null;
  return Math.floor((new Date(iso).getTime() - now.getTime()) / 86_400_000);
}
