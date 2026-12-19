"""YAML-driven plug-in registry. A crashing plug-in yields UNREADABLE (CHECK_ERROR); the run completes (FR-43)."""
from __future__ import annotations

import importlib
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
            inst = getattr(mod, c["cls"])()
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
        return out
