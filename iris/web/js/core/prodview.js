// Productivity, in detail: the score and what it's made of, focus quality, the
// day hour by hour, and every activity with its category, which you can change.

import { h, segmented, setText } from "./dom.js";
import { clock, dur } from "./format.js";
import { tok } from "./plot.js";
import { api } from "./socket.js";
import { drawer, tip } from "./ui.js";
import { appIcon, noteBody, openApp } from "./appview.js";

const RANGES = [
  ["today", "Today"],
  ["yesterday", "Yesterday"],
  ["week", "7 days"],
];
const SOURCE = { you: "your choice", rule: "rule", model: "sorted by the model", default: "not sorted yet" };
export const levelVar = (level) => `var(--prod-${Math.max(0, Math.min(4, level))})`;
const pctOf = (a, b) => (b ? Math.round((a / b) * 100) : 0);

/** One sentence that names the shape of the day. */
export function verdict(r) {
  if (r.score == null) return "Not enough activity yet to score.";
  const top = r.categories?.[0] && [...r.categories].sort((a, b) => b.seconds - a.seconds)[0];
  const p = pctOf(r.split.productive, r.total);
  const d = pctOf(r.split.distracting, r.total);
  const lead = top ? `Mostly ${top.label.toLowerCase()}` : "";
  if (p >= 60) return `${lead}. ${p}% of your time was productive.`;
  if (d >= 35) return `${lead}. ${d}% went to distractions.`;
  return `${lead}. ${p}% productive, ${d}% distracting.`;
}

function bins(canvas, data) {
  const dpr = devicePixelRatio || 1;
  const w = canvas.clientWidth;
  const hh = canvas.clientHeight;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(hh * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, hh);
  const items = data.items;
  const n = items.length;
  const axis = 16;
  const top = 4;
  const ch = hh - axis - top;
  const cap = data.unit === "hour" ? 3600 : Math.max(3600, ...items.map((b) => b.p + b.n + b.d));
  const gap = n > 12 ? 3 : 8;
  const bw = (w - gap * (n - 1)) / n;
  ctx.font = `10px ${getComputedStyle(document.body).getPropertyValue("--font-num")}`;
  ctx.textAlign = "center";
  const colors = { p: tok("--prod-4"), n: tok("--prod-2"), d: tok("--prod-0") };
  items.forEach((b, i) => {
    const x = i * (bw + gap);
    ctx.fillStyle = tok("--bg-2");
    ctx.fillRect(x, top, bw, ch);
    let y = top + ch;
    for (const k of ["p", "n", "d"]) {
      const v = (b[k] / cap) * ch;
      if (v <= 0) continue;
      ctx.fillStyle = colors[k];
      ctx.fillRect(x, y - v, bw, v);
      y -= v;
    }
    const d = new Date(b.t * 1000);
    const label = data.unit === "hour" ? (i % 3 === 0 ? String(d.getHours()).padStart(2, "0") : "")
      : d.toLocaleDateString(undefined, { weekday: "short" });
    if (label) {
      ctx.fillStyle = tok("--fg-4");
      ctx.fillText(label, x + bw / 2, hh - 3);
    }
  });
  canvas.onmousemove = (e) => {
    const r = canvas.getBoundingClientRect();
    const i = Math.floor((e.clientX - r.left) / (bw + gap));
    const b = items[i];
    if (!b) return tip.hide();
    const d = new Date(b.t * 1000);
    const when = data.unit === "hour"
      ? `${String(d.getHours()).padStart(2, "0")}:00 to ${String((d.getHours() + 1) % 24).padStart(2, "0")}:00`
      : d.toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" });
    const t = b.p + b.n + b.d;
    tip.show([h("b", {}, when), h("div", { class: "num" },
      t ? `productive ${dur(b.p)}  neutral ${dur(b.n)}  distracting ${dur(b.d)}` : "nothing recorded")], e.clientX, e.clientY);
  };
  canvas.onmouseleave = () => tip.hide();
}

export function openProductivity({ store, range = "today" }) {
  let current = range;
  let rep = null;
  let els = null;
  let unsub = [];

  async function load() {
    els.root.classList.add("loading");
    try {
      rep = await api.get(`/api/productivity?range=${current}`);
      const busy = els.noteBusy;
      render();
      if (rep.note_stale && !busy) writeNote(); // out of date: refresh it while you look
    } catch (e) {
      els.root.replaceChildren(h("div", { class: "empty" }, h("b", {}, "Couldn't load productivity."), e.message));
    } finally {
      els.root?.classList.remove("loading");
    }
  }

  function render() {
    const r = rep;
    setText(els.meta, r.range.label);
    // ---- score
    const hist = (r.history ?? []).filter((d) => d.score != null && d.total >= 600);
    const avg = hist.length ? Math.round(hist.reduce((a, d) => a + d.score, 0) / hist.length) : null;
    const delta = r.score != null && avg != null && r.range.key !== "week" ? r.score - avg : null;
    els.score.replaceChildren(
      h("div", { class: "pv-score" }, h("b", { class: "num" }, r.score ?? "--"), h("small", { class: "num" }, "/100")),
      h("div", { class: "pv-verdict" },
        h("p", {}, verdict(r)),
        h("span", { class: "num muted" }, [
          `${dur(r.total)} active`,
          delta != null ? `${delta >= 0 ? "+" : ""}${delta} vs your 7-day average (${avg})` : hist.length ? "" : "Your average appears after a few days",
        ].filter(Boolean).join("  "))));

    // ---- composition
    const cats = r.categories ?? [];
    els.bar.replaceChildren(...cats.map((c) => h("i", {
      style: { flexGrow: String(c.seconds), background: levelVar(c.level) },
      title: `${c.label}: ${dur(c.seconds)}`,
    })));
    els.legend.replaceChildren(...cats.map((c) => h("div", { class: "pv-leg" },
      h("i", { style: { background: levelVar(c.level) } }),
      h("span", {}, c.label),
      h("em", { class: "num" }, dur(c.seconds)),
      h("em", { class: "num muted" }, `${pctOf(c.seconds, r.total)}%`))));

    // ---- focus
    const f = r.focus;
    els.focus.replaceChildren(...[
      ["Deep work", dur(f.deep), f.deep_blocks ? `${f.deep_blocks} block${f.deep_blocks > 1 ? "s" : ""} of 25m+` : "no 25m+ block yet"],
      ["Longest focus", dur(f.longest), "productive, no break over 2m"],
      ["App switches", f.switches_per_hour != null ? `${Math.round(f.switches_per_hour)}/h` : String(f.switches), `${f.switches} in total`],
      ["Per app", f.per_app != null ? dur(f.per_app) : "--", "average stay before switching"],
    ].map(([k, v, s]) => h("div", { class: "stat" }, h("span", {}, k), h("b", { class: "num" }, v), h("small", {}, s))));
    els.blocks.replaceChildren(...(r.blocks.length
      ? r.blocks.map((b) => h("li", {},
          h("span", { class: "num" }, `${clock(b.start)} to ${clock(b.end)}`),
          h("span", { class: "b-what" }, b.what.join(", ")),
          h("em", { class: "num" }, dur(b.work))))
      : [h("li", { class: "none" }, "No deep work block in this range. One is 25 minutes of building, creating or learning without a detour longer than 2 minutes.")]));

    // ---- across the day
    setText(els.binsHead, r.bins.unit === "hour" ? "Hour by hour" : "Day by day");
    requestAnimationFrame(() => bins(els.bins, r.bins));

    renderNote();
    renderActivities();
    els.pending.hidden = !r.pending;
    setText(els.pending, r.pending
      ? `${r.pending} ${r.pending === 1 ? "activity hasn't" : "activities haven't"} been sorted yet and count as neutral. The local model sorts them every few minutes, or pick a category below.`
      : "");
  }

  function renderNote() {
    els.note.replaceChildren(...noteBody({
      note: rep?.note, busy: els.noteBusy, canWrite: rep?.total,
      empty: "A short review of this range from the local model.", write: writeNote,
    }));
  }

  async function writeNote() {
    if (els.noteBusy) return;
    els.noteBusy = true;
    renderNote();
    try {
      rep.note = await api.post("/api/productivity/note", { range: current }).then((x) => x.json());
      rep.note_stale = false;
    } catch (e) {
      els.noteBusy = false;
      renderNote();
      els.note.append(h("div", { class: "note-meta" }, `Couldn't write a note: ${e.message}`));
      return;
    }
    els.noteBusy = false;
    renderNote();
  }

  function picker(key, category, source) {
    const sel = h("select", { class: "cat-select", "aria-label": "Category", title: `Category (${SOURCE[source] ?? source})` },
      rep.levels.map((c) => h("option", { value: c.id, selected: c.id === category }, c.label)),
      source === "you" ? h("option", { value: "__reset" }, "Use the default") : null);
    sel.style.setProperty("--lv", levelVar(rep.levels.find((c) => c.id === category)?.level ?? 2));
    sel.addEventListener("click", (e) => e.stopPropagation());
    sel.addEventListener("change", async () => {
      const value = sel.value === "__reset" ? null : sel.value;
      sel.disabled = true;
      try {
        await api.post("/api/productivity/choice", { key, category: value });
      } finally {
        load();
      }
    });
    return sel;
  }

  function renderActivities() {
    const byCat = new Map(rep.levels.map((c) => [c.id, { ...c, acts: [] }]));
    for (const a of rep.activities) byCat.get(a.category)?.acts.push(a);
    const groups = [...byCat.values()].filter((g) => g.acts.length);
    els.acts.replaceChildren(...groups.map((g) => h("section", { class: "pv-cat" },
      h("div", { class: "pv-cat-h" },
        h("i", { style: { background: levelVar(g.level) } }),
        h("span", {}, g.label),
        h("small", {}, g.about),
        h("em", { class: "num" }, dur(g.acts.reduce((s, a) => s + a.seconds, 0)))),
      ...g.acts.map((a) => {
        const name = a.kind === "site" ? a.label : a.app;
        const head = h("summary", {},
          h("span", { class: "chev", "aria-hidden": "true" }),
          a.kind === "app" ? appIcon(a.exe, a.app, 16) : h("span", { class: "ico mono site" }, a.label[0]?.toUpperCase() ?? "?"),
          h("span", { class: "a-name", title: name }, name),
          h("span", { class: "a-sub" }, a.mixed ? "mixed" : a.kind === "site" ? "site" : ""),
          h("em", { class: "num" }, dur(a.seconds)),
          picker(a.key, a.category, a.source));
        const d = h("details", { class: "pv-act" }, head,
          h("ul", { class: "items" }, a.items.map((it) => h("li", {},
            h("span", { class: "i-title", title: it.title }, it.title),
            h("span", { class: "i-sub num" }, clock(it.last)),
            h("em", { class: "num" }, dur(it.seconds)),
            it.category !== a.category || a.mixed || a.kind === "site" ? picker(it.key, it.category, it.source) : h("span")))));
        if (a.kind === "app") {
          const more = h("button", { class: "btn ghost sm", type: "button" }, `What you did in ${a.app}`);
          more.addEventListener("click", () => openApp({ label: a.app, key: a.exe, range: current === "week" ? "week" : "today", store }));
          d.append(h("div", { class: "pv-more" }, more));
        }
        return d;
      }))));
  }

  drawer.open({
    title: "Productivity",
    wide: true,
    render(body, meta) {
      const seg = segmented(RANGES, current, (v) => {
        current = v;
        load();
      });
      const score = h("div", { class: "pv-head" });
      const bar = h("div", { class: "pv-bar" });
      const legend = h("div", { class: "pv-legend" });
      const focus = h("div", { class: "stats row pv-focus" });
      const blocks = h("ul", { class: "pv-blocks" });
      const binsHead = h("div", { class: "subhead" }, "Hour by hour");
      const binsEl = h("canvas", { class: "pv-bins" });
      const note = h("div", { class: "note" });
      const pending = h("div", { class: "pv-pending", hidden: true });
      const acts = h("div", { class: "pv-acts" });
      const root = h("div", { class: "app-view pv" },
        h("div", { class: "app-range" }, seg),
        score, bar, legend, note,
        h("div", { class: "subhead" }, "Focus"), focus, blocks,
        binsHead, binsEl,
        h("div", { class: "subhead" }, "What the time went to"), pending, acts,
        h("p", { class: "pv-method" },
          "How this works: each activity has a level from 0 (social feeds) to 4 (building, creating). The score is the time-weighted average, scaled to 100, the method RescueTime calls the Productivity Pulse. Unsorted time counts as neutral. Rules live in iris/productivity/rules.toml; your choices here always win."));
      body.append(root);
      els = { root, meta, score, bar, legend, focus, blocks, binsHead, bins: binsEl, note, pending, acts, noteBusy: false };
      load();
      unsub.push(store.on("productivity", () => {
        if (current === "today" && els && !els.root.querySelector("select:focus, details[open]")) load();
      }));
      // the background writer (analyzers/autonotes.py) refreshes today's review
      const mine = (kind) => current === "today" && kind?.startsWith("prod:today:");
      unsub.push(store.on("note_status", (m) => {
        if (els && rep && mine(m.kind)) {
          els.noteBusy = m.busy;
          renderNote();
        }
      }));
      unsub.push(store.on("note", (m) => {
        if (els && rep && mine(m.note?.kind)) {
          rep.note = m.note;
          els.noteBusy = false;
          renderNote();
        }
      }));
    },
    close() {
      unsub.forEach((u) => u());
      unsub = [];
      els = null;
      tip.hide();
    },
  });
}
