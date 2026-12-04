"""Productivity: what your focus time went to, and how well it held.

Three ideas, each borrowed from something that has been tested on real people:

- **Score** (RescueTime's Productivity Pulse): every activity has a level from 0
  (most distracting) to 4 (most productive); the score is the time-weighted
  average, scaled to 0..100. Uncategorized time counts as neutral (2), so an
  unknown day sits near 50 instead of being punished or flattered.
- **Deep work** (Cal Newport; Microsoft Viva's focus hours; the Pomodoro unit):
  stretches of 25+ minutes of productive work (level 3+) where no break or
  detour lasted more than 2 minutes.
- **Fragmentation** (Gloria Mark's attention research: ~47 s per screen; Rize's
  context-switch counts): app switches per hour and average time per app.

Layers: lenses say *what* each moment was about (an app, a site, a page);
rules.toml and your own choices say *how productive* it was; the local model
sorts out what no rule covers (see analyzers/productivity.py). Nothing here
judges content it hasn't been told about: unknown stays neutral.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import threading
import time
import tomllib
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from iris.core.runtime import Context

log = logging.getLogger("iris.productivity")

MAX_LEVEL = 4
UNCATEGORIZED = "uncategorized"
USER_KEY = "prod.user"    # kv: activity key -> category (your choices)
AUTO_KEY = "prod.auto"    # kv: activity key -> category (the model's)
RULES_FILE = Path(__file__).with_name("rules.toml")


# ---------------------------------------------------------------- rules

class Rules:
    def __init__(self, extra: list[dict] | None = None):
        data = tomllib.loads(RULES_FILE.read_text(encoding="utf-8"))
        self.categories: dict[str, dict] = {
            cid: {"id": cid, "label": c["label"], "level": int(c["level"]), "about": c.get("about", "")}
            for cid, c in data["categories"].items()}
        self.categories[UNCATEGORIZED] = {"id": UNCATEGORIZED, "label": "Uncategorized", "level": 2,
                                          "about": "nothing has said what this is yet"}
        rules = [*(extra or []), *data["rules"]]  # config.toml rules first
        self.title_rules, self.plain_rules = [], []
        for r in rules:
            if r.get("category") not in self.categories:
                log.warning("rule ignored, unknown category: %s", r)
                continue
            rule = {
                "category": r["category"],
                "exe": {e.lower() for e in r.get("exe", [])},
                "site": [s.lower() for s in r.get("site", [])],
                "title": re.compile(r["title"], re.I) if r.get("title") else None,
                "ambiguous": bool(r.get("ambiguous")),
            }
            (self.title_rules if rule["title"] else self.plain_rules).append(rule)

    @staticmethod
    def _site_matches(subject: str, patterns: list[str]) -> bool:
        host = subject.split(":")[0] if subject.startswith(("localhost", "127.")) else subject
        return any(host == p or host.endswith("." + p) for p in patterns)

    def _applies(self, rule: dict, kind: str, subject: str) -> bool:
        if kind == "app":
            return subject in rule["exe"] or (not rule["exe"] and not rule["site"])
        return self._site_matches(subject, rule["site"]) or (not rule["exe"] and not rule["site"])

    def match(self, kind: str, subject: str, detail: str) -> tuple[str | None, bool]:
        """(category, ambiguous) from rules alone; (None, False) when no rule applies."""
        subject = subject.lower()
        for r in self.title_rules:
            if self._applies(r, kind, subject) and r["title"].search(detail or ""):
                return r["category"], False
        for r in self.plain_rules:
            if (kind == "app" and subject in r["exe"]) or (kind == "site" and self._site_matches(subject, r["site"])):
                return r["category"], r["ambiguous"]
        return None, False


def activity_key(kind: str, subject: str, detail: str | None = None) -> str:
    """Stable id of something you can reclassify: a whole app/site, or one page of it."""
    return f"{kind}:{subject}" + (f"|{detail}" if detail else "")


# ---------------------------------------------------------------- ranges

def window(rng: str, now: float | None = None) -> tuple[float, float, str, str]:
    """(start, end, key, label) for today | yesterday | week | day:YYYY-MM-DD."""
    now = now or time.time()
    today = dt.date.fromtimestamp(now)
    midnight = lambda d: dt.datetime.combine(d, dt.time()).timestamp()  # noqa: E731
    if rng == "yesterday":
        d = today - dt.timedelta(days=1)
        return midnight(d), midnight(today), f"day:{d.isoformat()}", "Yesterday"
    if rng == "week":
        d = today - dt.timedelta(days=6)
        return midnight(d), now, "week", "Last 7 days"
    if rng.startswith("day:"):
        d = dt.date.fromisoformat(rng[4:])
        if d == today:
            return midnight(d), now, "today", "Today"
        return midnight(d), midnight(d + dt.timedelta(days=1)), f"day:{d.isoformat()}", f"{d:%A %d %b}"
    return midnight(today), now, "today", "Today"


# ---------------------------------------------------------------- engine

class Productivity:
    def __init__(self, ctx: "Context"):
        self.ctx = ctx
        opts = ctx.cfg.get("productivity", {}) or {}
        self.deep_min = float(opts.get("deep_work_minutes", 25)) * 60
        self.grace = float(opts.get("deep_work_grace_seconds", 120))
        self.rules = Rules(opts.get("rules"))
        self._cache: dict[tuple, tuple[float, dict]] = {}
        self._lock = threading.Lock()

    def _exe_by_app(self) -> dict[str, str]:
        now = time.time()
        if now - getattr(self, "_exe_at", 0) > 600:
            rows = self.ctx.store.query(
                "SELECT app, exe FROM sessions WHERE exe IS NOT NULL GROUP BY app HAVING MAX(end)")
            self._exe_map = {r["app"]: r["exe"] for r in rows}
            self._exe_at = now
        return self._exe_map

    # ---- classification -------------------------------------------------
    def _classify(self, kind: str, subject: str, detail: str, user: dict, auto: dict) -> tuple[str, str, bool]:
        """(category, source, pending). source: you | rule | model | default."""
        item, whole = activity_key(kind, subject, detail), activity_key(kind, subject)
        if item in user:
            return user[item], "you", False
        if whole in user:
            return user[whole], "you", False
        cat, ambiguous = self.rules.match(kind, subject, detail)
        if cat and not ambiguous:
            return cat, "rule", False
        if ambiguous:
            if item in auto:
                return auto[item], "model", False
            return cat, "rule", True
        if whole in auto:
            return auto[whole], "model", False
        return UNCATEGORIZED, "default", True

    def rows(self, start: float, end: float) -> list[dict]:
        """Active focus rows in range, each with subject, detail and category."""
        store = self.ctx.store
        exe_of = self._exe_by_app()
        raw = []
        for s in store.sessions(start, end):
            if s["afk"]:
                continue
            a, b = max(s["start"], start), min(s["end"], end)
            if b - a >= 1:
                exe = s.get("exe") or exe_of.get(s["app"])  # sessions from before v1.0.1 have no exe
                raw.append({"app": s["app"], "exe": exe, "title": s["title"] or "", "start": a, "end": b,
                            "seconds": b - a})
        by_lens: dict[str, tuple[Any, list[dict]]] = {}
        for r in raw:
            lens = self.ctx.lenses.find(r["exe"], r["app"])
            by_lens.setdefault(f"{lens.id}|{r['app']}", (lens, []))[1].append(r)
        for lens, rows in by_lens.values():
            try:
                subs = lens.subjects(rows, start, end, rows[0]["app"])
            except Exception as exc:  # a lens failing must not break the score
                log.warning("lens %s subjects failed: %s", lens.id, exc)
                subs = [{"kind": "app", "subject": (r["exe"] or r["app"]).lower(), "detail": r["title"]} for r in rows]
            for r, s in zip(rows, subs):
                r.update(s)
        user = store.kv_get(USER_KEY, {}) or {}
        auto = store.kv_get(AUTO_KEY, {}) or {}
        for r in raw:
            r.setdefault("kind", "app")
            r.setdefault("subject", (r["exe"] or r["app"]).lower())
            r.setdefault("detail", r["title"])
            r["category"], r["source"], r["pending"] = self._classify(r["kind"], r["subject"], r["detail"], user, auto)
            r["level"] = self.rules.categories.get(r["category"], self.rules.categories[UNCATEGORIZED])["level"]
        raw.sort(key=lambda r: r["start"])
        return raw

    # ---- the report -----------------------------------------------------
    def report(self, rng: str = "today", full: bool = True) -> dict[str, Any]:
        start, end, key, label = window(rng)
        ck = (key, full, int(end // 30) if key in ("today", "week") else 0)
        with self._lock:
            hit = self._cache.get(ck)
            if hit and time.time() - hit[0] < 30:
                return hit[1]
        rows = self.rows(start, end)
        out = self._summarize(rows, start, end, key, label, full)
        with self._lock:
            self._cache = {k: v for k, v in self._cache.items() if time.time() - v[0] < 60}
            self._cache[ck] = (time.time(), out)
        return out

    def _summarize(self, rows, start, end, key, label, full) -> dict[str, Any]:
        cats = self.rules.categories
        total = sum(r["seconds"] for r in rows)
        weighted = sum(r["seconds"] * r["level"] for r in rows)
        score = round(weighted / (total * MAX_LEVEL) * 100) if total >= 120 else None
        split = {"productive": 0.0, "neutral": 0.0, "distracting": 0.0}
        for r in rows:
            split["productive" if r["level"] >= 3 else "neutral" if r["level"] == 2 else "distracting"] += r["seconds"]

        focus = self._focus(rows, total)
        out: dict[str, Any] = {
            "range": {"key": key, "label": label, "start": start, "end": end},
            "score": score, "total": round(total),
            "split": {k: round(v) for k, v in split.items()},
            "focus": {k: v for k, v in focus.items() if k != "blocks"},
            "pending": sum(1 for _ in {activity_key(r["kind"], r["subject"], r["detail"] if r["pending"] and r["source"] == "rule" else None)
                                       for r in rows if r["pending"]}),
        }
        # top activity, for the card's footer
        acts = self._activities(rows)
        out["top"] = [{"label": a["label"], "category": a["category"], "seconds": a["seconds"]} for a in acts[:3]]
        if not full:
            return out

        out["categories"] = [
            {**cats[cid], "seconds": round(sum(a["seconds"] for a in acts if a["category"] == cid))}
            for cid in cats]
        out["categories"] = sorted([c for c in out["categories"] if c["seconds"] > 0],
                                   key=lambda c: (-c["level"], -c["seconds"]))
        out["activities"] = acts[:80]
        out["blocks"] = focus["blocks"]
        out["bins"] = self._bins(rows, start, end, key)
        out["levels"] = [{"id": c["id"], "label": c["label"], "level": c["level"], "about": c["about"]}
                         for c in sorted(cats.values(), key=lambda c: -c["level"])]
        return out

    def _activities(self, rows) -> list[dict]:
        """Rows grouped by what they were about, with their pages/windows inside."""
        acts: dict[str, dict] = {}
        for r in rows:
            k = activity_key(r["kind"], r["subject"])
            a = acts.setdefault(k, {
                "key": k, "kind": r["kind"], "subject": r["subject"],
                "label": r["subject"] if r["kind"] == "site" else r["app"], "app": r["app"], "exe": r["exe"],
                "seconds": 0.0, "by_cat": defaultdict(float), "items": {}})
            a["seconds"] += r["seconds"]
            a["by_cat"][r["category"]] += r["seconds"]
            it = a["items"].setdefault(r["detail"] or "Untitled", {
                "title": r["detail"] or "Untitled", "key": activity_key(r["kind"], r["subject"], r["detail"]),
                "seconds": 0.0, "category": r["category"], "source": r["source"], "last": 0.0})
            it["seconds"] += r["seconds"]
            it["last"] = max(it["last"], r["end"])
            if r["source"] == "you":
                a["source"] = "you"
            a.setdefault("source", r["source"])
        out = []
        for a in acts.values():
            a["category"] = max(a.pop("by_cat").items(), key=lambda kv: kv[1])[0]
            items = sorted(a.pop("items").values(), key=lambda i: i["seconds"], reverse=True)
            a["mixed"] = len({i["category"] for i in items}) > 1
            a["items"] = [{**i, "seconds": round(i["seconds"])} for i in items[:20]]
            a["seconds"] = round(a["seconds"])
            out.append(a)
        out.sort(key=lambda a: a["seconds"], reverse=True)
        return out

    def _focus(self, rows, total) -> dict[str, Any]:
        # A switch is landing in a different app; passing through one on the way
        # (Alt+Tab, a notification) for under 3 s doesn't count.
        switches, prev = 0, None
        for r in rows:
            if r["seconds"] < 3:
                continue
            if prev is not None and r["app"] != prev:
                switches += 1
            prev = r["app"]
        blocks: list[dict] = []
        cur = None
        for r in rows:
            if r["level"] < 3:
                continue
            if cur and r["start"] - cur["last"] <= self.grace:
                cur["last"] = r["end"]
                cur["work"] += r["seconds"]
            else:
                if cur:
                    blocks.append(cur)
                cur = {"start": r["start"], "last": r["end"], "work": r["seconds"], "what": defaultdict(float)}
            label = r["subject"] if r["kind"] == "site" else r["app"]
            cur["what"][label] += r["seconds"]
        if cur:
            blocks.append(cur)
        longest = max((b["work"] for b in blocks), default=0)
        deep = [b for b in blocks if b["work"] >= self.deep_min]
        hours = total / 3600
        return {
            "deep": round(sum(b["work"] for b in deep)),
            "deep_blocks": len(deep),
            "longest": round(longest),
            "switches": switches,
            "switches_per_hour": round(switches / hours, 1) if hours >= 0.25 else None,
            "per_app": round(total / (switches + 1)) if rows else None,
            "blocks": [{
                "start": b["start"], "end": b["last"], "work": round(b["work"]),
                "what": [k for k, _ in sorted(b["what"].items(), key=lambda kv: kv[1], reverse=True)[:4]],
            } for b in deep],
        }

    def _bins(self, rows, start, end, key) -> dict[str, Any]:
        """Productive / neutral / distracting seconds per hour (a day) or per day (a week)."""
        week = key == "week"
        step = 86400 if week else 3600
        n = 7 if week else 24
        if week:
            first = start
            edges = [dt.datetime.combine(dt.date.fromtimestamp(first) + dt.timedelta(days=i), dt.time()).timestamp()
                     for i in range(n + 1)]
        else:
            edges = [start + i * step for i in range(n + 1)]
        bins = [{"t": edges[i], "p": 0.0, "n": 0.0, "d": 0.0} for i in range(n)]
        for r in rows:
            k = "p" if r["level"] >= 3 else "n" if r["level"] == 2 else "d"
            for i in range(n):
                a, b = max(r["start"], edges[i]), min(r["end"], edges[i + 1])
                if b > a:
                    bins[i][k] += b - a
        return {"unit": "day" if week else "hour", "items": [{**b, "p": round(b["p"]), "n": round(b["n"]),
                                                              "d": round(b["d"])} for b in bins]}

    # ---- trend ----------------------------------------------------------
    def history(self, days: int = 7) -> list[dict]:
        """Score per finished day (cached once a day is over), newest last."""
        today = dt.date.today()
        cache = self.ctx.store.kv_get("prod.days", {}) or {}
        out, dirty = [], False
        for i in range(days, 0, -1):
            d = (today - dt.timedelta(days=i)).isoformat()
            if d not in cache or cache[d].get("v") != 1:
                r = self.report(f"day:{d}", full=False)
                cache[d] = {"v": 1, "score": r["score"], "total": r["total"]}
                dirty = True
            out.append({"day": d, **{k: cache[d][k] for k in ("score", "total")}})
        if dirty:
            cache = {k: v for k, v in cache.items() if k >= (today - dt.timedelta(days=60)).isoformat()}
            self.ctx.store.kv_set("prod.days", cache)
        return out

    def invalidate(self, days: bool = False) -> None:
        with self._lock:
            self._cache.clear()
        if days:
            self.ctx.store.kv_set("prod.days", {})

    # ---- your choices ---------------------------------------------------
    def set_choice(self, key: str, category: str | None) -> None:
        if category is not None and category not in self.rules.categories:
            raise ValueError(f"unknown category {category}")
        user = self.ctx.store.kv_get(USER_KEY, {}) or {}
        if category is None:
            user.pop(key, None)
        else:
            user[key] = category
        self.ctx.store.kv_set(USER_KEY, user)
        self.invalidate(days=True)

    # ---- for the model --------------------------------------------------
    def pending(self, rng: str = "today", limit: int = 24) -> list[dict]:
        """Activities no rule could judge, biggest first: what the model should sort."""
        start, end, *_ = window(rng)
        seen: dict[str, dict] = {}
        for r in self.rows(start, end):
            if not r["pending"]:
                continue
            per_item = r["source"] == "rule"  # an ambiguous site: judge each page
            k = activity_key(r["kind"], r["subject"], r["detail"] if per_item else None)
            e = seen.setdefault(k, {"key": k, "kind": r["kind"], "subject": r["subject"], "app": r["app"],
                                    "detail": r["detail"], "seconds": 0.0, "default": r["category"]})
            e["seconds"] += r["seconds"]
        return sorted(seen.values(), key=lambda e: e["seconds"], reverse=True)[:limit]

    def remember(self, decided: dict[str, str]) -> None:
        auto = self.ctx.store.kv_get(AUTO_KEY, {}) or {}
        auto.update({k: v for k, v in decided.items() if v in self.rules.categories})
        if len(auto) > 4000:  # keep it bounded; oldest insertions go first
            auto = dict(list(auto.items())[-3000:])
        self.ctx.store.kv_set(AUTO_KEY, auto)
        self.invalidate(days=True)

    def digest(self, rep: dict) -> str:
        from iris.lenses.base import dur
        f = rep["focus"]
        lines = [f"Period: {rep['range']['label']}. Active time {dur(rep['total'])}. "
                 f"Score {rep['score']}/100 (time-weighted: 4 = building/creating, 3 = learning, "
                 f"2 = neutral, 1 = entertainment, 0 = social feeds)."]
        lines.append("By category: " + ", ".join(f"{c['label']} {dur(c['seconds'])}" for c in rep.get("categories", [])))
        for a in rep.get("activities", [])[:10]:
            items = "; ".join(i["title"][:60] for i in a["items"][:3])
            lines.append(f"- {a['label']} ({self.rules.categories[a['category']]['label']}) {dur(a['seconds'])}: {items}")
        lines.append(f"Deep work: {dur(f['deep'])} in {f['deep_blocks']} block(s); longest focused stretch "
                     f"{dur(f['longest'])}; {f['switches']} app switches"
                     + (f" ({f['switches_per_hour']}/hour)" if f.get("switches_per_hour") else "") + ".")
        for b in rep.get("blocks", [])[:4]:
            lines.append(f"Deep block {time.strftime('%H:%M', time.localtime(b['start']))}-"
                         f"{time.strftime('%H:%M', time.localtime(b['end']))}: {', '.join(b['what'])}")
        return "\n".join(lines)


def note_kind(rep: dict) -> str:
    """Insight kind of a productivity note: per range *and* day, so today's note
    never shows up tomorrow."""
    r = rep["range"]
    return f"prod:{r['key']}:{dt.date.fromtimestamp(r['start']).isoformat()}"


NOTE_SYSTEM = """You review how someone spent their computer time, from a factual digest.
Write 2 or 3 sentences, at most 60 words, in second person:
what the productive time went to (name the projects or sites), what pulled attention away (if anything),
and one concrete, kind suggestion for next time. Base everything on the digest; never invent details.
No greeting, no heading, no bullet points, no moralizing."""

CLASSIFY_SYSTEM = """You sort computer activities into categories. Reply with JSON only: an object mapping
each item number (as a string) to one category id. Category ids:
{cats}
Judge by what the activity most likely is. A video's title decides whether it is learning or entertainment.
If you can't tell, use "uncategorized"."""
