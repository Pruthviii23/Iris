// The vitals strip: one continuous instrument, six readings, read left to right.
// Numbers stay neutral; they take a status colour only when they cross a limit.

import { h, setAttr, setText } from "../core/dom.js";
import { bytes, dur, pct, rate } from "../core/format.js";
import { sparkline, tok } from "../core/plot.js";

const level = (v, warn, crit) => (v == null ? null : v >= crit ? "crit" : v >= warn ? "warn" : null);
const shortCpu = (n = "") => n.replace(/\(R\)|\(TM\)|CPU|Processor|\d+(st|nd|rd|th) Gen|Intel|AMD|Core|@.*$/gi, "").replace(/\s+/g, " ").trim();
const shortGpu = (n = "") => n.replace(/NVIDIA|GeForce|AMD|Radeon|\(R\)|Graphics/gi, "").replace(/\s+/g, " ").trim();
const avgPeak = (vals) => {
  const f = vals.filter((v) => v != null);
  return f.length ? [f.reduce((a, b) => a + b, 0) / f.length, Math.max(...f)] : [null, null];
};

function cell(name, colorVar) {
  const meta = h("span", { class: "meta num" });
  const root = h("div", { class: "vital", style: { "--series": `var(${colorVar})` } },
    h("div", { class: "vital-h" }, h("span", { class: "name" }, h("i"), name), meta));
  return { root, meta };
}

function single(name, colorVar, unit) {
  const c = cell(name, colorVar);
  c.value = h("span", {}, "--");
  c.readout = h("div", { class: "readout" }, c.value, h("small", {}, unit));
  c.canvas = h("canvas");
  c.left = h("span", { class: "num" });
  c.right = h("span", { class: "num" });
  c.root.append(c.readout, c.canvas, h("div", { class: "vital-f" }, c.left, c.right));
  return c;
}

function pair(name, colorVar, [la, lb]) {
  const c = cell(name, colorVar);
  c.a = h("b", { class: "num" }, "--");
  c.b = h("b", { class: "num" }, "--");
  c.readout = h("div", { class: "readout pair" },
    h("span", {}, h("em", {}, la), c.a), h("span", {}, h("em", {}, lb), c.b));
  c.canvas = h("canvas");
  c.left = h("span", { class: "num" });
  c.right = h("span", { class: "num" });
  c.root.append(c.readout, c.canvas, h("div", { class: "vital-f" }, c.left, c.right));
  return c;
}

export default {
  id: "vitals",
  area: "vitals",
  mount({ store, frame }) {
    const cpu = single("CPU", "--c-cpu", "%");
    const mem = single("Memory", "--c-mem", "%");
    const gpu = single("GPU", "--c-gpu", "%");
    const disk = pair("Disk", "--c-disk", ["R", "W"]);
    const net = pair("Network", "--c-net", ["↓", "↑"]);

    const focus = cell("Focus", "--fg-3");
    focus.root.classList.add("focus-cell");
    const app = h("div", { class: "app" }, "--");
    const title = h("div", { class: "title" });
    const onFor = h("b", { class: "num" }, "--");
    const idle = h("b", { class: "num" }, "--");
    const switches = h("b", { class: "num" }, "--");
    focus.root.append(app, title, h("div", { class: "since" },
      h("div", {}, onFor, "on this"),
      h("div", {}, switches, "app switches"),
      h("div", {}, idle, "since input")));

    const root = h("section", { class: "panel vitals", "aria-label": "Vitals" },
      cpu.root, mem.root, gpu.root, disk.root, net.root, focus.root);

    const drawCpu = () => {
      const s = store.s("cpu.total");
      const v = s.last();
      setText(cpu.value, pct(v));
      setAttr(cpu.readout, "data-level", level(v, 85, 95));
      const win = s.tail(60);
      const [a, p] = avgPeak(win);
      setText(cpu.left, `avg ${pct(a)}%`);
      setText(cpu.right, `peak ${pct(p, 0)}%`);
      sparkline(cpu.canvas, win, { color: tok("--c-cpu"), min: 0, max: 100, slots: 60 });
    };
    const drawMem = () => {
      const s = store.s("mem.used_pct");
      const v = s.last();
      const d = store.detail("mem");
      setText(mem.value, pct(v));
      setAttr(mem.readout, "data-level", level(v, 88, 95));
      if (d) {
        setText(mem.meta, `${bytes(d.total - d.available)} / ${bytes(d.total)}`);
        setText(mem.left, `free ${bytes(d.available)}`);
        setText(mem.right, `page file ${pct(store.value("mem.swap_pct"), 0)}%`);
      }
      sparkline(mem.canvas, s.tail(30), { color: tok("--c-mem"), min: 0, max: 100, slots: 30 });
    };
    const drawGpu = () => {
      const s = store.s("gpu.util");
      const v = s.last();
      const d = store.detail("gpu");
      const temp = store.value("gpu.temp");
      setText(gpu.value, pct(v, 0));
      setAttr(gpu.readout, "data-level", level(temp, 83, 90));
      setText(gpu.left, temp == null ? "--" : `${temp.toFixed(0)}°C  ${store.value("gpu.power")?.toFixed(0) ?? "--"} W`);
      if (d) setText(gpu.right, `VRAM ${bytes(d.vram_used)} / ${bytes(d.vram_total)}`);
      sparkline(gpu.canvas, s.tail(30), { color: tok("--c-gpu"), min: 0, max: 100, slots: 30 });
    };
    const drawIo = (c, kA, kB, colorA, colorB, busiest) => {
      const a = store.s(kA);
      const b = store.s(kB);
      setText(c.a, rate(a.last()));
      setText(c.b, rate(b.last()));
      const wa = a.tail(60);
      const wb = b.tail(60);
      const pa = avgPeak(wa)[1];
      const pb = avgPeak(wb)[1];
      setText(c.left, `peak ${rate(Math.max(pa ?? 0, pb ?? 0))}`);
      setText(c.right, busiest ?? "");
      sparkline(c.canvas, wa, { color: colorA, min: 0, slots: 60, floor: 512 * 1024, second: { values: wb, color: colorB } });
    };
    const busiestIo = () => {
      const rows = store.detail("procs")?.rows;
      if (!rows?.length) return "";
      const top = rows.reduce((m, r) => (r.io > (m?.io ?? 0) ? r : m), null);
      return top && top.io > 64 * 1024 ? top.label.slice(0, 18) : "";
    };
    const drawFocus = () => {
      const d = store.detail("activity");
      if (!d) {
        setText(app, "Activity tracking off");
        return;
      }
      setText(app, d.afk ? "Away" : d.label);
      setText(title, d.afk ? "No input" : d.title || "");
      setText(onFor, dur(Date.now() / 1000 - d.since));
      setText(idle, dur(d.idle));
      setText(switches, String(d.switches));
      setText(focus.meta, d.afk ? "away" : "active");
    };

    const info = () => {
      const i = store.info;
      if (i.cpu) setText(cpu.meta, `${shortCpu(i.cpu.name)}  ${i.cpu.threads}T`);
      if (i.gpu) setText(gpu.meta, shortGpu(i.gpu.name));
      else setText(gpu.meta, "not detected");
      setText(disk.meta, "all drives");
      setText(net.meta, i.net?.adapters?.length ? `${i.net.adapters.length} adapters up` : "");
    };

    store.on("hello", () => {
      info();
      frame(drawCpu);
      frame(drawMem);
      frame(drawGpu);
      frame(drawFocus);
    });
    store.on("sample:cpu", () => frame(drawCpu));
    store.on("sample:mem", () => frame(drawMem));
    store.on("sample:gpu", () => frame(drawGpu));
    store.on("sample:disk", () => frame(() => drawIo(disk, "disk.read", "disk.write", tok("--c-disk"), tok("--c-disk-2"), busiestIo())));
    store.on("sample:net", () => frame(() => drawIo(net, "net.recv", "net.sent", tok("--c-net"), tok("--c-net-2"))));
    store.on("sample:activity", () => frame(drawFocus));
    store.on("resize", () => {
      frame(drawCpu);
      frame(drawMem);
      frame(drawGpu);
    });
    return root;
  },
};
