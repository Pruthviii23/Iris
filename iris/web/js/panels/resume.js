// Resume: where you left off. The last session (activity until a break of
// 45+ minutes or a sign-off), a short note from the local model, and one-click
// ways back into the apps you use most.

import { h, panel, segmented, setText } from "../core/dom.js";
import { clock, dur } from "../core/format.js";
import { appIcon, launch, openApp } from "../core/appview.js";

export default {
  id: "resume",
  area: "resume",
  mount({ store, api }) {
    let which = "last";
    let data = null;
    let busy = false;
    let auto = true; // fall back to "This session" once, if there is no previous one

    const seg = segmented([["last", "Last session"], ["current", "This session"]], which, (v) => {
      which = v;
      auto = false;
      load();
    });
    const rewrite = h("button", { class: "btn ghost", type: "button" }, "Rewrite note");
    const p = panel({ id: "resume", title: "Resume", cls: "resume", bodyClass: "panel-b flush", tools: [rewrite, seg] });

    const note = h("div", { class: "recap" });
    const apps = h("div", { class: "recap-apps" });
    const pick = h("div", { class: "pickup" });
    p.body.append(h("div", { class: "resume-grid" }, h("div", { class: "resume-left" }, note, apps), pick));

    async function load() {
      try {
        data = await api.get(`/api/resume?which=${which}`);
      } catch (e) {
        note.replaceChildren(h("div", { class: "empty" }, `Couldn't load: ${e.message}`));
        return;
      }
      if (auto && which === "last" && !data.block) {
        auto = false;
        which = "current";
        seg.querySelectorAll("button").forEach((b, i) => b.setAttribute("aria-pressed", String(i === 1)));
        data = await api.get(`/api/resume?which=current`);
        data.fellBack = true;
      }
      render();
      if (data.note_stale && !busy) writeNote(); // this session moved on: refresh its recap
    }

    function render() {
      const b = data.block;
      setText(p.meta, b ? b.label : "");
      rewrite.hidden = !b || !data.note || !store.llm.enabled;

      // note
      note.replaceChildren();
      if (!b) {
        note.append(h("div", { class: "empty" },
          h("b", {}, which === "last" ? "No earlier session yet." : "Nothing recorded yet in this session."),
          "A session is your activity until a break of 45 minutes or more. The recap of your last one is written when you come back."));
      } else if (data.note) {
        // while a rewrite runs, the old recap stays readable, marked as updating
        const [body, pickup] = splitPickup(data.note.text);
        const cls = busy ? " updating" : "";
        note.append(h("p", { class: `recap-text${cls}` }, body));
        if (pickup) note.append(h("p", { class: `recap-pick${cls}` }, h("span", {}, "Pick up"), pickup));
        note.append(h("div", { class: "note-meta num" }, busy
          ? h("span", { class: "writing" }, h("i"), "Updating")
          : `${data.note.model}  written ${clock(data.note.ts)}`));
      } else if (busy) {
        note.append(h("div", { class: "writing" }, h("i"), `${store.llm.model ?? "Model"} is writing your recap`));
      } else if (store.llm.enabled) {
        const write = h("button", { class: "btn", type: "button" }, which === "last" ? "Write recap" : "Recap this session so far");
        write.addEventListener("click", writeNote);
        note.append(h("div", { class: "recap-empty" },
          h("p", {}, which === "last"
            ? "The recap is written automatically a few minutes after Iris starts."
            : "This session's recap is kept up to date every few minutes while you work. You can ask for one now."), write));
      }
      if (data.fellBack) note.append(h("div", { class: "note-meta" }, "No earlier session yet, so this shows the current one."));

      // apps in that session
      apps.replaceChildren(...(b ? [
        h("div", { class: "subhead" }, "Where the time went"),
        h("div", { class: "app-chips" }, data.apps.filter((a) => a.seconds >= 30).map((a) =>
          h("button", {
            class: "app-chip", type: "button", title: `What you did in ${a.app}`,
            onclick: () => openApp({ label: a.app, key: a.key, range: `block:${b.start}`, store, rangeLabel: b.label }),
          }, appIcon(a.key, a.app, 16), h("span", {}, a.app), h("em", { class: "num" }, dur(a.seconds))))),
      ] : []));

      // pick up
      pick.replaceChildren(...data.pickup.map((c) => {
        const open = h("button", { class: "btn sm", type: "button", title: `Open ${c.label}` }, "Open");
        open.addEventListener("click", () => launch(c.launch, open));
        const head = h("div", { class: "pk-head" },
          h("button", {
            class: "pk-app", type: "button", title: `What you did in ${c.label}`,
            onclick: () => openApp({ label: c.app, key: c.key, range: b ? `block:${b.start}` : "today", store, rangeLabel: b?.label }),
          }, appIcon(c.key, c.label, 20), h("span", {}, c.label)),
          h("span", { class: "num muted" }, c.seconds ? dur(c.seconds) : ""),
          open);
        const items = c.items.length
          ? h("ul", { class: "pk-items" }, c.items.map((it) => {
              const btn = h("button", { type: "button", title: it.title },
                h("span", { class: "t" }, it.title), h("span", { class: "s num" }, it.sub ?? ""));
              btn.addEventListener("click", () => launch(it.action, btn));
              return h("li", {}, btn);
            }))
          : h("div", { class: "pk-none" }, "Nothing to pick up from this session.");
        return h("section", { class: "pk-col" }, head, items);
      }));
    }

    function splitPickup(text) {
      const m = text.match(/^([\s\S]*?)\n?\s*Pick up:\s*([\s\S]+)$/i);
      return m ? [m[1].trim(), m[2].trim()] : [text.trim(), null];
    }

    async function writeNote() {
      if (busy) return;
      busy = true;
      render();
      try {
        await api.post("/api/resume/note", { which });
      } catch (e) {
        busy = false;
        render();
        note.append(h("div", { class: "note-meta" }, `Couldn't write it: ${e.message}`));
        return;
      }
      busy = false;
      load();
    }
    rewrite.addEventListener("click", writeNote);

    store.on("hello", load);
    store.on("note", (m) => {
      if (m.note?.kind?.startsWith("recap:")) load();
    });
    store.on("note_status", (m) => {
      if (m.kind?.startsWith("recap:") && data?.block && m.kind === `recap:${Math.floor(data.block.start)}`) {
        busy = m.busy;
        render();
      }
    });
    setInterval(load, 5 * 60 * 1000);
    return p.root;
  },
};
