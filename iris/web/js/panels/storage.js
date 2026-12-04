// Storage: every volume's capacity, and what the PC is.

import { h, panel, setText } from "../core/dom.js";
import { bytes, dur } from "../core/format.js";

export default {
  id: "storage",
  area: "storage",
  mount({ store }) {
    const p = panel({ id: "storage", title: "Machine" });
    const vols = h("div");
    const kv = h("dl", { class: "kv" });
    p.body.append(vols, h("div", { class: "subhead" }, "System"), kv);

    function renderVols() {
      const list = store.detail("volumes") || [];
      vols.replaceChildren(...list.map((v) => {
        const lvl = v.pct >= 92 ? "crit" : v.pct >= 85 ? "warn" : null;
        return h("div", { class: "vol" },
          h("b", { class: "num" }, v.mount.replace(/\\$/, "")),
          h("div", { class: "bar", title: `${v.pct.toFixed(1)}% used` }, h("i", { style: { width: `${v.pct}%` }, "data-level": lvl })),
          h("span", { class: "num" }, `${bytes(v.free)} free of ${bytes(v.total)}`));
      }));
      setText(p.meta, list.length ? `${list.length} volumes` : "");
    }

    function renderInfo() {
      const i = store.info;
      const host = store.detail("host");
      const rows = [
        ["Name", i.host?.hostname],
        ["System", i.host ? `${i.host.os} (${i.host.build})` : null],
        ["Processor", i.cpu ? `${i.cpu.name}` : null],
        ["Cores", i.cpu ? `${i.cpu.cores} cores, ${i.cpu.threads} threads` : null],
        ["Memory", i.mem ? bytes(i.mem.total) : null],
        ["Graphics", i.gpu?.name ? `${i.gpu.name}, ${bytes(i.gpu.vram_total)}` : null],
        ["Up for", host ? dur(host.uptime) : null],
      ].filter(([, v]) => v);
      kv.replaceChildren(...rows.flatMap(([k, v]) => [h("dt", {}, k), h("dd", { title: v, class: k === "Up for" || k === "Memory" ? "num" : "" }, v)]));
    }

    store.on("hello", () => {
      renderVols();
      renderInfo();
    });
    store.on("sample:volumes", renderVols);
    store.on("sample:host", renderInfo);
    return p.root;
  },
};
