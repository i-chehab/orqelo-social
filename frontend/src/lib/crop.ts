import { t } from "../i18n";

/** Crop shapes offered in the composer, with what each one is for. */
export const RATIOS: { id: string; w: number; h: number; label: string; hint: string }[] = [
  { id: "1x1", w: 1, h: 1, label: "Square 1:1", hint: "Every feed" },
  { id: "4x5", w: 4, h: 5, label: "Portrait 4:5", hint: "Instagram and Facebook feed" },
  { id: "9x16", w: 9, h: 16, label: "Tall 9:16", hint: "Stories, reels, TikTok" },
  { id: "16x9", w: 16, h: 9, label: "Wide 16:9", hint: "X, LinkedIn, YouTube" },
  { id: "191x100", w: 1.91, h: 1, label: "Link 1.91:1", hint: "Link previews, LinkedIn" },
];

export interface Rect { x: number; y: number; w: number; h: number }

/**
 * The source rectangle for a crop of ratio rw:rh from a w×h image.
 * zoom >= 1 shrinks the window; px, py in [0, 1] slide it (0.5 = centred).
 */
export function cropRect(w: number, h: number, rw: number, rh: number, zoom = 1, px = 0.5, py = 0.5): Rect {
  const target = rw / rh;
  let cw = w, ch = w / target;
  if (ch > h) { ch = h; cw = h * target; }
  const z = Math.max(1, zoom);
  cw /= z; ch /= z;
  const clamp = (v: number) => Math.min(1, Math.max(0, v));
  const x = (w - cw) * clamp(px), y = (h - ch) * clamp(py);
  return { x: Math.round(x), y: Math.round(y), w: Math.round(cw), h: Math.round(ch) };
}

/** Output size: the crop's own pixels, scaled down so the long side is at most maxSide. */
export function outputSize(r: Rect, maxSide = 2160): { w: number; h: number } {
  const k = Math.min(1, maxSide / Math.max(r.w, r.h));
  return { w: Math.max(1, Math.round(r.w * k)), h: Math.max(1, Math.round(r.h * k)) };
}

/** "photo.png" + "4x5" -> "photo-4x5.jpg" */
export function croppedName(name: string, ratioId: string): string {
  const base = (name || "image").replace(/\.[^.]+$/, "").slice(0, 80);
  return `${base}-${ratioId}.jpg`;
}

/** Load an image for drawing on a canvas. Remote files need CORS on the bucket. */
export function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    if (!src.startsWith("blob:") && !src.startsWith("data:")) img.crossOrigin = "anonymous";
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(t("Couldn't open the image for editing. If it's from the library, the storage must allow it (CORS GET).")));
    img.src = src;
  });
}

export function renderCrop(img: HTMLImageElement, r: Rect, maxSide = 2160): Promise<Blob> {
  const out = outputSize(r, maxSide);
  const canvas = document.createElement("canvas");
  canvas.width = out.w;
  canvas.height = out.h;
  const ctx = canvas.getContext("2d")!;
  ctx.fillStyle = "#fff"; // PNG transparency becomes white in the JPEG
  ctx.fillRect(0, 0, out.w, out.h);
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(img, r.x, r.y, r.w, r.h, 0, 0, out.w, out.h);
  return new Promise((resolve, reject) => {
    try {
      canvas.toBlob((b) => (b ? resolve(b) : reject(new Error(t("Couldn't save the crop.")))), "image/jpeg", 0.92);
    } catch {
      reject(new Error(t("Couldn't save the crop: the storage doesn't allow editing this file (CORS).")));
    }
  });
}
