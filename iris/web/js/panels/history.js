// History: load (percent) over throughput (bytes/s), one shared crosshair.
// Live range streams from memory; longer ranges read stored 15s buckets and
// draw the peak envelope behind the average, so spikes are never averaged away.

import { h, panel, segmented, setText } from "../core/dom.js";
import { bytesParts, clock, pct, rate } from "../core/format.js";
import { TimeChart, tok } from "../core/plot.js";

const LOAD = [
  { key: "cpu.total", label: "CPU", color: tok("--c-cpu"), fmt: (v) => `${pct(v)}%` },
  { key: "mem.used_pct", label: "Memory", color: tok("--c-mem"), fmt: (v) => `${pct(v)}%` },
  { key: "gpu.util", label: "GPU", color: tok("--c-gpu"), fmt: (v) => `${pct(v, 0)}%` },
  { key: "gpu.vram_pct", label: "VRAM", color: tok("--c-gpu"), fmt: (v) => `${pct(v, 0)}%`, dim: true, width: 1 },
];
const IO = [
  { key: "disk.read", label: "Disk read", color: tok("--c-disk"), fmt: rate },
  { key: "disk.write", label: "Disk write", color: tok("--c-disk-2"), fmt: rate, width: 1.1 },
  { key: "net.recv", label: "Download", color: tok("--c-net"), fmt: rate },
  { key: "net.sent", label: "Upload", color: tok("--c-net-2"), fmt: rate, width: 1.1 },
];
const RANGES = [
  [900, "15m"],
  [3600, "1h"],
  [86400, "24h"],
  [604800, "7d"],
];

/** Align a series with its own timestamps onto a base time axis (step-hold). */
function align(baseT, s) {
  const out = new Array(baseT.length).fill(null);
  let j = 0;
  for (let i = 0; i < baseT.length; i++) {
    while (j + 1 < s.t.length && s.t[j + 1] <= baseT[i] + 0.25) j++;
    if (s.t.length && s.t[j] <= baseT[i] + 0.25 && baseT[i] - s.t[j] < 5) out[i] = s.v[j];
  }
  return out;
}

export default {
  id: "history",
  area: "history",
  mount({ store, api, frame }) {
    let range = 900;
    let stored = null;
    let hoverT = null;
    let timer = 0;

    const p = panel({
      id: "history", title: "History", cls: "history", bodyClass: "panel-b flush",
      tools: [segmented(RANGES, range, (v) => setRange(v))],
    });

    const legendBtn = (s, chart) => {
      const val = h("b", { class: "num" }, "--");
      const btn = h("button", {
        type: "button", "aria-pressed": "true", style: { "--series": s.color },
        title: `Show or hide ${s.label}`,
        onclick: () => {
          const on = btn.getAttribute("aria-pressed") !== "true";
          btn.setAttribute("aria-pressed", String(on));
          chart().toggle(s.key, on);
          draw();
        },
      }, h("i"), s.label, val);
      s.el = val;
      return btn;
    };

    const when = h("span", { class: "when num" }, "now");
    const loadCanvas = h("canvas", { class: "chart chart-load" });
    const ioCanvas = h("canvas", { class: "chart chart-io" });
    const load = new TimeChart(loadCanvas, LOAD, { yMax: 100, yFormat: (v) => `${v}%` });
    const io = new TimeChart(ioCanvas, IO, { axis: true, yFloor: 1024 * 1024, yFormat: (v) => bytesParts(v).join(" ") });

    p.body.append(
      h("div", { class: "legend" }, LOAD.map((s) => legendBtn(s, () => load)), when),
      loadCanvas,
      h("div", { class: "legend" }, IO.map((s) => legendBtn(s, () => io))),
      ioCanvas,
    );

    const onHover = (t) => {
      hoverT = t;
      draw();
    };
    load.onHover = onHover;
    io.onHover = onHover;

    function liveData(keys, baseKey) {
      const base = store.s(baseKey).since(range);
      const now = base.t.at(-1) ?? Date.now() / 1000;
      const values = {};
      for (const k of keys) values[k] = k === baseKey ? base.v : align(base.t, store.s(k).since(range + 5));
      return { t: base.t, values, t0: now - range, t1: now, gap: 6 };
    }

    function storedData(keys) {
      if (!stored) return null;
      const values = {};
      const peaks = {};
      for (const k of keys) {
        values[k] = stored.series[k]?.avg ?? [];
        peaks[k] = stored.series[k]?.max ?? [];
      }
      const now = Date.now() / 1000;
      return { t: stored.t, values, peaks, t0: now - range, t1: now, gap: stored.step * 2.5 };
    }

    function legend(chart, series) {
      const d = chart.data;
      const i = hoverT != null ? chart.indexAt(hoverT) : (d?.t.length ?? 0) - 1;
      for (const s of series) {
        const v = i >= 0 ? d?.values[s.key]?.[i] : null;
        setText(s.el, v == null ? "--" : s.fmt(v));
      }
    }

    function draw() {
      frame(() => {
        if (range === 900) {
          load.setData(liveData(LOAD.map((s) => s.key), "cpu.total"));
          io.setData(liveData(IO.map((s) => s.key), "disk.read"));
        } else {
          load.setData(storedData(LOAD.map((s) => s.key)));
          io.setData(storedData(IO.map((s) => s.key)));
        }
        load.hoverT = io.hoverT = hoverT;
        load.draw();
        io.draw();
        legend(load, LOAD);
        legend(io, IO);
        const i = hoverT != null ? load.indexAt(hoverT) : -1;
        setText(when, i >= 0 ? clock(load.data.t[i], range <= 3600) : range === 900 ? "now, 1s" : `now, ${stored ? stored.step : 15}s buckets`);
      });
    }

    async function fetchStored() {
      const keys = [...LOAD, ...IO].map((s) => s.key).join(",");
      const points = Math.min(900, Math.max(200, Math.round(loadCanvas.clientWidth)));
      try {
        const r = await api.get(`/api/history?keys=${keys}&range=${range}&points=${points}`);
        if (r.mode === "stored") stored = r;
      } catch (e) {
        console.warn("[iris] history fetch failed", e);
      }
      draw();
    }

    function setRange(v) {
      range = v;
      stored = null;
      hoverT = null;
      clearInterval(timer);
      if (range > 900) {
        fetchStored();
        timer = setInterval(fetchStored, range <= 3600 ? 30000 : 300000);
      }
      draw();
    }

    store.on("sample:cpu", () => range === 900 && draw());
    store.on("hello", draw);
    store.on("resize", draw);
    return p.root;
  },
};
