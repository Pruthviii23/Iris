// Brief: what the local model noticed, plus a grounded Ask box.

import { h, panel, setText } from "../core/dom.js";
import { ago, clock } from "../core/format.js";

function lines(text) {
  return text
    .split("\n")
    .map((l) => l.replace(/^\s*[-*•]\s*/, "").replace(/\*\*/g, "").trim())
    .filter(Boolean);
}

export default {
  id: "brief",
  area: "brief",
  mount({ store, api }) {
    const writeBtn = h("button", { class: "btn", type: "button" }, "Write now");
    const p = panel({ id: "brief", title: "Brief", cls: "brief", tools: [writeBtn] });

    const list = h("ul", { class: "brief-text" });
    const meta = h("div", { class: "brief-meta num" });
    const status = h("div");
    const earlier = h("details", { class: "earlier" }, h("summary", {}, "Earlier briefs"));
    const input = h("input", {
      class: "field", type: "text", placeholder: "Ask about this PC", "aria-label": "Ask Iris", autocomplete: "off",
    });
    const answer = h("div", { class: "answer", "aria-live": "polite" });
    const ask = h("form", { class: "ask" }, h("div", { class: "ask-row" }, input, h("span", { class: "kbd" }, "Ctrl K")), answer);
    p.body.append(status, list, meta, earlier, ask);

    const digestEl = h("div", { class: "digest num" });
    let digestAt = 0;
    async function refreshDigest() {
      if (Date.now() - digestAt < 30000) return;
      digestAt = Date.now();
      try {
        const r = await api.get("/api/digest");
        digestEl.textContent = r.text;
      } catch {}
    }

    function render() {
      const llm = store.llm;
      const [latest, ...older] = store.insights;
      status.replaceChildren();
      list.replaceChildren();
      setText(meta, "");
      if (store.briefBusy) status.append(h("div", { class: "writing" }, h("i"), `${llm.model ?? "Model"} is reading the last hour`));
      if (!llm.enabled) {
        status.append(h("div", { class: "brief-empty" }, "The local model is turned off in config.toml ([llm] enabled = false)."));
      } else if (!llm.reachable) {
        status.append(h("div", { class: "brief-empty" }, h("b", {}, "Ollama isn't answering. "), "Start it (ollama serve) and Iris will pick it up; everything else keeps working without it."));
      }
      if (latest) {
        list.append(...lines(latest.text).map((l) => h("li", {}, l)));
        setText(meta, `${latest.model}  ${clock(latest.ts)}  ${latest.kind === "hourly" ? "hourly" : "on request"}  ${ago(latest.ts)}`);
      } else if (llm.enabled && llm.reachable && !store.briefBusy) {
        status.append(
          h("div", { class: "brief-empty" }, "The first brief is written a few minutes after start, then hourly. This is everything the model gets to read:"),
          digestEl,
        );
        refreshDigest();
      }
      earlier.hidden = older.length === 0;
      earlier.querySelectorAll(".old").forEach((n) => n.remove());
      for (const o of older.slice(0, 4)) {
        earlier.append(h("div", { class: "old" }, h("div", { class: "brief-meta num" }, `${clock(o.ts)}  ${ago(o.ts)}`), o.text));
      }
      writeBtn.disabled = store.briefBusy || !llm.enabled;
      input.disabled = !llm.enabled;
    }

    writeBtn.addEventListener("click", async () => {
      writeBtn.disabled = true;
      store.briefBusy = true;
      render();
      try {
        await api.post("/api/brief");
      } catch (e) {
        status.replaceChildren(h("div", { class: "brief-empty" }, `Couldn't write a brief: ${e.message}`));
      } finally {
        store.briefBusy = false;
        render();
      }
    });

    let controller = null;
    ask.addEventListener("submit", async (e) => {
      e.preventDefault();
      const q = input.value.trim();
      if (!q) return;
      controller?.abort();
      controller = new AbortController();
      input.value = "";
      const out = h("span");
      answer.replaceChildren(h("span", { class: "q" }, q), out);
      out.textContent = "...";
      try {
        const r = await fetch("/api/ask", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ q }),
          signal: controller.signal,
        });
        if (!r.ok) throw new Error((await r.json()).detail ?? r.statusText);
        const reader = r.body.getReader();
        const dec = new TextDecoder();
        let text = "";
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          text += dec.decode(value, { stream: true });
          out.textContent = text;
          answer.scrollTop = answer.scrollHeight;
        }
      } catch (err) {
        if (err.name !== "AbortError") out.textContent = `Couldn't answer: ${err.message}`;
      }
    });

    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        input.focus();
      }
    });

    store.on("hello", render);
    store.on("insight", render);
    store.on("brief_status", render);
    let lastReach = null;
    store.on("sample:runner", () => {
      const r = `${store.llm.reachable}${store.llm.busy}`;
      if (r !== lastReach) {
        lastReach = r;
        render();
      }
    });
    return p.root;
  },
};
