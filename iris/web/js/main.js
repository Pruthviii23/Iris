// Boot: build the shell, mount every registered panel into its area, connect.

import { h, setAttr, setText } from "./core/dom.js";
import { ago, bytes, clock, dur } from "./core/format.js";
import { api, connect } from "./core/socket.js";
import { Store } from "./core/store.js";
import { drawer, frame, tip } from "./core/ui.js";
import panels from "./panels/index.js";

const store = new Store();
const app = { store, api, frame, tip, drawer };

// ---------------------------------------------------------------- top bar
const mark = h("div", { class: "mark", html:
  `<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
     <circle cx="8" cy="8" r="6.5" fill="none" stroke="currentColor" stroke-width="1.25"/>
     <circle cx="8" cy="8" r="2.5" fill="var(--accent)"/>
   </svg><span>IRIS</span>` });
const hostEl = h("div", { class: "host" });
const pip = h("i", { class: "status-pip" });
const statusText = h("span");
const clockEl = h("span", { class: "clock num" });
const live = h("span", { class: "live", "data-state": "off" }, h("i"), h("span", {}, "live"));
const topbar = h("header", { class: "topbar" }, mark, hostEl, h("div", { class: "status-line", role: "status" }, pip, statusText), h("div", { class: "top-right" }, live, clockEl));

// ---------------------------------------------------------------- board
const board = h("main", { class: "board" });
const areas = new Map();
for (const p of [...panels].sort((a, b) => (a.order ?? 0) - (b.order ?? 0))) {
  let el;
  try {
    el = p.mount(app);
  } catch (e) {
    console.error(`[iris] panel ${p.id} failed to mount`, e);
    continue;
  }
  const area = p.area ?? p.id;
  if (!areas.has(area)) {
    const holder = h("div", { class: `stack area-${area}`, style: { gridArea: area } });
    areas.set(area, holder);
    board.append(holder);
  }
  areas.get(area).append(el);
}
// Areas not in the CSS template span the full width instead of breaking the grid.
const known = new Set(["vitals", "resume", "history", "brief", "procs", "side", "activity", "advisor", "storage"]);
for (const [area, holder] of areas) if (!known.has(area)) Object.assign(holder.style, { gridArea: "auto", gridColumn: "1 / -1" });

// ---------------------------------------------------------------- status bar
const sbRunner = h("button", { type: "button", title: "What Iris itself costs. Click for the collector breakdown." });
const sbPlugins = h("span");
const sbDb = h("span");
const sbModel = h("span");
const sbUp = h("span", { class: "right" });
const statusbar = h("footer", { class: "statusbar" }, sbRunner, sbPlugins, sbDb, sbModel, sbUp);

document.body.append(h("div", { class: "shell" }, topbar, board, statusbar));

// ---------------------------------------------------------------- chrome logic
function renderHost() {
  const i = store.info;
  if (!i.host) return;
  hostEl.replaceChildren(h("b", {}, i.host.hostname), h("span", {}, i.host.os));
  document.title = `Iris · ${i.host.hostname}`;
}

function renderStatus() {
  if (!store.connected) {
    setAttr(pip, "data-level", "crit");
    setText(statusText, "Runner not reachable. Retrying.");
    return;
  }
  const recent = store.events.find((e) => Date.now() / 1000 - e.ts < 900 && e.severity !== "info");
  if (recent) {
    setAttr(pip, "data-level", recent.severity);
    setText(statusText, `${recent.title}  (${ago(recent.ts)})`);
  } else {
    setAttr(pip, "data-level", null);
    const n = store.suggestions.length;
    setText(statusText, n ? `Nothing urgent. ${n} suggestion${n > 1 ? "s" : ""} below.` : "Nothing needs your attention.");
  }
}

function renderRunner() {
  const d = store.detail("runner");
  if (!d) return;
  setText(sbRunner, `iris  ${d.cpu.toFixed(2)}% cpu  ${bytes(d.mem)}`);
  const c = d.plugins.filter((p) => p.kind === "collector").length;
  const a = d.plugins.length - c;
  const errs = d.plugins.reduce((s, p) => s + (p.errors ? 1 : 0), 0);
  setText(sbPlugins, `${c} collectors  ${a} analyzers${errs ? `  ${errs} with errors` : ""}`);
  setText(sbDb, `history ${bytes(d.db_bytes)}`);
  const m = d.llm;
  setText(sbModel, !m.enabled ? "model off" : !m.reachable ? `${m.model} offline` : m.busy ? `${m.model} writing` : `${m.model} ready`);
  if (store.started) setText(sbUp, `127.0.0.1  running ${dur(Date.now() / 1000 - store.started)}`);
  if (runnerBody) renderRunnerDrawer();
}

let runnerBody = null;
function renderRunnerDrawer() {
  const d = store.detail("runner");
  if (!d || !runnerBody) return;
  const rows = [...d.plugins].sort((a, b) => b.avg_ms / b.interval - a.avg_ms / a.interval);
  runnerBody.replaceChildren(
    h("dl", { class: "kv num" },
      h("dt", {}, "CPU (share of all cores)"), h("dd", {}, `${d.cpu.toFixed(2)}%`),
      h("dt", {}, "Memory"), h("dd", {}, bytes(d.mem)),
      h("dt", {}, "Threads"), h("dd", {}, String(d.threads)),
      h("dt", {}, "History on disk"), h("dd", {}, bytes(d.db_bytes))),
    h("div", { class: "subhead" }, "Plugins, by time spent per second"),
    h("table", { class: "plugins num" },
      h("thead", {}, h("tr", {}, h("th", {}, "Plugin"), h("th", {}, "Every"), h("th", {}, "Avg"), h("th", {}, "Errors"))),
      h("tbody", {}, rows.map((p) => h("tr", {},
        h("td", {}, h("b", {}, p.id), h("span", { style: { fontFamily: "var(--font-ui)" } }, p.description)),
        h("td", {}, p.interval >= 60 ? dur(p.interval) : `${p.interval}s`),
        h("td", {}, `${p.avg_ms.toFixed(1)} ms`),
        h("td", { style: p.errors ? { color: "var(--warn)" } : {}, title: p.last_error ?? "" }, String(p.errors)))))),
    h("p", { class: "muted", style: { fontSize: "var(--t-label)", lineHeight: 1.55, marginTop: "16px" } },
      "Add a collector by dropping a Python file into iris/collectors; it appears here on the next start."),
  );
}
sbRunner.addEventListener("click", () =>
  drawer.open({
    title: "Runner",
    meta: "Iris watching itself",
    render(body) {
      runnerBody = body;
      renderRunnerDrawer();
    },
    close() {
      runnerBody = null;
    },
  }));

setInterval(() => setText(clockEl, clock(Date.now() / 1000, true)), 1000);
setText(clockEl, clock(Date.now() / 1000, true));

store.on("hello", () => {
  renderHost();
  renderStatus();
  renderRunner();
});
store.on("connection", (up) => {
  setAttr(live, "data-state", up ? "on" : "off");
  renderStatus();
});
store.on("event", renderStatus);
store.on("suggestions", renderStatus);
store.on("sample:runner", renderRunner);
setInterval(renderStatus, 30000);

let rz = 0;
window.addEventListener("resize", () => {
  clearTimeout(rz);
  rz = setTimeout(() => store.emit("resize"), 80);
});

connect(store);
