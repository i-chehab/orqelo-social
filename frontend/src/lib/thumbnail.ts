/**
 * Grab one frame of a video as a small JPEG, in the browser. Used as the
 * video's thumbnail in the library, the drawer and the link-in-bio page.
 */
export async function grabFrame(src: string, atSeconds = 1, maxSide = 480): Promise<Blob> {
  const video = document.createElement("video");
  video.muted = true;
  video.playsInline = true;
  video.preload = "auto";
  video.crossOrigin = "anonymous";
  video.src = src;
  await new Promise<void>((resolve, reject) => {
    video.onloadedmetadata = () => resolve();
    video.onerror = () => reject(new Error("Couldn't read the video."));
  });
  const t = Math.min(atSeconds, Math.max(0, (video.duration || 0) / 2));
  await new Promise<void>((resolve, reject) => {
    video.onseeked = () => resolve();
    video.onerror = () => reject(new Error("Couldn't read the video."));
    video.currentTime = t;
  });
  const { w, h } = fit(video.videoWidth, video.videoHeight, maxSide);
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  canvas.getContext("2d")!.drawImage(video, 0, 0, w, h);
  video.removeAttribute("src");
  video.load();
  return new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("Couldn't make the thumbnail."))), "image/jpeg", 0.8));
}

/** Scale (w, h) so the longest side is at most maxSide, keeping even numbers. */
export function fit(w: number, h: number, maxSide: number): { w: number; h: number } {
  if (!w || !h) return { w: maxSide, h: maxSide };
  const k = Math.min(1, maxSide / Math.max(w, h));
  return { w: Math.max(2, Math.round((w * k) / 2) * 2), h: Math.max(2, Math.round((h * k) / 2) * 2) };
}
