"""Configuration: defaults here, overrides in ./config.toml (optional).

Each collector/analyzer reads its own table, e.g. [collectors.processes].
`enabled = false` turns any plugin off; every other key is passed to it as options.
"""

from __future__ import annotations

import copy
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS: dict[str, Any] = {
    "server": {"host": "127.0.0.1", "port": 7717, "open_browser": True},
    "storage": {"path": "data/iris.db", "bucket_seconds": 15, "retention_days": 30},
    "live": {"ring_seconds": 900},
    "llm": {
        "enabled": True,
        "host": "http://127.0.0.1:11434",
        "model": "llama3.2:latest",
        "ask_model": "llama3.2:latest",
        "keep_alive": "2m",
        "num_thread": 4,
    },
    "privacy": {
        # Window titles stay on this machine, but you can drop them entirely.
        "store_window_titles": True,
        # Apps whose titles are never stored (case-insensitive exe names).
        "redact_titles_for": ["keepass.exe", "1password.exe", "bitwarden.exe"],
    },
    "collectors": {},
    "analyzers": {},
}


def _merge(base: dict, over: dict) -> dict:
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def load(path: Path | None = None) -> dict[str, Any]:
    cfg = copy.deepcopy(DEFAULTS)
    path = path or ROOT / "config.toml"
    if path.exists():
        with path.open("rb") as f:
            _merge(cfg, tomllib.load(f))
    db = Path(cfg["storage"]["path"])
    cfg["storage"]["path"] = str(db if db.is_absolute() else ROOT / db)
    return cfg
