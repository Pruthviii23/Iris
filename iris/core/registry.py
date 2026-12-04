"""Plugin discovery: every Collector/Analyzer subclass found in the
iris.collectors and iris.analyzers packages is picked up automatically."""

from __future__ import annotations

import importlib
import inspect
import logging
import pkgutil
from types import ModuleType
from typing import TypeVar

from .plugin import Analyzer, Collector

log = logging.getLogger("iris.registry")
T = TypeVar("T")


def _discover(package: ModuleType, base: type[T]) -> list[type[T]]:
    found: list[type[T]] = []
    for mod in pkgutil.iter_modules(package.__path__):
        if mod.name.startswith("_"):
            continue
        try:
            module = importlib.import_module(f"{package.__name__}.{mod.name}")
        except Exception as exc:  # one broken plugin must not take the runner down
            log.warning("plugin module %s failed to import: %s", mod.name, exc)
            continue
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if issubclass(obj, base) and obj is not base and obj.__module__ == module.__name__ and obj.id:
                found.append(obj)
    return found


def collectors() -> list[type[Collector]]:
    from iris import collectors as pkg

    return _discover(pkg, Collector)


def analyzers() -> list[type[Analyzer]]:
    from iris import analyzers as pkg

    return _discover(pkg, Analyzer)
