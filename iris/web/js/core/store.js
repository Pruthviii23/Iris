// Client state, fed by the socket. Panels read from here and subscribe to topics.
//
// Topics:
//   "hello"            first full snapshot after (re)connect
//   "sample:<id>"      a collector produced a sample (e.g. "sample:cpu")
//   "event"            a new signal
//   "insight"          a new brief from the model
//   "suggestions"      advisor list replaced
//   "brief_status"     model started/stopped writing
//   "connection"       socket up/down
//   "productivity"     today's productivity summary (every minute)

const WINDOW = 900; // seconds of live series kept client-side

class Series {
  constructor() {
    this.t = [];
    this.v = [];
  }
  push(t, v) {
    this.t.push(t);
    this.v.push(v);
    const cutoff = t - WINDOW;
    let i = 0;
    while (i < this.t.length && this.t[i] < cutoff) i++;
    if (i > 64) {
      this.t.splice(0, i);
      this.v.splice(0, i);
    }
  }
  last() {
    return this.v.length ? this.v[this.v.length - 1] : null;
  }
  /** last n values (padded at the front with nulls) */
  tail(n) {
    const out = this.v.slice(-n);
    while (out.length < n) out.unshift(null);
    return out;
  }
  /** values within the last `seconds` */
  since(seconds) {
    const t0 = (this.t.at(-1) ?? 0) - seconds;
    let i = this.t.length;
    while (i > 0 && this.t[i - 1] >= t0) i--;
    return { t: this.t.slice(i), v: this.v.slice(i) };
  }
}

export class Store {
  constructor() {
    this.info = {};
    this.series = new Map();
    this.latest = {};
    this.events = [];
    this.insights = [];
    this.suggestions = [];
    this.llm = { enabled: false };
    this.briefBusy = false;
    this.connected = false;
    this.started = null;
    this._subs = new Map();
  }

  on(topic, fn) {
    if (!this._subs.has(topic)) this._subs.set(topic, new Set());
    this._subs.get(topic).add(fn);
    return () => this._subs.get(topic).delete(fn);
  }

  emit(topic, payload) {
    for (const fn of this._subs.get(topic) || []) {
      try {
        fn(payload, this);
      } catch (e) {
        console.error(`[iris] subscriber for ${topic} failed`, e);
      }
    }
  }

  s(key) {
    let s = this.series.get(key);
    if (!s) this.series.set(key, (s = new Series()));
    return s;
  }

  value(key) {
    return this.series.get(key)?.last() ?? null;
  }

  detail(collector) {
    return this.latest[collector]?.d ?? null;
  }

  // ---- message intake -------------------------------------------------
  ingest(msg) {
    switch (msg.type) {
      case "hello": {
        this.info = msg.info;
        this.started = msg.started;
        this.series.clear();
        for (const [key, [ts, vs]] of Object.entries(msg.series)) {
          const s = this.s(key);
          ts.forEach((t, i) => s.push(t, vs[i]));
        }
        this.latest = {};
        for (const m of msg.latest) this.latest[m.c] = m;
        this.events = msg.events;
        this.insights = msg.insights;
        this.suggestions = msg.suggestions;
        this.llm = msg.llm;
        this.productivity = msg.productivity ?? this.productivity ?? null;
        this.emit("hello", msg);
        if (this.productivity) this.emit("productivity", this.productivity);
        for (const m of msg.latest) this.emit(`sample:${m.c}`, m);
        break;
      }
      case "sample": {
        for (const [k, v] of Object.entries(msg.m)) if (v != null) this.s(k).push(msg.t, v);
        this.latest[msg.c] = msg;
        if (msg.c === "runner" && msg.d?.llm) this.llm = msg.d.llm;
        this.emit(`sample:${msg.c}`, msg);
        break;
      }
      case "event":
        this.events.unshift(msg.event);
        this.events.length = Math.min(this.events.length, 200);
        this.emit("event", msg.event);
        break;
      case "insight":
        this.insights.unshift(msg.insight);
        this.emit("insight", msg.insight);
        break;
      case "suggestions":
        this.suggestions = msg.items;
        this.emit("suggestions", msg.items);
        break;
      case "productivity":
        this.productivity = msg.summary;
        this.emit("productivity", msg.summary);
        break;
      case "brief_status":
        this.briefBusy = msg.busy;
        this.emit("brief_status", msg.busy);
        break;
      default:
        this.emit(msg.type, msg);
    }
  }
}
