// Threads: small multiples as a heat strip. Each row is one logical CPU,
// each column one second. Uneven scheduling and single-thread bottlenecks
// show up as bright horizontal streaks that a single CPU % hides.

import { h, panel, setText } from "../core/dom.js";
import { heatColor, heatstrip } from "../core/plot.js";

const COLS = 60;

export default {
  id: "cores",
  area: "side",
  order: 1,
  mount({ store, frame, tip }) {
    const p = panel({ id: "cores", title: "Threads", meta: "last 60 s" });
    const canvas = h("canvas");
    const axis = h("div", { class: "cores-axis" });
    const busiest = h("span", { class: "num" });
    const rampEl = h("span", { style: { display: "inline-flex", gap: "1px", alignItems: "center" } },
      ...[0, 25, 50, 75, 100].map((v) => h("i", { style: { width: "14px", height: "6px", background: heatColor(v), borderRadius: "1px" } })));
    p.body.append(
      h("div", { class: "cores-wrap", style: { gridTemplateColumns: "auto 1fr" } }, axis, canvas),
      h("div", { class: "cores-key" }, h("span", {}, "60s ago"), h("span", { style: { display: "inline-flex", gap: "6px", alignItems: "center" } }, "0%", rampEl, "100%"), h("span", {}, "now")),
      h("div", { class: "cores-key", style: { marginTop: "10px" } }, busiest),
    );

    let hist = [];
    const rowH = 7;
    const gap = 1;

    function layout(n) {
      canvas.style.height = `${n * rowH + (n - 1) * gap}px`;
      axis.style.gridTemplateRows = `repeat(${n}, ${rowH + gap}px)`;
      axis.replaceChildren(...Array.from({ length: n }, (_, i) => h("span", { style: { fontSize: "9px", lineHeight: `${rowH}px` } }, i % 4 === 0 ? String(i) : "")));
    }

    function ingest(per) {
      if (hist.length !== per.length) {
        hist = per.map(() => []);
        layout(per.length);
      }
      per.forEach((v, i) => {
        hist[i].push(v);
        if (hist[i].length > COLS) hist[i].shift();
      });
    }

    function draw() {
      heatstrip(canvas, hist, COLS);
      if (!hist.length) return;
      let best = -1;
      let bi = 0;
      hist.forEach((r, i) => {
        const a = r.reduce((s, v) => s + v, 0) / (r.length || 1);
        if (a > best) {
          best = a;
          bi = i;
        }
      });
      setText(busiest, `busiest thread ${bi}, avg ${best.toFixed(0)}% over 60 s`);
    }

    canvas.addEventListener("mousemove", (e) => {
      if (!hist.length) return;
      const r = canvas.getBoundingClientRect();
      const row = Math.min(hist.length - 1, Math.floor(((e.clientY - r.top) / r.height) * hist.length));
      const col = Math.floor(((e.clientX - r.left) / r.width) * COLS);
      const vals = hist[row];
      const off = COLS - vals.length;
      const v = vals[col - off];
      const avg = vals.reduce((s, x) => s + x, 0) / (vals.length || 1);
      tip.show([h("b", {}, `Thread ${row}`), h("span", { class: "muted num" }, `${v ?? "--"}% at ${COLS - col}s ago, avg ${avg.toFixed(0)}%`)], e.clientX, e.clientY);
    });
    canvas.addEventListener("mouseleave", () => tip.hide());

    store.on("hello", () => {
      hist = [];
      const s = store.detail("cpu");
      if (s) ingest(s.per);
      frame(draw);
    });
    store.on("sample:cpu", (m) => {
      if (m.d?.per) ingest(m.d.per);
      frame(draw);
    });
    store.on("resize", () => frame(draw));
    return p.root;
  },
};
