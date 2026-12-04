"""Launchable actions. The dashboard can only ever trigger an action that the
server itself registered (by id): it can never pass a path or command.

An action is a plain spec:
    {"label": "Monitoring", "argv": [exe, path], "cwd": "...", "kind": "open"}
or, to open a folder/URL/settings page with its default handler:
    {"label": "...", "target": "ms-settings:storagesense"}
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import time
from typing import Any
from urllib.parse import urlparse

log = logging.getLogger("iris.actions")

DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
SAFE_SCHEMES = {"http", "https", "file"}


class Actions:
    def __init__(self, ttl: float = 6 * 3600):
        self._specs: dict[str, tuple[float, dict[str, Any]]] = {}
        self.ttl = ttl

    def register(self, spec: dict[str, Any]) -> str:
        """Store a spec and return its id (stable for identical specs)."""
        aid = hashlib.blake2s(json.dumps(spec, sort_keys=True).encode(), digest_size=8).hexdigest()
        self._specs[aid] = (time.time(), spec)
        if len(self._specs) > 4000:
            cutoff = time.time() - self.ttl
            self._specs = {k: v for k, v in self._specs.items() if v[0] >= cutoff}
        return aid

    def get(self, aid: str) -> dict[str, Any] | None:
        hit = self._specs.get(aid)
        return hit[1] if hit else None

    def run(self, aid: str) -> dict[str, Any]:
        spec = self.get(aid)
        if spec is None:
            raise KeyError(aid)
        if "target" in spec:
            os.startfile(spec["target"])
        else:
            argv = list(spec["argv"])
            for a in argv[1:]:
                if "://" in a and urlparse(a).scheme not in SAFE_SCHEMES:
                    raise ValueError("refusing unsafe URL scheme")
            cwd = spec.get("cwd")
            if cwd and not os.path.isdir(cwd):
                cwd = None
            subprocess.Popen(argv, cwd=cwd, creationflags=DETACHED, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log.info("launched %s", spec.get("label"))
        return spec
