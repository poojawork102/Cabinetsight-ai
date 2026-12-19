from __future__ import annotations

from typing import Protocol

from ..engine.context import InspectionContext
from ..models.schemas import CheckResult


class QCCheck(Protocol):
    id: str
    name: str
    version: str
    requires: list[str]

    def run(self, ctx: InspectionContext) -> list[CheckResult]: ...
