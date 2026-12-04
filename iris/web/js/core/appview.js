// The application view: one drawer for "what did I do in this app?".
// It renders whatever a lens returns (groups, items, sections, actions) without
// knowing which app it is, so a new lens on the server needs no code here.

import { h, segmented, setText } from "./dom.js";
import { bytes, clock, dur, pct, rate } from "./format.js";
import { sparkline, tok } from "./plot.js";
import { api } from "./socket.js";
import { drawer } from "./ui.js";

const RANGES = [
  ["today", "Today"],
  ["session", "This session"],
  ["week", "7 days"],
];

/**
 * The contents of a model-note box, shared by every view that has one.
 * While a rewrite runs, the old note stays readable, marked as updating.
 */
export function noteBody({ note, busy, canWrite, empty, write, rewriteLabel = "Rewrite", writeLabel = "Write note" }) {
  const btn = (text) => {
    const b = h("button", { class: "btn ghost sm", type: "button" }, text);
    b.addEventListener("click", write);
    return b;
  };
  if (note) {
    return [
      h("p", { class: `note-text${busy ? " updating" : ""}` }, note.text),
      h("div", { class: "note-meta num" },
        busy ? h("span", { class: "writing" }, h("i"), "Updating") : `${note.model}  ${clock(note.ts)}`,
        busy ? null : btn(rewriteLabel)),
    ];
  }
  if (busy) return [h("div", { class: "writing" }, h("i"), "Writing a note")];
  if (canWrite) return [h("div", { class: "note-meta" }, empty, btn(writeLabel))];
  return [];
}

/** App icon with a monogram fallback. */
export function appIcon(key, label, size = 20) {
  const mono = h("span", { class: "ico mono", style: { width: `${size}px`, height: `${size}px`, fontSize: `${Math.round(size * 0.5)}px` } },
    (label || "?").trim()[0]?.toUpperCase() ?? "?");
  if (!key) return mono;
  const img = h("img", { class: "ico", src: `/api/icon/${encodeURIComponent(key)}`, alt: "", width: size, height: size, loading: "lazy", decoding: "async" });
  img.addEventListener("error", () => img.replaceWith(mono), { once: true });
  return img;
}

/** Run a registered action; give quiet feedback on the button. */
export async function launch(action, btn) {
  if (!action?.id) return;
  const label = btn?.textContent;
  if (btn) btn.disabled = true;
  try {
    await api.post("/api/launch", { id: action.id });
    if (btn && btn.classList.contains("btn")) btn.textContent = "Opened";
  } catch (e) {
    if (btn && btn.classList.contains("btn")) btn.textContent = "Couldn't open";
    console.warn("[iris] launch failed", e);
  } finally {
    setTimeout(() => {
      if (btn) {
        btn.disabled = false;
        if (btn.classList.contains("btn") && label) btn.textContent = label;
      }
    }, 1400);
  }
}

function openBtn(action, text = "Open") {
  if (!action?.id) return null;
  const b = h("button", { class: "btn ghost sm", type: "button", title: action.label ?? text }, text);
  b.addEventListener("click", (e) => {
    e.stopPropagation();
    e.preventDefault();
    launch(action, b);
  });
  return b;
}

function band(canvas, spans, start, end) {
  const dpr = devicePixelRatio || 1;
  const w = canvas.clientWidth;
  const hh = canvas.clientHeight;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(hh * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = tok("--bg-2");
  ctx.fillRect(0, 4, w, hh - 8);
  const X = (t) => ((t - start) / (end - start || 1)) * w;
  ctx.fillStyle = tok("--accent");
  for (const [a, b] of spans) ctx.fillRect(X(a), 4, Math.max(1, X(b) - X(a)), hh - 8);
}

/**
 * open({label, key, range, store})
 * range: "today" | "session" | "week" | "day:YYYY-MM-DD" | "block:<start>"
 */
export function openApp({ label, key = null, range = "today", store = null, rangeLabel = null }) {
  let current = range;
  let report = null;
  let els = null;
  let unsub = [];

  const fixed = !RANGES.some(([v]) => v === range);

  async function load() {
    els.body.classList.add("loading");
    try {
      const q = new URLSearchParams({ label, range: current });
      if (key) q.set("key", key);
      report = await api.get(`/api/app?${q}`);
      if (!key && report.key) key = report.key;
      render();
      if (report.note_stale) writeNote(); // out of date: refresh it while you look
    } catch (e) {
      els.body.replaceChildren(h("div", { class: "empty" }, h("b", {}, "Couldn't load this app."), e.message));
    } finally {
      els.body.classList.remove("loading");
    }
  }

  function render() {
    const r = report;
    setText(els.meta, r.key ?? "");
    els.icon.replaceWith((els.icon = appIcon(r.key, r.app, 40)));
    els.launch.replaceChildren(...[openBtn(r.launch, `Open ${r.launch?.label ?? ""}`.trim())].filter(Boolean));
    els.launch.querySelector("button")?.classList.remove("ghost", "sm");

    const stats = [
      ["Focus", dur(r.total)],
      [r.noun, String(r.groups.length)],
      ["First", r.first ? clock(r.first) : "--"],
      ["Last", r.last ? clock(r.last) : "--"],
    ];
    els.stats.replaceChildren(...stats.map(([k, v]) => h("div", { class: "stat" }, h("span", {}, k), h("b", { class: "num" }, v))));
    requestAnimationFrame(() => band(els.band, r.spans ?? [], r.range.start, r.range.end));
    setText(els.bandL, clock(r.range.start));
    setText(els.bandR, clock(r.range.end));
    renderNote();

    const total = Math.max(1, ...r.groups.map((g) => g.seconds));
    els.groupsHead.replaceChildren(h("span", {}, r.noun), h("span", { class: "num muted" }, r.groups.length ? `${r.groups.length}` : ""));
    els.groups.replaceChildren(...(r.groups.length
      ? r.groups.map((g, i) => {
          const open = i === 0 && g.items.length > 0;
          const d = h("details", { class: "grp", open },
            h("summary", {},
              h("span", { class: "chev", "aria-hidden": "true" }),
              h("span", { class: "g-name", title: g.name }, g.name),
              h("span", { class: "g-sub", title: g.sub ?? "" }, g.sub ?? ""),
              h("s", { class: "g-bar" }, h("b", { style: { width: `${(g.seconds / total) * 100}%` } })),
              h("em", { class: "num" }, dur(g.seconds)),
              h("span", { class: "g-act" }, openBtn(g.action))),
            g.items.length
              ? h("ul", { class: "items" }, g.items.map((it) =>
                  h("li", {},
                    h("span", { class: "i-title", title: it.title }, it.title),
                    h("span", { class: "i-sub num" }, it.sub ?? ""),
                    h("em", { class: "num" }, it.seconds ? dur(it.seconds) : ""),
                    h("span", { class: "g-act" }, openBtn(it.action)))))
              : null);
          if (!g.items.length) d.classList.add("leaf");
          return d;
        })
      : [h("div", { class: "empty" }, h("b", {}, "Nothing recorded in this range."), "Iris records which window has focus. Try a wider range.")]));

    els.sections.replaceChildren(...(r.sections ?? []).map((s) =>
      h("section", { class: `sect sect-${s.style}` },
        h("div", { class: "subhead" }, s.title),
        s.style === "chips"
          ? h("div", { class: "chips" }, s.items.map((it) => {
              const c = h(it.action ? "button" : "span", { class: "chip", type: it.action ? "button" : null, title: it.sub ?? "" }, it.title,
                it.sub ? h("small", { class: "num" }, it.sub) : null);
              if (it.action) c.addEventListener("click", () => launch(it.action, c));
              return c;
            }))
          : h("ul", { class: "items" }, s.items.map((it) =>
              h("li", {},
                h("span", { class: "i-title", title: it.title }, it.title),
                h("span", { class: "i-sub num" }, it.sub ?? ""),
                h("em", {}),
                h("span", { class: "g-act" }, openBtn(it.action))))))));
    renderLive();
  }

  function renderNote() {
    els.note.replaceChildren(...noteBody({
      note: report?.note, busy: els.noteBusy, canWrite: report && (report.total || report.groups.length),
      empty: "A short note from the local model about this app, for this range.", write: writeNote,
    }));
  }

  async function writeNote() {
    if (els.noteBusy) return;
    els.noteBusy = true;
    renderNote();
    try {
      report.note = await api.post("/api/app/note", { label, key, range: current }).then((r) => r.json());
      report.note_stale = false;
    } catch (e) {
      els.noteBusy = false;
      renderNote();
      els.note.append(h("div", { class: "note-meta" }, `Couldn't write a note: ${e.message}`));
      return;
    }
    els.noteBusy = false;
    renderNote();
  }

  function renderLive() {
    const row = store?.detail("procs")?.rows.find((x) => x.key === (key ?? "").toLowerCase());
    if (!row) {
      els.live.hidden = true;
      return;
    }
    els.live.hidden = false;
    if (row.exe) {
      setText(els.path, row.exe);
      els.path.title = row.exe;
    }
    const now = Date.now() / 1000;
    els.liveKv.replaceChildren(...[
      ["CPU now", `${pct(row.cpu)}%`],
      ["Memory", bytes(row.mem)],
      ["Disk I/O", rate(row.io)],
      ["Processes", String(row.count)],
      ["Threads", String(row.threads)],
      ["Running for", row.started ? dur(now - row.started) : "--"],
    ].flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
    sparkline(els.liveSpark, row.hist, { color: tok("--c-cpu"), min: 0, floor: 5, width: 1.5 });
  }

  drawer.open({
    title: label,
    wide: true,
    render(body, meta) {
      const icon = h("span");
      const path = h("div", { class: "path" });
      const launchEl = h("div", { class: "app-launch" });
      const rangeEl = fixed
        ? h("span", { class: "range-label num" }, rangeLabel ?? "Selected session")
        : segmented(RANGES, current, (v) => {
            current = v;
            load();
          });
      const stats = h("div", { class: "stats row" });
      const bandEl = h("canvas", { class: "mini-band" });
      const bandL = h("span", { class: "num" });
      const bandR = h("span", { class: "num" });
      const note = h("div", { class: "note" });
      const groupsHead = h("div", { class: "subhead split" });
      const groups = h("div", { class: "groups" });
      const sections = h("div", { class: "sections" });
      const liveSpark = h("canvas");
      const liveKv = h("dl", { class: "kv num" });
      const live = h("section", { class: "live-sec", hidden: true },
        h("div", { class: "subhead" }, "Right now (CPU, last 2 minutes)"), liveSpark, liveKv);
      const content = h("div", { class: "app-view" },
        h("div", { class: "app-head" }, icon, h("div", { class: "app-id" }, h("h3", {}, label), path), launchEl),
        h("div", { class: "app-range" }, rangeEl),
        stats,
        h("div", { class: "band-wrap" }, bandEl, h("div", { class: "band-ticks" }, bandL, bandR)),
        note, groupsHead, groups, sections, live);
      body.append(content);
      els = { body: content, meta, icon, path, launch: launchEl, stats, band: bandEl, bandL, bandR, note, groupsHead, groups, sections, live, liveSpark, liveKv, noteBusy: false };
      load();
      if (store) {
        unsub.push(store.on("sample:procs", () => els && renderLive()));
        // notes written in the background (analyzers/autonotes.py) appear live
        const mine = (kind) => current === "today" && kind?.startsWith(`app:${label}:today:`);
        unsub.push(store.on("note_status", (m) => {
          if (els && report && mine(m.kind)) {
            els.noteBusy = m.busy;
            renderNote();
          }
        }));
        unsub.push(store.on("note", (m) => {
          if (els && report && mine(m.note?.kind)) {
            report.note = m.note;
            els.noteBusy = false;
            renderNote();
          }
        }));
      }
    },
    close() {
      unsub.forEach((u) => u());
      unsub = [];
      els = null;
    },
  });
}
