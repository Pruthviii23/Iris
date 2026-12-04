# Iris

A private instrument panel for one Windows PC. Iris watches the machine (load, memory, GPU, disks, network, every app) and what you spend your time on. It notices when something departs from *your* normal, suggests housekeeping, and has a local model write a short brief every hour. When you sign in, it shows where you left off: what you did in each app, a short recap from the local model, and one-click ways back in. It runs entirely on your machine, as a desktop app.

- **Local only.** Binds to `127.0.0.1`. The model runs in your own Ollama. Nothing is uploaded.
- **No recordings.** Iris never captures the screen, audio or keystrokes. It stores numbers (15-second metric buckets), which app had focus and when (window titles optional), signals, and the briefs.
- **Cheap.** About 0.02 to 0.1% CPU and around 100 MB RAM on an i7-13700K. One `NtQuerySystemInformation` call reads every process (the Task Manager approach), about 7 ms per pass. The runner shows its own cost in the status bar.
- **Suggests, never acts.** Cleanup suggestions open the right folder or Settings page. Iris deletes nothing.

## Run

```powershell
pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File scripts\install.ps1   # desktop + Start menu + sign-in
```

`install.ps1` adds an **Iris** shortcut to the desktop and the Start menu, and starts Iris at sign-in after a 30 second pause so the PC can settle first (`-Delay 60` to change it). `scripts\uninstall.ps1` removes all three. Your data stays.

Iris is two processes:

| Process | Command | Notes |
| --- | --- | --- |
| Runner | `pythonw -m iris --no-browser` | Collectors, history, model. Keeps running when the window is closed. |
| Window | `pythonw -m iris.desktop [--delay 30]` | Native window (Edge WebView2) with Iris' own dark title bar and icon. Starts the runner if needed. Opening it again brings the window to the front. |

The dashboard is also at http://127.0.0.1:7717 in any browser. The recap, notes, brief and Ask box need [Ollama](https://ollama.com) with a model pulled (default `llama3.2`). Everything else works without it. Settings are in `config.toml`.

## Resume and app views

- **Resume** shows your last *session*: activity until a break of 45 minutes or more. The local model writes a short recap of it a few minutes after Iris starts (or on demand), ending with a "Pick up" line. Next to it are pick-up columns for Brave, Chrome, Claude Code and VS Code: the pages, projects and conversations you were in, each one click away.
- **Click any app** (in Applications, Activity or Resume) to see what you did in it: focus time, a timeline, and groups from its *lens*. For a browser that means sites, with time per page, searches and videos watched. For VS Code it means projects and files, and for Claude Code it means projects, sessions and prompts. Any app can get a short note from the local model.
- Everything is read locally: browsers' own History databases (copied, never opened in place), VS Code's recent-folders state, Claude Code's transcripts in `~/.claude/projects`. Iris itself still records only which window had focus.
- The page can't launch arbitrary programs. It only asks the runner to run an action the runner registered (by id), and the server rejects requests from other origins.

## Architecture

```
            +---------------------- runner (asyncio, one process) -----------------------+
            |                                                                              |
 Windows -> | collectors/*  --Sample(metrics, detail)-->  Bus  --ws-->  dashboard (web/)   |
            |  cpu mem gpu disk net volumes procs                |                         |
            |  activity host runner                              +--> Store (SQLite)      |
            |                                                    |    history  sessions   |
            | analyzers/*   <--- read bus + store ---------------+    events   insights   |
            |  anomaly  advisor  briefing  recap --> Ollama (local)                        |
            | lenses/*      per-app interpreters: browsers, vscode, claude_code, generic   |
            +------------------------------------------------------------------------------+
```

- **Collector**: samples something on its own interval in a worker thread and returns `Sample(metrics, detail)`. `metrics` are flat floats (`"gpu.temp"`). They get sparklines, stored history and anomaly baselines for free. `detail` is any JSON for the panel that draws it. It's streamed live and never stored.
- **Bus**: latest sample per collector, 15-minute ring buffers per metric, WebSocket fan-out. A stalled tab can't slow collection.
- **Store**: one SQLite file. 15 s buckets (avg + max) as one JSON row each, focus sessions, signals, briefs. Pruned after `retention_days`.
- **Analyzer**: async jobs that read the bus and store and raise signals (`ctx.emit`) or suggestions (`ctx.set_suggestions`).
- **Dashboard**: plain ES modules with no build step. A panel is one module. Charts are hand-rolled canvas, so there's no charting dependency.

### Add a collector (one file, nothing else to edit)

```python
# iris/collectors/battery.py
import psutil
from iris.core.plugin import Collector, Sample

class Battery(Collector):
    id = "battery"
    interval = 30.0
    description = "Charge level and power source"

    def available(self):
        return psutil.sensors_battery() is not None

    def sample(self):
        b = psutil.sensors_battery()
        return Sample({"battery.pct": b.percent}, {"plugged": b.power_plugged})
```

Restart Iris and it appears in the runner inspector (click the status bar). `battery.pct` is now kept in history and available to every analyzer. Turn any plugin off with `[collectors.<id>] enabled = false`.

### Add an analyzer

```python
# iris/analyzers/hot_gpu.py
from iris.core.plugin import Analyzer

class HotGpu(Analyzer):
    id = "hot_gpu"
    interval = 10.0

    async def run(self):
        t = self.ctx.bus.value("gpu.temp")
        if t and t > 80:
            self.ctx.emit("limit", "warn", f"GPU at {t:.0f}C", key="hot_gpu", cooldown=1800)
```

### Add a lens

A lens turns an app's focus time into something you can read. It returns one generic schema (groups with items, sections, actions), so the dashboard renders it without new front-end code.

```python
# iris/lenses/figma.py
from iris.lenses.base import Lens

class Figma(Lens):
    id = "figma"
    noun = "Files"
    exes = ("figma.exe",)
    labels = ("Figma",)
    # parse(title, label) splits "File - Figma" into a group; build() does the rest.
```

Override `launcher()` to add a pick-up column to Resume, and `digest()` to shape what the model reads.

### Add a panel

```js
// iris/web/js/panels/battery.js
import { panel, setText } from "../core/dom.js";
export default {
  id: "battery",
  area: "battery", // unknown areas span the full width at the end
  mount({ store }) {
    const p = panel({ id: "battery", title: "Battery" });
    store.on("sample:battery", (m) => setText(p.body, `${m.m["battery.pct"]}%`));
    return p.root;
  },
};
```

Then add it to `web/js/panels/index.js`.

## Design

The dashboard is meant to stay calm when nothing is wrong and get specific when something is. The choices behind it come from Tufte (sparklines, small multiples, no "mission control" ornament), Stephen Few (one screen, no decoration), Grafana practice (state vs trend panels, fixed series colours), Linear and Vercel's Geist (dark-first, quiet chrome, luminance elevation), and the taste-skill anti-slop rules.

- All tokens live in `web/css/tokens.css`. Panels never use raw values.
- OKLCH graphite surfaces tinted to one hue, with elevation by lightness and no drop shadows.
- Each metric owns a fixed hue (CPU 232, memory 300, GPU 152, disk 88, network 32). Status colours appear only for status. Numbers turn amber or red only past a limit.
- Geist for words, Geist Mono with tabular figures for every number, so columns never jitter.
- Long ranges draw the peak envelope behind the average, so spikes aren't averaged away.
- Live tables don't reshuffle under the pointer. Zero values are dimmed. Motion is 120 to 200 ms ease-out and respects reduced-motion.

## Data and privacy

Everything lives in `data/` (git-ignored). Delete it to forget everything. Window titles can be turned off, or redacted per app, in `config.toml`.

## Roadmap ideas

- CPU temperature and fan speeds (needs LibreHardwareMonitor's WMI provider)
- Per-app network usage (ETW)
- A weekly review page: trends, focus patterns, what changed
- More lenses: Figma, Office documents, terminals (current directory), Spotify
- Signals as Windows toast notifications
- Embedding search over past briefs and signals (`nomic-embed-text` is already installed)
