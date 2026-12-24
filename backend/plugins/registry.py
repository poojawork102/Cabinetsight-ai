"""YAML-driven plug-in registry. A crashing plug-in yields UNREADABLE (CHECK_ERROR); the run completes (FR-43)."""
from __future__ import annotations

import importlib
import time
import traceback
from dataclasses import dataclass

import yaml

from ..config import CHECKS_YAML
from ..models.schemas import CheckResult, Evidence, Reason, Verdict


@dataclass
class Entry:
    id: str
    ui: str
    enabled: bool
    instance: object
    params: dict


def _find_check(mod):
    """Registry line without `cls`: use the one class in the module that follows the QCCheck contract (id/name/version/run)."""
    found = [v for v in vars(mod).values() if isinstance(v, type) and v.__module__ == mod.__name__
             and all(hasattr(v, a) for a in ("id", "name", "version", "run"))]
    if len(found) != 1:
        raise ValueError(f"{mod.__name__}: expected exactly one QCCheck class, found {len(found)}; add `cls:` to the registry line")
    return found[0]


class Registry:
    def __init__(self, path=CHECKS_YAML):
        self.path = path
        self.entries: list[Entry] = []
        self.reload()

    def reload(self):
        cfg = yaml.safe_load(open(self.path, encoding="utf-8"))
        self.entries = []
        for c in cfg.get("checks", []):
            mod = importlib.import_module(c["module"])
            inst = getattr(mod, c["cls"])() if c.get("cls") else _find_check(mod)()
            self.entries.append(Entry(c["id"], c.get("ui", c["id"]), bool(c.get("enabled", True)), inst, c.get("params", {})))

    def describe(self) -> list[dict]:
        return [{"id": e.id, "ui_key": e.ui, "name": e.instance.name, "version": e.instance.version,
                 "requires": e.instance.requires, "enabled": e.enabled} for e in self.entries]

    def versions(self) -> dict:
        return {e.id: e.instance.version for e in self.entries}

    def select(self, wanted: list[str] | None) -> list[Entry]:
        if not wanted:
            return [e for e in self.entries if e.enabled]
        w = {x.strip() for x in wanted}
        return [e for e in self.entries if e.id in w or e.ui in w]

    def run(self, entries: list[Entry], ctx) -> list[CheckResult]:
        out: list[CheckResult] = []
        for e in entries:
            t0 = time.perf_counter()
            try:
                ctx.options.update(e.params)
                out.extend(e.instance.run(ctx))
            except Exception as exc:  # noqa: BLE001 - plug-in isolation is the requirement
                tb = traceback.format_exc(limit=3)
                out.append(CheckResult(check_id=e.id, item="error", check=getattr(e.instance, "name", e.id), name=f"{e.id} check could not run",
                                       expected="Check completes", found="Error", verdict=Verdict.UNREADABLE, reason_code=Reason.CHECK_ERROR,
                                       detail=f"{type(exc).__name__}: {exc}", action="Retry; if it persists report this run id.",
                                       evidence=Evidence()))
                ctx.cache.setdefault("errors", []).append(tb)
            finally:
                ctx.cache.setdefault("check_seconds", {})[e.id] = round(time.perf_counter() - t0, 3)
        return out
