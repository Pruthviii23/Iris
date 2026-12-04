# Iris

A private instrument panel for one Windows PC. Iris watches the machine (load, memory, GPU, disks, network, every app) and what you spend your time on. It notices when something departs from *your* normal, suggests housekeeping, and has a local model write a short brief every hour. When you sign in, it shows where you left off: what you did in each app, a short recap from the local model, and one-click ways back in. It runs entirely on your machine, as a desktop app.

- **Local only.** Binds to `127.0.0.1`. The model runs in your own Ollama. Nothing is uploaded.
- **No recordings.** Iris never captures the screen, audio or keystrokes. It stores numbers (15-second metric buckets), which app had focus and when (window titles optional), signals, and the briefs.
- **Cheap.** About 0.02 to 0.1% CPU and around 100 MB RAM on an i7-13700K. One `NtQuerySystemInformation` call reads every process (the Task Manager approach), about 7 ms per pass. The runner shows its own cost in the status bar.
- **Suggests, never acts.** Cleanup suggestions open the right folder or Settings page. Iris deletes nothing.

## Setup, the easy way

You need a Windows 10 or 11 PC. It takes about five minutes.

1. **Install Python.** Get it from [python.org/downloads](https://www.python.org/downloads/). On the first screen of the installer, tick **"Add python.exe to PATH"**.
2. **Install Ollama** (optional, but it's what writes the notes and recaps). Get it from [ollama.com/download](https://ollama.com/download).
3. **Get Iris.** On GitHub, click the green **Code** button, then **Download ZIP**. Unzip it somewhere it can stay, like your Documents folder.
4. **Double-click `setup.cmd`** in the Iris folder. It installs what's needed, downloads the AI model (about 2 GB, once), and opens Iris.

That's it. An **Iris** icon is now on your desktop and in the Start menu, and Iris opens by itself 30 seconds after you sign in.

- **To close it:** close the window. Iris keeps quietly watching in the background, so your history has no gaps.
- **To update it:** replace the files with a newer download, keeping your `data` folder, and double-click `setup.cmd` again.
- **To remove it:** run `scripts\uninstall.ps1` (right-click it, then **Run with PowerShell**), then delete the folder.

Everything Iris knows stays in its `data` folder on your PC. Nothing is uploaded.

## Setup in detail

### Requirements

| Need | Why | Notes |
| --- | --- | --- |
| Windows 10 or 11 | Iris reads Windows directly (focus, processes, icons) | Tested on Windows 11 |
| Python 3.11+ | runs Iris | `winget install Python.Python.3.12` also works |
| Edge WebView2 | the desktop window | Built into Windows 11; on Windows 10 it comes with Edge |
| [Ollama](https://ollama.com) (optional) | recap, notes, brief, Ask, sorting unknown activities | Iris works without it and turns these features on when it appears |
| NVIDIA GPU (optional) | GPU card in the dashboard | Other GPUs show as "not detected" |

### What `setup.cmd` does

`setup.cmd` runs `scripts\setup.ps1`, which is safe to run again at any time:

1. checks for Python 3.11 or newer, and says how to get it if it's missing
2. `pip install -r requirements.txt`: fastapi, uvicorn, psutil, httpx, pywebview, pillow and nvidia-ml-py
3. if Ollama is installed, pulls the model named in `config.toml` (default `llama3.2`) unless you already have it
4. runs `scripts\install.ps1`, which adds the Desktop, Start menu and Startup shortcuts. These need no admin rights, since the shortcuts belong to your user only
5. opens Iris

Options, from PowerShell: `scripts\setup.ps1 -SkipModel -NoShortcuts -NoStart -Delay 60`.

### Doing it by hand

```powershell
git clone https://github.com/Pruthviii23/Iris.git
cd Iris
python -m pip install -r requirements.txt     # a venv works too
ollama pull llama3.2                           # optional
powershell -ExecutionPolicy Bypass -File scripts\install.ps1   # shortcuts + sign-in (-Delay 60 to change the pause)
pythonw -m iris.desktop                        # open it
```

### How it runs

Iris is two processes:

| Process | Command | Notes |
| --- | --- | --- |
| Runner | `pythonw -m iris --no-browser` | Collectors, history, model. Keeps running when the window is closed. |
| Window | `pythonw -m iris.desktop [--delay 30]` | Native window (Edge WebView2) with Iris' own dark title bar and icon. Starts the runner if needed. Opening it again brings the window to the front. |

- The sign-in shortcut runs the window with `--delay 30`, so the PC settles before Iris starts.
- The dashboard is also at http://127.0.0.1:7717 in any browser, and only on this PC.
- `scripts\start.ps1` opens the window from a terminal.
- `python -m iris` runs the runner in the foreground for debugging. Its log is `data\iris.log`.

### Settings

Everything is in `config.toml`, with comments: port, how long history is kept (`retention_days`, default 30), which model to use, privacy, productivity rules, and per-plugin options. Restart Iris after changing it: close the window, end `pythonw.exe` in Task Manager, and open Iris again.

### Your data

Everything lives in `data\` next to the code. git ignores it, so it never ends up in a repository.

| What | Where | Size |
| --- | --- | --- |
| Metrics, focus sessions, notes, your choices | `data\iris.db` (SQLite) | About 1 MB per 8 hours of use; metrics older than 30 days are deleted |
| Copies of browser history, so the browsers' own files are never touched | `data\cache\history` | Same size as your browser history |
| App icons | `data\cache\icons` | Under 1 MB |
| The window's web cache, and its size and position | `data\webview`, `data\window.json` | About 40 MB |

To start fresh, close Iris and delete `data\`. To move Iris to another folder, move the whole folder and run `setup.cmd` again, so the shortcuts point to the new place.

### Troubleshooting

- **"Python isn't installed" although it is:** the installer's "Add to PATH" box wasn't ticked. Re-run the Python installer, choose *Modify*, and enable it. Or install with `winget`.
- **The window doesn't open:** check `data\iris.log`. Port 7717 may be taken by another program. Change `port` in `config.toml`.
- **No notes or recap:** make sure Ollama is running (it has a tray icon) and the model is pulled (`ollama list`).
- **Sign-in start isn't happening:** open `shell:startup` from the Run box (Win+R); `Iris.lnk` should be there. Run `setup.cmd` again to recreate it.

## Resume and app views

- **Resume** shows your last *session*: activity until a break of 45 minutes or more. The local model writes a short recap of it a few minutes after Iris starts (or on demand), ending with a "Pick up" line. Next to it are pick-up columns for Brave, Chrome, Claude Code and VS Code: the pages, projects and conversations you were in, each one click away.
- **Click any app** (in Applications, Activity or Resume) to see what you did in it: focus time, a timeline, and groups from its *lens*. For a browser that means sites, with time per page, searches and videos watched. For VS Code it means projects and files, and for Claude Code it means projects, sessions and prompts. Any app can get a short note from the local model.
- Everything is read locally: browsers' own History databases (copied, never opened in place), VS Code's recent-folders state, Claude Code's transcripts in `~/.claude/projects`. Iris itself still records only which window had focus.
- The page can't launch arbitrary programs. It only asks the runner to run an action the runner registered (by id), and the server rejects requests from other origins.

## Productivity

The top-right card shows today's productivity score; click it for the detail.

- **Score, 0 to 100.** Every activity (an app, or a site in a browser) belongs to a category with a level: Building and Creating 4, Learning 3, Communication, Utilities and Uncategorized 2, Entertainment 1, Social media 0. The score is the time-weighted average, scaled to 100. This is RescueTime's Productivity Pulse method: 100 means all of it was the most productive kind of work, and unknown time counts as neutral, so it neither flatters nor punishes.
- **Deep work.** Stretches of 25+ minutes of productive work (level 3+) with no break or detour over 2 minutes. This draws on Cal Newport's deep work, Microsoft Viva's focus hours and the Pomodoro unit.
- **Fragmentation.** App switches per hour and average time per app before switching, after Gloria Mark's research on attention (about 47 seconds per screen) and Rize's context-switch counts. Passing through a window for under 3 seconds isn't a switch.
- **Who decides.** Rules in `iris/productivity/rules.toml` (plain data, around 250 apps and sites), then your own `[[productivity.rules]]` in `config.toml`, then the local model for anything no rule covers. Some sites are marked *ambiguous*, like YouTube: there the model judges each video by its title, so a tutorial counts as learning and a trailer as entertainment. Your own choices in the detail view always win.
- The detail view shows the score against your 7-day average, a breakdown by category, focus stats and deep work blocks, the day hour by hour, every activity with its pages and a category picker, and a short review from the local model.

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
            | productivity/ lens subjects + rules.toml (+ model) -> score, deep work         |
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
