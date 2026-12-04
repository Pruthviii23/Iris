// Shared UI services: frame scheduling, the drawer, the tooltip.

import { h } from "./dom.js";

// ---- frame: coalesce redraws into one animation frame; skip while hidden.
const pending = new Set();
let raf = 0;
function flush() {
  raf = 0;
  const fns = [...pending];
  pending.clear();
  for (const fn of fns) {
    try {
      fn();
    } catch (e) {
      console.error("[iris] draw failed", e);
    }
  }
}
export function frame(fn) {
  pending.add(fn);
  if (!raf && !document.hidden) raf = requestAnimationFrame(flush);
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && pending.size && !raf) raf = requestAnimationFrame(flush);
});

// ---- tooltip
const tipEl = h("div", { class: "tip", role: "tooltip" });
document.body.append(tipEl);
export const tip = {
  show(content, x, y) {
    tipEl.replaceChildren(...(Array.isArray(content) ? content : [content]));
    tipEl.dataset.show = "true";
    const r = tipEl.getBoundingClientRect();
    const left = Math.min(x + 12, window.innerWidth - r.width - 8);
    const top = y + r.height + 20 > window.innerHeight ? y - r.height - 12 : y + 16;
    tipEl.style.left = `${Math.max(8, left)}px`;
    tipEl.style.top = `${top}px`;
  },
  hide() {
    tipEl.dataset.show = "false";
  },
};

// ---- drawer (right side, list underneath stays mounted)
const titleEl = h("h2", {});
const metaEl = h("span", { class: "panel-meta num" });
const bodyEl = h("div", { class: "drawer-b" });
const closeBtn = h("button", { class: "btn ghost", type: "button", "aria-label": "Close" }, "Close", h("span", { class: "kbd" }, "Esc"));
const drawerEl = h(
  "aside",
  { class: "drawer", "data-open": "false", role: "dialog", "aria-modal": "true" },
  h("header", { class: "panel-h" }, titleEl, metaEl, h("div", { class: "panel-tools" }, closeBtn)),
  bodyEl,
);
const scrim = h("div", { class: "drawer-scrim" });
document.body.append(drawerEl, scrim);

let onClose = null;
let lastFocus = null;
export const drawer = {
  open({ title, meta = "", render, close, wide = false }) {
    if (drawerEl.dataset.open === "true") onClose?.();
    drawerEl.dataset.wide = String(wide);
    lastFocus = document.activeElement;
    titleEl.textContent = title;
    metaEl.textContent = meta;
    bodyEl.replaceChildren();
    onClose = close ?? null;
    render(bodyEl, metaEl);
    drawerEl.dataset.open = "true";
    closeBtn.focus({ preventScroll: true });
  },
  close() {
    if (drawerEl.dataset.open !== "true") return;
    drawerEl.dataset.open = "false";
    onClose?.();
    onClose = null;
    lastFocus?.focus?.({ preventScroll: true });
  },
  get isOpen() {
    return drawerEl.dataset.open === "true";
  },
};
closeBtn.addEventListener("click", () => drawer.close());
scrim.addEventListener("click", () => drawer.close());
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") drawer.close();
});
