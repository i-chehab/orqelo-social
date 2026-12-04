import { t } from "../i18n";

export const ACCEPT = "image/jpeg,image/png,video/mp4,video/quicktime";
export const MAX_IMAGE = 8 * 1024 * 1024;
export const MAX_VIDEO = 1024 * 1024 * 1024;

export interface MediaMeta {
  width?: number;
  height?: number;
  duration_seconds?: number;
}

/** Problem with a file before upload, or null. Mirrors the server's limits. */
export function checkFile(file: Pick<File, "type" | "size">): string | null {
  if (!ACCEPT.split(",").includes(file.type)) return t("Use JPEG, PNG, MP4 or MOV.");
  const max = file.type.startsWith("video/") ? MAX_VIDEO : MAX_IMAGE;
  if (file.size > max) return t("Too large (max {n} MB).", { n: Math.round(max / 1024 / 1024) });
  return null;
}

/** Read size/duration in the browser so the server can validate per platform. */
export function readMeta(file: File, url: string): Promise<MediaMeta> {
  return new Promise((resolve) => {
    if (file.type.startsWith("image/")) {
      const img = new Image();
      img.onload = () => resolve({ width: img.naturalWidth, height: img.naturalHeight });
      img.onerror = () => resolve({});
      img.src = url;
    } else {
      const v = document.createElement("video");
      v.preload = "metadata";
      v.onloadedmetadata = () =>
        resolve({
          width: v.videoWidth || undefined,
          height: v.videoHeight || undefined,
          duration_seconds: Number.isFinite(v.duration) ? Math.round(v.duration * 10) / 10 : undefined,
        });
      v.onerror = () => resolve({});
      v.src = url;
    }
  });
}

export function fmtDuration(s: number | null | undefined): string {
  if (!s && s !== 0) return "";
  const m = Math.floor(s / 60);
  const sec = Math.round(s % 60);
  return `${m}:${String(sec).padStart(2, "0")}`;
}
