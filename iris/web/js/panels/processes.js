// Applications: processes grouped by app, each with a word-sized CPU trend.
// Rows are keyed and updated in place, so sorting and live updates never flicker.

import { h, panel, setAttr, setText } from "../core/dom.js";
import { bytes, dur, pct, rate } from "../core/format.js";
import { sparkline, tok } from "../core/plot.js";
import { appIcon, openApp } from "../core/appview.js";

const COLS = [
  { key: "label", label: "Application", w: "auto" },
  { key: "cpu", label: "CPU", w: "128px" },
  { key: null, label: "Last 2 min", w: "96px" },
  { key: "mem", label: "Memory", w: "92px" },
  { key: "io", label: "Disk", w: "96px" },
  { key: "started", label: "Running", w: "80px" },
];

export default {
  id: "procs",
  area: "procs",
  mount({ store, frame, drawer }) {
    let sortKey = "cpu";
    let filter = "";
    let selected = null;
    const rowsByKey = new Map();
    let hovering = false;
    let order = [];

    const filterEl = h("input", { class: "field filter", type: "search", placeholder: "Filter apps", "aria-label": "Filter applications" });
    const p = panel({ id: "procs", title: "Applications", cls: "procs", bodyClass: "panel-b flush", tools: [filterEl, h("span", { class: "kbd" }, "/")] });

    const heads = COLS.map((c) =>
      h("th", c.key ? { "data-sort": c.key, scope: "col", onclick: () => sortBy(c.key) } : { scope: "col" }, c.label));
    const tbody = h("tbody");
    const table = h("table", { class: "tbl" },
      h("colgroup", {}, COLS.map((c) => h("col", { style: { width: c.w } }))),
      h("thead", {}, h("tr", {}, heads)),
      tbody);
    const foot = h("div", { class: "tbl-foot num" });
    p.body.append(h("div", { class: "tbl-scroll" }, table), foot);

    tbody.addEventListener("mouseenter", () => (hovering = true));
    tbody.addEventListener("mouseleave", () => {
      hovering = false;
      frame(draw);
    });

    function sortBy(k) {
      order = [];
      sortKey = k;
      draw();
    }

    function makeRow(key) {
      const name = h("span", { class: "nm" });
      const count = h("span", { class: "num ct" });
      const cpuVal = h("span", { class: "num" });
      const bar = h("b");
      const spark = h("canvas");
      const mem = h("td", { class: "num" });
      const io = h("td", { class: "num" });
      const up = h("td", { class: "num" });
      const tr = h("tr", { tabindex: "0", onclick: () => openDetail(key), onkeydown: (e) => e.key === "Enter" && openDetail(key) },
        h("td", {}, h("div", { class: "app" }, appIcon(key, key, 16), name, count)),
        h("td", {}, h("span", { class: "cell-bar", style: { "--series": tok("--c-cpu") } }, h("s", {}, bar), cpuVal)),
        h("td", {}, spark),
        mem, io, up);
      return { tr, name, count, cpuVal, bar, spark, mem, io, up };
    }

    function draw() {
      const d = store.detail("procs");
      if (!d) return;
      let rows = d.rows;
      if (filter) rows = rows.filter((r) => r.label.toLowerCase().includes(filter) || r.name.toLowerCase().includes(filter));
      const dir = sortKey === "label" ? 1 : -1;
      rows = [...rows].sort((a, b) => {
        if (sortKey === "label") return a.label.localeCompare(b.label);
        if (sortKey === "started") return (a.started ?? 0) - (b.started ?? 0);
        return dir * ((a[sortKey] ?? 0) - (b[sortKey] ?? 0)) || b.mem - a.mem;
      }).slice(0, 40);
      // Don't reshuffle rows under the pointer: hold the current order while hovering.
      if (hovering && order.length) {
        const byKey = new Map(rows.map((r) => [r.key, r]));
        const held = order.map((k) => byKey.get(k)).filter(Boolean);
        rows = held.concat(rows.filter((r) => !order.includes(r.key)));
      }
      order = rows.map((r) => r.key);
      heads.forEach((th) => setAttr(th, "aria-sort", th.dataset.sort === sortKey ? (sortKey === "label" || sortKey === "started" ? "ascending" : "descending") : null));

      const scale = Math.max(10, ...rows.map((r) => r.cpu));
      const now = Date.now() / 1000;
      const seen = new Set();
      rows.forEach((r, i) => {
        seen.add(r.key);
        let row = rowsByKey.get(r.key);
        if (!row) rowsByKey.set(r.key, (row = makeRow(r.key)));
        setText(row.name, r.label);
        setText(row.count, r.count > 1 ? `×${r.count}` : "");
        setText(row.cpuVal, pct(r.cpu));
        row.cpuVal.classList.toggle("dim", r.cpu < 0.05);
        row.bar.style.transform = `scaleX(${Math.min(1, r.cpu / scale)})`;
        row.bar.style.width = "100%";
        setText(row.mem, bytes(r.mem));
        setText(row.io, r.io > 0 ? rate(r.io) : "0");
        row.io.classList.toggle("dim", !(r.io > 0));
        setText(row.up, r.started ? dur(now - r.started) : "--");
        setAttr(row.tr, "aria-selected", r.key === selected ? "true" : null);
        if (tbody.children[i] !== row.tr) tbody.insertBefore(row.tr, tbody.children[i] ?? null);
        sparkline(row.spark, r.hist, { color: tok("--c-cpu"), min: 0, floor: 2, width: 1, fill: false, dot: false });
      });
      for (const [k, row] of rowsByKey) {
        if (!seen.has(k)) {
          row.tr.remove();
          if (!d.rows.some((r) => r.key === k)) rowsByKey.delete(k);
        }
      }
      setText(foot, `${d.apps} apps  ${d.count} processes${filter ? `  showing ${rows.length} matching "${filter}"` : ""}`);
    }

    // ---- app view: what this app is doing now, and what you did in it ----
    function openDetail(key) {
      const r = store.detail("procs")?.rows.find((x) => x.key === key);
      selected = key;
      draw();
      openApp({ label: r?.label ?? key, key, store });
      const off = store.on("sample:procs", () => {
        if (!drawer.isOpen) {
          selected = null;
          off();
        }
      });
    }

    filterEl.addEventListener("input", () => {
      filter = filterEl.value.trim().toLowerCase();
      draw();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "/" && !/input|textarea/i.test(document.activeElement?.tagName)) {
        e.preventDefault();
        filterEl.focus();
      }
    });

    store.on("sample:procs", () => frame(draw));
    store.on("resize", () => frame(draw));
    return p.root;
  },
};
