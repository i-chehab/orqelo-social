import type { Directive } from "vue";

/**
 * v-dialog="close": makes an element behave as a modal dialog for keyboard
 * and screen-reader users. Esc calls `close`, Tab/Shift+Tab stay inside, focus
 * moves into the dialog when it opens and back to where it was when it closes.
 * Nested dialogs work: only the most recently opened one handles keys.
 */

const FOCUSABLE = [
  "a[href]", "button:not([disabled])", "input:not([disabled]):not([type=hidden])",
  "select:not([disabled])", "textarea:not([disabled])", "video[controls]",
  "[tabindex]:not([tabindex='-1'])",
].join(",");

export function focusables(root: HTMLElement): HTMLElement[] {
  return [...root.querySelectorAll<HTMLElement>(FOCUSABLE)].filter(
    (el) => !el.hidden && !el.closest("[hidden],[inert]") && el.getAttribute("aria-hidden") !== "true",
  );
}

interface State {
  el: HTMLElement;
  close: () => void;
  previous: Element | null;
  onKey: (e: KeyboardEvent) => void;
}

const stack: State[] = [];
const states = new WeakMap<HTMLElement, State>();

function handleKey(s: State, e: KeyboardEvent) {
  if (stack[stack.length - 1] !== s) return;
  if (e.key === "Escape") {
    e.preventDefault();
    e.stopPropagation();
    s.close();
    return;
  }
  if (e.key !== "Tab") return;
  const items = focusables(s.el);
  if (!items.length) {
    e.preventDefault();
    s.el.focus();
    return;
  }
  const first = items[0];
  const last = items[items.length - 1];
  const active = document.activeElement;
  const inside = active instanceof Node && s.el.contains(active);
  if (e.shiftKey && (active === first || active === s.el || !inside)) {
    e.preventDefault();
    last.focus();
  } else if (!e.shiftKey && (active === last || !inside)) {
    e.preventDefault();
    first.focus();
  }
}

export const vDialog: Directive<HTMLElement, () => void> = {
  mounted(el, binding) {
    const s: State = { el, close: binding.value, previous: document.activeElement, onKey: () => {} };
    s.onKey = (e) => handleKey(s, e);
    states.set(el, s);
    stack.push(s);
    el.setAttribute("aria-modal", "true");
    if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "-1");
    document.addEventListener("keydown", s.onKey);
    // Focus after the content has rendered; the dialog itself if nothing inside can take it.
    requestAnimationFrame(() => {
      if (!el.isConnected || el.contains(document.activeElement)) return;
      (focusables(el)[0] ?? el).focus();
    });
  },
  updated(el, binding) {
    const s = states.get(el);
    if (s) s.close = binding.value;
  },
  unmounted(el) {
    const s = states.get(el);
    if (!s) return;
    document.removeEventListener("keydown", s.onKey);
    const i = stack.indexOf(s);
    if (i >= 0) stack.splice(i, 1);
    states.delete(el);
    if (s.previous instanceof HTMLElement && s.previous.isConnected) s.previous.focus();
  },
};
