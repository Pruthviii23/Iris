// Canvas plotting: sparklines, time charts, heat strips, day bands.
// Hand-rolled on purpose: crisp at any DPR, no dependency, and every pixel
// follows the tokens (hairline grids, labels in faint mono, colour = meaning).

const css = getComputedStyle(document.documentElement);
export const tok = (name) => css.getPropertyValue(name).trim();

/** "oklch(L C H)" + alpha -> "oklch(L C H / a)" */
export function alpha(color, a) {
  return color.replace(/\)\s*$/, ` / ${a})`);
}

export function fit(canvas) {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  const W = Math.max(1, Math.round(w * dpr));
  const H = Math.max(1, Math.round(h * dpr));
  if (canvas.width !== W || canvas.height !== H) {
    canvas.width = W;
    canvas.height = H;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

const FONT = () => `10px ${tok("--font-num")}`;

// ---------------------------------------------------------------- sparkline

/**
 * Word-sized line (Tufte). `values` fills a fixed number of slots so the
 * line slides in from the right instead of stretching.
 * opts: color, min, max, slots, fill, width, second: {values, color}
 */
export function sparkline(canvas, values, opts = {}) {
  const { ctx, w, h } = fit(canvas);
  const slots = opts.slots ?? values.length;
  const all = opts.second ? values.concat(opts.second.values) : values;
  const finite = all.filter((v) => v != null && isFinite(v));
  const min = opts.min ?? 0;
  let max = opts.max ?? Math.max(...finite, 0);
  if (opts.floor != null) max = Math.max(max, opts.floor);
  if (max <= min) max = min + 1;
  const pad = 1.5;
  const x = (i) => (slots <= 1 ? w : (i + (slots - values.length)) * (w / (slots - 1)));
  const y = (v) => h - pad - ((v - min) / (max - min)) * (h - pad * 2);

  // baseline hairline
  ctx.fillStyle = tok("--line");
  ctx.fillRect(0, h - 1, w, 1);

  const draw = (vals, color, fill) => {
    let started = false;
    ctx.beginPath();
    let first = 0;
    vals.forEach((v, i) => {
      if (v == null) return;
      if (!started) {
        ctx.moveTo(x(i), y(v));
        first = i;
        started = true;
      } else ctx.lineTo(x(i), y(v));
    });
    if (!started) return;
    if (fill) {
      ctx.save();
      const last = vals.length - 1;
      ctx.lineTo(x(last), h);
      ctx.lineTo(x(first), h);
      ctx.closePath();
      ctx.fillStyle = alpha(color, 0.1);
      ctx.fill();
      ctx.restore();
      ctx.beginPath();
      vals.forEach((v, i) => {
        if (v == null) return;
        i === first ? ctx.moveTo(x(i), y(v)) : ctx.lineTo(x(i), y(v));
      });
    }
    ctx.lineJoin = "round";
    ctx.lineWidth = opts.width ?? 1.25;
    ctx.strokeStyle = color;
    ctx.stroke();
    // live end point
    const lv = vals.at(-1);
    if (lv != null && opts.dot !== false) {
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(x(vals.length - 1) - 1, y(lv), 1.75, 0, Math.PI * 2);
      ctx.fill();
    }
  };
  if (opts.second) draw(opts.second.values, opts.second.color, false);
  draw(values, opts.color, opts.fill !== false);
}

// ---------------------------------------------------------------- ticks

function niceStep(range, count) {
  const raw = range / Math.max(count, 1);
  const mag = 10 ** Math.floor(Math.log10(raw));
  const n = raw / mag;
  return (n >= 5 ? 10 : n >= 2 ? 5 : n >= 1 ? 2 : 1) * mag;
}

function bytesTicks(max) {
  // ticks on powers of 1024 boundaries: 1, 2, 5 x unit
  const units = [1, 1024, 1024 ** 2, 1024 ** 3];
  let u = units[0];
  for (const k of units) if (max >= k) u = k;
  const step = niceStep(max / u, 3) * u;
  const out = [];
  for (let v = step; v <= max * 1.0001; v += step) out.push(v);
  return out;
}

const TIME_STEPS = [60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400];

function timeTicks(t0, t1, target = 6) {
  const span = t1 - t0;
  const step = TIME_STEPS.find((s) => span / s <= target) ?? 86400;
  const tz = new Date().getTimezoneOffset() * 60;
  const out = [];
  let t = Math.ceil((t0 - tz) / step) * step + tz;
  for (; t <= t1; t += step) out.push(t);
  return { ticks: out, step };
}

function timeLabel(t, step) {
  const d = new Date(t * 1000);
  const p = (n) => String(n).padStart(2, "0");
  if (step >= 86400) return d.toLocaleDateString(undefined, { weekday: "short", day: "numeric" });
  if (step >= 21600 && d.getHours() === 0) return d.toLocaleDateString(undefined, { weekday: "short" });
  return `${p(d.getHours())}:${p(d.getMinutes())}`;
}

// ---------------------------------------------------------------- time chart

/**
 * Multi-series time chart with a shared crosshair.
 * series: [{key, color, label}]
 * data: { t: number[], values: {key: (number|null)[]}, peaks?: {key: (number|null)[]}, t0, t1, gap }
 * opts: { yMax (fixed) | yFloor, yFormat, axis: boolean, padBottom }
 */
export class TimeChart {
  constructor(canvas, series, opts = {}) {
    this.canvas = canvas;
    this.series = series;
    this.opts = opts;
    this.hidden = new Set();
    this.data = null;
    this.hoverT = null;
    this.onHover = null;
    canvas.addEventListener("mousemove", (e) => {
      if (!this.data || !this.geom) return;
      const r = canvas.getBoundingClientRect();
      const { x0, x1, t0, t1 } = this.geom;
      const t = t0 + ((e.clientX - r.left - x0) / (x1 - x0)) * (t1 - t0);
      this.onHover?.(Math.min(Math.max(t, t0), t1));
    });
    canvas.addEventListener("mouseleave", () => this.onHover?.(null));
  }

  setData(d) {
    this.data = d;
  }

  toggle(key, on) {
    on ? this.hidden.delete(key) : this.hidden.add(key);
  }

  /** index of the sample nearest time t */
  indexAt(t) {
    const ts = this.data?.t;
    if (!ts?.length || t == null) return -1;
    let lo = 0;
    let hi = ts.length - 1;
    while (hi - lo > 1) {
      const mid = (lo + hi) >> 1;
      ts[mid] < t ? (lo = mid) : (hi = mid);
    }
    return Math.abs(ts[lo] - t) <= Math.abs(ts[hi] - t) ? lo : hi;
  }

  draw() {
    const { ctx, w, h } = fit(this.canvas);
    const d = this.data;
    const o = this.opts;
    const padB = o.axis ? 20 : 6;
    const x0 = 12;
    const x1 = w - 48;
    const y0 = 8;
    const y1 = h - padB;
    const t0 = d?.t0 ?? 0;
    const t1 = d?.t1 ?? 1;
    this.geom = { x0, x1, t0, t1 };

    // y domain
    let yMax = o.yMax;
    if (yMax == null) {
      let m = o.yFloor ?? 1;
      for (const s of this.series) {
        if (this.hidden.has(s.key)) continue;
        for (const v of (d?.peaks?.[s.key] ?? d?.values?.[s.key]) || []) if (v != null && v > m) m = v;
      }
      yMax = m * 1.12;
    }
    const X = (t) => x0 + ((t - t0) / (t1 - t0 || 1)) * (x1 - x0);
    const Y = (v) => y1 - (Math.max(0, v) / yMax) * (y1 - y0);

    // grid + y labels
    ctx.font = FONT();
    ctx.textBaseline = "middle";
    const yt = o.yMax != null ? o.yTicks ?? [25, 50, 75, 100] : bytesTicks(yMax / 1.12);
    for (const v of yt) {
      const yy = Math.round(Y(v)) + 0.5;
      ctx.fillStyle = tok("--line");
      ctx.fillRect(x0, yy, x1 - x0, 1);
      ctx.fillStyle = tok("--fg-4");
      ctx.fillText(o.yFormat ? o.yFormat(v) : String(v), x1 + 8, yy);
    }
    ctx.fillStyle = tok("--line-2");
    ctx.fillRect(x0, Math.round(y1) + 0.5, x1 - x0, 1);

    // x ticks
    const { ticks, step } = timeTicks(t0, t1, Math.max(3, Math.floor((x1 - x0) / 110)));
    ctx.textBaseline = "alphabetic";
    for (const t of ticks) {
      const xx = Math.round(X(t)) + 0.5;
      ctx.fillStyle = tok("--line");
      ctx.fillRect(xx, y0, 1, y1 - y0);
      if (o.axis) {
        ctx.fillStyle = tok("--fg-4");
        const label = timeLabel(t, step);
        const tw = ctx.measureText(label).width;
        ctx.fillText(label, Math.min(Math.max(xx - tw / 2, x0), x1 - tw), h - 5);
      }
    }
    if (!d || !d.t.length) return;

    const gap = d.gap ?? Infinity;
    ctx.save();
    ctx.beginPath();
    ctx.rect(x0, 0, x1 - x0, h);
    ctx.clip();

    for (const s of this.series) {
      if (this.hidden.has(s.key)) continue;
      const vals = d.values[s.key];
      if (!vals) continue;
      const peaks = d.peaks?.[s.key];

      // peak envelope (stored ranges): avg..max band
      if (peaks) {
        ctx.beginPath();
        let open = false;
        let segStart = -1;
        const close = (end) => {
          for (let j = end; j >= segStart; j--) if (vals[j] != null) ctx.lineTo(X(d.t[j]), Y(vals[j]));
          ctx.closePath();
        };
        for (let i = 0; i < d.t.length; i++) {
          const p = peaks[i];
          const brk = p == null || (i > 0 && d.t[i] - d.t[i - 1] > gap);
          if (brk && open) {
            close(i - 1);
            open = false;
          }
          if (p == null) continue;
          if (!open) {
            ctx.moveTo(X(d.t[i]), Y(p));
            segStart = i;
            open = true;
          } else ctx.lineTo(X(d.t[i]), Y(p));
        }
        if (open) close(d.t.length - 1);
        ctx.fillStyle = alpha(s.color, 0.1);
        ctx.fill();
      }

      // line
      ctx.beginPath();
      let pen = false;
      for (let i = 0; i < d.t.length; i++) {
        const v = vals[i];
        if (v == null || (i > 0 && d.t[i] - d.t[i - 1] > gap)) {
          pen = false;
          if (v == null) continue;
        }
        const px = X(d.t[i]);
        const py = Y(v);
        pen ? ctx.lineTo(px, py) : ctx.moveTo(px, py);
        pen = true;
      }
      ctx.lineWidth = s.width ?? 1.4;
      ctx.lineJoin = "round";
      ctx.strokeStyle = s.dim ? alpha(s.color, 0.55) : s.color;
      ctx.stroke();
    }
    ctx.restore();

    // crosshair
    const i = this.indexAt(this.hoverT);
    if (i >= 0) {
      const xx = Math.round(X(d.t[i])) + 0.5;
      ctx.fillStyle = tok("--fg-3");
      ctx.fillRect(xx, y0, 1, y1 - y0);
      for (const s of this.series) {
        if (this.hidden.has(s.key)) continue;
        const v = d.values[s.key]?.[i];
        if (v == null) continue;
        ctx.beginPath();
        ctx.arc(xx, Y(v), 3, 0, Math.PI * 2);
        ctx.fillStyle = tok("--bg-1");
        ctx.fill();
        ctx.lineWidth = 1.5;
        ctx.strokeStyle = s.color;
        ctx.stroke();
      }
    }
  }
}

// ---------------------------------------------------------------- heat strip

const ramp = [];
function heatColor(v) {
  if (!ramp.length) {
    // dark graphite -> cpu hue at full strength (sequential, perceptually even in OKLCH)
    for (let i = 0; i <= 20; i++) {
      const k = i / 20;
      const L = 0.23 + k * 0.62;
      const C = 0.012 + k * 0.11;
      ramp.push(`oklch(${L.toFixed(3)} ${C.toFixed(3)} 232)`);
    }
  }
  return ramp[Math.max(0, Math.min(20, Math.round((v / 100) * 20)))];
}
export { heatColor };

/** rows x cols matrix of 0-100 values; newest column on the right. */
export function heatstrip(canvas, rows, cols) {
  const { ctx, w, h } = fit(canvas);
  const n = rows.length;
  if (!n) return;
  const gap = 1;
  const ch = (h - gap * (n - 1)) / n;
  const cw = (w - gap * (cols - 1)) / cols;
  for (let r = 0; r < n; r++) {
    const row = rows[r];
    const off = cols - row.length;
    for (let c = 0; c < cols; c++) {
      const v = c >= off ? row[c - off] : null;
      ctx.fillStyle = v == null ? tok("--bg-2") : heatColor(v);
      ctx.fillRect(c * (cw + gap), r * (ch + gap), cw, ch);
    }
  }
}

// ---------------------------------------------------------------- day band

/**
 * 24-hour band of sessions. sessions: [{start, end, color}], dayStart (unix), now.
 */
export function dayband(canvas, sessions, dayStart, now) {
  const { ctx, w, h } = fit(canvas);
  const X = (t) => ((t - dayStart) / 86400) * w;
  const top = 6;
  const bh = h - 12;
  ctx.fillStyle = tok("--bg-2");
  ctx.fillRect(0, top, w, bh);
  for (let hr = 3; hr < 24; hr += 3) {
    ctx.fillStyle = tok("--line-2");
    ctx.fillRect(Math.round(X(dayStart + hr * 3600)), 0, 1, h);
  }
  for (const s of sessions) {
    const a = X(Math.max(s.start, dayStart));
    const b = X(Math.min(s.end, dayStart + 86400));
    if (b - a <= 0) continue;
    ctx.fillStyle = s.color;
    ctx.fillRect(a, top, Math.max(b - a, 1), bh);
  }
  if (now >= dayStart && now <= dayStart + 86400) {
    const x = Math.round(X(now));
    ctx.fillStyle = tok("--fg-1");
    ctx.fillRect(x, 0, 1.5, h);
  }
}
