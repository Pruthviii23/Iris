# Iris

A private instrument panel for one Windows PC. Iris watches the machine (load, memory, GPU, disks, network, every app) and what you spend your time on. It notices when something departs from *your* normal, suggests housekeeping, and has a local model write a short brief every hour. It runs entirely on your machine.

- **Local only.** Binds to `127.0.0.1`. The model runs in your own Ollama. Nothing is uploaded.
- **No recordings.** Iris never captures the screen, audio or keystrokes. It stores numbers (15-second metric buckets), which app had focus and when (window titles optional), signals, and the briefs.
- **Cheap.** About 0.02 to 0.1% CPU and around 100 MB RAM on an i7-13700K. One `NtQuerySystemInformation` call reads every process (the Task Manager approach), about 7 ms per pass. The runner shows its own cost in the status bar.
- **Suggests, never acts.** Cleanup suggestions open the right folder or Settings page. Iris deletes nothing.

## Run

```powershell
pip install -r requirements.txt
python -m iris                      # opens http://127.0.0.1:7717
```

| Script | What it does |
| --- | --- |
| `scripts\start.ps1` | Start in the background with no console. If Iris is already running, it just opens the dashboard. |
| `scripts\install-autostart.ps1` | Start at sign-in (adds a Startup-folder shortcut). |
| `scripts\uninstall-autostart.ps1` | Undo the autostart. |

The brief and the Ask box need [Ollama](https://ollama.com) with a model pulled (default `llama3.2`). Everything else works without it. Settings are in `config.toml`.

## Architecture

```
            +---------------------- runner (asyncio, one process) -----------------------+
            |                                                                              |
 Windows -> | collectors/*  --Sample(metrics, detail)-->  Bus  --ws-->  dashboard (web/)   |
            |  cpu mem gpu disk net volumes procs                |                         |
            |  activity host runner                              +--> Store (SQLite)      |
            |                                                    |    history  sessions   |
            | analyzers/*   <--- read bus + store ---------------+    events   insights   |
            |  anomaly  advisor  briefing --> Ollama (local)                               |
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
- Signals as Windows toast notifications
- Embedding search over past briefs and signals (`nomic-embed-text` is already installed)
