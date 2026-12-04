// Tiny DOM helpers. No framework: panels own their nodes and update them in place.

export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style" && typeof v === "object") {
      // custom properties (--x) only work through setProperty
      for (const [sk, sv] of Object.entries(v)) {
        if (sk.startsWith("--")) el.style.setProperty(sk, sv);
        else el.style[sk] = sv;
      }
    }
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "text") el.textContent = v;
    else if (k === "html") el.innerHTML = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

/** Set text only when it changed: avoids layout work on every tick. */
export function setText(el, text) {
  const s = String(text);
  if (el.textContent !== s) el.textContent = s;
}

export function setAttr(el, name, value) {
  const s = value == null ? null : String(value);
  if (el.getAttribute(name) !== s) {
    if (s == null) el.removeAttribute(name);
    else el.setAttribute(name, s);
  }
}

/** A standard panel shell: header (title, meta, tools) + body. */
export function panel({ id, title, meta = "", tools = [], bodyClass = "panel-b", cls = "" }) {
  const metaEl = h("span", { class: "panel-meta num" }, meta);
  const toolsEl = h("div", { class: "panel-tools" }, tools);
  const body = h("div", { class: bodyClass });
  const root = h(
    "section",
    { class: `panel ${cls}`, "data-panel": id, "aria-label": title },
    h("header", { class: "panel-h" }, h("h2", {}, title), metaEl, toolsEl),
    body,
  );
  return { root, body, meta: metaEl, tools: toolsEl };
}

/** Segmented control. Returns the element; calls onChange(value). */
export function segmented(options, value, onChange) {
  const el = h("div", { class: "seg", role: "group" });
  const buttons = options.map(([v, label]) =>
    h("button", {
      type: "button",
      "aria-pressed": String(v === value),
      onclick: () => {
        buttons.forEach((b, i) => b.setAttribute("aria-pressed", String(options[i][0] === v)));
        onChange(v);
      },
    }, label),
  );
  el.append(...buttons);
  return el;
}
