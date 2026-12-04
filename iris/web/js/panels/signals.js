// Signals: things that crossed a limit or left this machine's normal.

import { h, panel, setText } from "../core/dom.js";
import { clock } from "../core/format.js";

const SEV = { crit: "var(--crit)", warn: "var(--warn)", info: "var(--info)" };

export default {
  id: "signals",
  area: "side",
  order: 2,
  mount({ store }) {
    const p = panel({ id: "signals", title: "Signals", bodyClass: "panel-b flush" });
    const list = h("ul", { class: "feed" });
    p.body.append(list);

    function render() {
      const day = Date.now() / 1000 - 86400;
      const evs = store.events.filter((e) => e.ts >= day);
      setText(p.meta, evs.length ? `${evs.length} in 24 h` : "24 h");
      if (!evs.length) {
        list.replaceChildren(h("li", { class: "empty", style: { display: "block" } },
          h("b", {}, "Nothing unusual in the last 24 hours."),
          "Iris raises a signal when a limit holds (memory over 90%, a hot GPU, a nearly full drive) or when load climbs far above this PC's own normal."));
        return;
      }
      list.replaceChildren(...evs.slice(0, 40).map((e) =>
        h("li", {},
          h("time", { datetime: new Date(e.ts * 1000).toISOString() }, clock(e.ts)),
          h("div", {},
            h("div", { class: "t", style: { "--sev": SEV[e.severity] ?? SEV.info } }, e.title),
            e.body ? h("div", { class: "b" }, e.body) : null))));
    }

    store.on("hello", render);
    store.on("event", render);
    setInterval(render, 60000);
    return p.root;
  },
};
