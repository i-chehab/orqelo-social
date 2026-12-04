import { describe, expect, it, vi } from "vitest";
import { createApp, defineComponent, h, nextTick, ref, withDirectives } from "vue";
import { vDialog } from "../lib/dialog";

const raf = () => new Promise((r) => requestAnimationFrame(() => r(null)));
const key = (k: string, shift = false) =>
  document.dispatchEvent(new KeyboardEvent("keydown", { key: k, shiftKey: shift, bubbles: true, cancelable: true }));

function mount(open: ReturnType<typeof ref<boolean>>, onClose: () => void) {
  const root = document.createElement("div");
  document.body.appendChild(root);
  const opener = document.createElement("button");
  opener.textContent = "open";
  document.body.appendChild(opener);
  opener.focus();
  const C = defineComponent(() => () =>
    open.value
      ? withDirectives(h("div", { role: "dialog" }, [
          h("button", { id: "a" }, "A"), h("input", { id: "b" }), h("button", { id: "c", disabled: true }, "C"),
          h("button", { id: "d" }, "D"),
        ]), [[vDialog, onClose]])
      : null);
  createApp(C).mount(root);
  return opener;
}

describe("v-dialog", () => {
  it("focuses inside, traps Tab, closes on Esc and returns focus", async () => {
    const open = ref(true);
    const close = vi.fn(() => (open.value = false));
    const opener = mount(open, close);
    await raf();
    expect(document.activeElement?.id).toBe("a");

    (document.getElementById("d") as HTMLElement).focus();
    key("Tab");
    expect(document.activeElement?.id).toBe("a"); // wraps forward, skipping the disabled button
    key("Tab", true);
    expect(document.activeElement?.id).toBe("d"); // wraps backward

    key("Escape");
    expect(close).toHaveBeenCalledOnce();
    await nextTick();
    expect(document.querySelector("[role=dialog]")).toBeNull();
    expect(document.activeElement).toBe(opener);
    key("Escape");
    expect(close).toHaveBeenCalledOnce(); // listener removed
  });

  it("marks the dialog modal", async () => {
    const open = ref(true);
    mount(open, () => {});
    await raf();
    expect(document.querySelector("[role=dialog]")?.getAttribute("aria-modal")).toBe("true");
  });
});
