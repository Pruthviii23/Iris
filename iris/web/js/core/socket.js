// Live connection with quiet reconnects (1s, 2s, 4s ... capped at 10s).

export function connect(store) {
  let delay = 1000;
  let ws;

  const open = () => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws`);
    ws.onopen = () => {
      delay = 1000;
      store.connected = true;
      store.emit("connection", true);
    };
    ws.onmessage = (e) => {
      try {
        store.ingest(JSON.parse(e.data));
      } catch (err) {
        console.error("[iris] bad message", err);
      }
    };
    ws.onclose = () => {
      if (store.connected) {
        store.connected = false;
        store.emit("connection", false);
      }
      setTimeout(open, delay);
      delay = Math.min(delay * 2, 10000);
    };
  };
  open();
}

export const api = {
  async get(path) {
    const r = await fetch(path);
    if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
    return r.json();
  },
  async post(path, body) {
    const r = await fetch(path, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body ?? {}),
    });
    if (!r.ok) {
      let detail = r.statusText;
      try {
        detail = (await r.json()).detail ?? detail;
      } catch {}
      throw new Error(detail);
    }
    return r;
  },
};
