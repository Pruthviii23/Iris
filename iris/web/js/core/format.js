// Number and time formatting. One place, so every panel speaks the same way.
// Rules: binary units, 3 significant digits, tabular figures, no fake precision.

const UNITS = ["B", "KB", "MB", "GB", "TB"];
export const NONE = "--";

export function bytesParts(b) {
  if (b == null || !isFinite(b)) return [NONE, ""];
  if (b < 1) return ["0", "B"];
  const i = Math.min(UNITS.length - 1, Math.floor(Math.log(b) / Math.log(1024)));
  const v = b / 1024 ** i;
  const d = i === 0 ? 0 : v >= 100 ? 0 : v >= 10 ? 1 : 2;
  return [v.toFixed(d), UNITS[i]];
}

export function bytes(b) {
  const [v, u] = bytesParts(b);
  return u ? `${v} ${u}` : v;
}

export function rate(b) {
  const [v, u] = bytesParts(b);
  return u ? `${v} ${u}/s` : v;
}

export function pct(v, d = 1) {
  return v == null || !isFinite(v) ? NONE : v.toFixed(d);
}

export function dur(s) {
  if (s == null || !isFinite(s)) return NONE;
  s = Math.max(0, Math.round(s));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  if (h < 48) return `${h}h ${String(m % 60).padStart(2, "0")}m`;
  return `${Math.floor(h / 24)}d ${h % 24}h`;
}

export function clock(ts, seconds = false) {
  const d = new Date(ts * 1000);
  const p = (n) => String(n).padStart(2, "0");
  return seconds ? `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}` : `${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function ago(ts) {
  const s = Date.now() / 1000 - ts;
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return new Date(ts * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function mhz(v) {
  return v == null ? NONE : v >= 1000 ? `${(v / 1000).toFixed(2)} GHz` : `${Math.round(v)} MHz`;
}
