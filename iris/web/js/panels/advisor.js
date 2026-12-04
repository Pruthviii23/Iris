// Advisor: housekeeping suggestions. Iris only opens the right folder or
// Settings page; it never deletes anything on its own.

import { h, panel, setText } from "../core/dom.js";
import { bytes } from "../core/format.js";

export default {
  id: "advisor",
  area: "advisor",
  mount({ store, api }) {
    const p = panel({ id: "advisor", title: "Suggestions", bodyClass: "panel-b flush" });
    const list = h("ul", { class: "advice" });
    p.body.append(list);
    let checked = false;

    function render() {
      const items = [...store.suggestions].sort((a, b) => (b.severity === "warn") - (a.severity === "warn") || (b.bytes ?? 0) - (a.bytes ?? 0));
      const reclaim = items.reduce((s, i) => s + (i.source === "advisor" && /temp|downloads|recycle/.test(i.id) ? i.bytes ?? 0 : 0), 0);
      setText(p.meta, items.length ? `${items.length} open${reclaim ? `, about ${bytes(reclaim)} reclaimable` : ""}` : "");
      if (!items.length) {
        list.replaceChildren(h("li", { class: "empty", style: { display: "block" } },
          h("b", {}, checked ? "Nothing to tidy right now." : "First check runs shortly after start."),
          "Iris looks at temp files, old downloads, the Recycle Bin, startup apps, drive space, uptime and apps that quietly burn CPU or memory. Rechecked every 30 minutes."));
        return;
      }
      list.replaceChildren(...items.map((s) =>
        h("li", {},
          h("div", { class: "t" }, s.title),
          h("div", { class: "d" }, s.detail),
          h("div", { class: "acts" }, (s.actions || []).map((a, i) =>
            h("button", {
              class: "btn", type: "button",
              onclick: async (e) => {
                e.currentTarget.disabled = true;
                try {
                  await api.post("/api/act", { id: s.id, action: i });
                } catch (err) {
                  console.warn(err);
                } finally {
                  e.currentTarget.disabled = false;
                }
              },
            }, a.label))))));
    }

    store.on("hello", render);
    store.on("suggestions", () => {
      checked = true;
      render();
    });
    return p.root;
  },
};
