import type { TikTokCreatorInfo } from "../api";
import { t } from "../i18n";
import type { TikTokOptions } from "./compose";

export const PRIVACY_LABELS: Record<string, string> = {
  PUBLIC_TO_EVERYONE: "Everyone",
  MUTUAL_FOLLOW_FRIENDS: "Friends",
  FOLLOWER_OF_CREATOR: "Followers",
  SELF_ONLY: "Only me",
};

/** Privacy choices every chosen creator allows, in TikTok's order. */
export function sharedPrivacyOptions(infos: TikTokCreatorInfo[]): string[] {
  if (!infos.length) return [];
  return infos[0].privacy_level_options.filter((p) => infos.every((i) => i.privacy_level_options.includes(p)));
}

/** First reason a direct post can't go out as set up, or null. */
export function tiktokProblem(
  o: TikTokOptions,
  infos: TikTokCreatorInfo[],
  opts: { isPhoto: boolean; videoSeconds: number | null },
): string | null {
  if (!o.privacy_level) return t("Choose who can view the TikTok post.");
  if (infos.length && !sharedPrivacyOptions(infos).includes(o.privacy_level))
    return t("That privacy setting isn't available for this TikTok account.");
  if (o.commercial && !o.brand_organic && !o.brand_content)
    return t("You need to indicate if your content promotes yourself, a third party, or both.");
  if (o.brand_content && o.privacy_level === "SELF_ONLY")
    return t("Branded content visibility cannot be set to private.");
  if (!opts.isPhoto && opts.videoSeconds) {
    const max = Math.min(...infos.map((i) => i.max_video_post_duration_sec || Infinity));
    if (Number.isFinite(max) && opts.videoSeconds > max)
      return t("This TikTok account can post videos up to {n} seconds.", { n: max });
  }
  return null;
}

/** The label TikTok will put on the post, for the composer to show. */
export function commercialLabel(o: TikTokOptions): string | null {
  if (!o.commercial) return null;
  if (o.brand_content) return t("Your photo/video will be labeled as 'Paid partnership'");
  if (o.brand_organic) return t("Your photo/video will be labeled as 'Promotional content'");
  return null;
}
