// Activity: the day as one band (what had your focus, when), plus where the time went.

import { h, panel, setText } from "../core/dom.js";
import { clock, dur } from "../core/format.js";
import { dayband, tok } from "../core/plot.js";
import { openApp } from "../core/appview.js";

const HUES = [232, 152, 88, 32, 300, 190, 120, 350];
const appColor = (i) => (i < HUES.length ? `oklch(0.74 0.10 ${HUES[i]})` : tok("--fg-4"));

function isoDay(d) {
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export default {
  id: "activity",
  area: "activity",
  mount({ store, api, frame, tip }) {
    let day = new Date();
    let data = null;
    let colors = new Map();
    let merged = [];

    const label = h("span", { class: "num" });
    const prev = h("button", { class: "btn ghost", type: "button", "aria-label": "Previous day" }, "‹");
    const next = h("button", { class: "btn ghost", type: "button", "aria-label": "Next day" }, "›");
    const p = panel({ id: "activity", title: "Activity", cls: "activity", bodyClass: "panel-b flush", tools: [prev, label, next] });

    const canvas = h("canvas");
    const ticks = h("div", { class: "day-ticks" }, ...["00", "03", "06", "09", "12", "15", "18", "21", "24"].map((t) => h("span", {}, t)));
    const stats = h("div", { class: "stats" });
    const apps = h("div", { class: "apps" });
    p.body.append(h("div", { class: "daybar" }, canvas, ticks), h("div", { class: "act-grid" }, stats, apps));

    const isToday = () => isoDay(day) === isoDay(new Date());

    async function load() {
      try {
        data = await api.get(`/api/activity?date=${isoDay(day)}`);
      } catch (e) {
        console.warn("[iris] activity fetch failed", e);
        return;
      }
      colors = new Map(data.summary.apps.map(([name], i) => [name, appColor(i)]));
      // merge adjacent sessions of the same app (title changes inside one app)
      merged = [];
      for (const s of data.sessions) {
        const last = merged.at(-1);
        if (last && !s.afk && !last.afk && last.app === s.app && s.start - last.end < 5) {
          last.end = s.end;
          last.titles.add(s.title);
        } else merged.push({ ...s, titles: new Set([s.title]) });
      }
      render();
    }

    function render() {
      setText(label, isToday() ? "Today" : day.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" }));
      next.disabled = isToday();
      if (!data) return;
      const s = data.summary;
      const focus = merged.filter((m) => !m.afk);
      const longest = focus.reduce((m, x) => (x.end - x.start > (m ? m.end - m.start : 0) ? x : m), null);
      const first = focus[0];
      const pairs = [
        ["Active", dur(s.active)],
        ["Away", dur(s.away)],
        ["Longest stretch", longest ? dur(longest.end - longest.start) : "--"],
        ["In", longest ? longest.app : "--"],
        ["First input", first ? clock(first.start) : "--"],
        ["App switches", String(s.switches)],
      ];
      stats.replaceChildren(...pairs.map(([k, v]) => h("div", { class: "stat" }, h("span", {}, k), h("b", { class: k === "In" ? "" : "num", style: k === "In" ? { fontSize: "var(--t-lead)", fontFamily: "var(--font-ui)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" } : {} }, v))));

      const top = s.apps.slice(0, 12);
      const max = top[0]?.[1] ?? 1;
      const range = isToday() ? "today" : `day:${isoDay(day)}`;
      apps.replaceChildren(...(top.length
        ? top.map(([name, sec]) => h("button", {
            class: "row", type: "button", style: { "--c": colors.get(name) }, title: `What you did in ${name}`,
            onclick: () => openApp({ label: name, key: data.keys?.[name] ?? null, range, store,
              rangeLabel: isToday() ? null : day.toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" }) }),
          },
            h("i"), h("span", {}, name),
            h("s", {}, h("b", { style: { width: `${(sec / max) * 100}%` } })),
            h("em", { class: "num" }, dur(sec))))
        : [h("div", { class: "empty" }, h("b", {}, "No focus time recorded for this day."), "Iris notes which app has focus and for how long. No screenshots, no keystrokes.")]));
      frame(drawBand);
    }

    function drawBand() {
      if (!data) return;
      const sessions = merged.filter((m) => !m.afk).map((m) => ({ ...m, color: colors.get(m.app) ?? tok("--fg-4") }));
      dayband(canvas, sessions, data.start, Date.now() / 1000);
    }

    canvas.addEventListener("mousemove", (e) => {
      if (!data) return;
      const r = canvas.getBoundingClientRect();
      const t = data.start + ((e.clientX - r.left) / r.width) * 86400;
      const s = merged.find((m) => m.start <= t && m.end >= t);
      if (!s) {
        tip.show([h("span", { class: "num" }, clock(t)), h("span", { class: "muted" }, "No activity")], e.clientX, e.clientY);
        return;
      }
      const titles = [...s.titles].filter(Boolean);
      tip.show([
        h("b", {}, s.afk ? "Away" : s.app),
        titles.length ? h("span", { class: "muted" }, titles.slice(0, 3).join("\n").slice(0, 200)) : null,
        h("span", { class: "muted num" }, `${clock(s.start)} to ${clock(s.end)}, ${dur(s.end - s.start)}`),
      ].filter(Boolean), e.clientX, e.clientY);
    });
    canvas.addEventListener("mouseleave", () => tip.hide());

    prev.addEventListener("click", () => {
      day = new Date(day.getFullYear(), day.getMonth(), day.getDate() - 1);
      load();
    });
    next.addEventListener("click", () => {
      if (isToday()) return;
      day = new Date(day.getFullYear(), day.getMonth(), day.getDate() + 1);
      load();
    });

    // Refresh today's band: every minute, and when focus moves to another app.
    let lastApp = null;
    store.on("sample:activity", (m) => {
      if (isToday() && m.d && m.d.app !== lastApp) {
        lastApp = m.d.app;
        load();
      }
    });
    setInterval(() => isToday() && load(), 60000);
    store.on("hello", load);
    store.on("resize", () => frame(drawBand));
    render();
    return p.root;
  },
};
