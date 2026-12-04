import { reactive } from "vue";

export interface Toast {
  id: number;
  text: string;
  tone: "good" | "bad" | "info";
}

export const toasts = reactive<Toast[]>([]);
let next = 1;

export function toast(text: string, tone: Toast["tone"] = "info", ms = 4500) {
  const id = next++;
  toasts.push({ id, text, tone });
  setTimeout(() => dismiss(id), ms);
}

export function dismiss(id: number) {
  const i = toasts.findIndex((t) => t.id === id);
  if (i >= 0) toasts.splice(i, 1);
}
