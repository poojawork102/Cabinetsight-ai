"""p50 / p95 / p99 per endpoint from the JSON logs. Exit code 1 when a p95 is over its budget, so a scheduled task can alert on it.

    docker compose logs --no-log-prefix api | docker compose exec -T api python -m backend.latency"""
from __future__ import annotations

import json
import math
import sys

from .logs import BUDGETS, DEFAULT_BUDGET


def percentile(values: list[float], p: float) -> float:
    s = sorted(values)
    return s[max(0, math.ceil(p / 100 * len(s)) - 1)]          # nearest rank: always a time that really happened


def summarise(lines) -> list[dict]:
    groups: dict[tuple[str, str], list[float]] = {}
    for line in lines:
        try:
            r = json.loads(line)
            key, ms = (f"{r['method']} {r['route']}", f"{int(r['status']) // 100}xx"), float(r["ms"])
        except (ValueError, KeyError, TypeError):
            continue                                              # start-up text and other events
        groups.setdefault(key, []).append(ms)
    out = []
    for (route, status), v in sorted(groups.items()):
        budget = BUDGETS.get(route, DEFAULT_BUDGET) * 1000
        p95 = percentile(v, 95)
        out.append({"route": route, "status": status, "n": len(v), "p50": percentile(v, 50), "p95": p95, "p99": percentile(v, 99),
                    "budget": budget, "over": status == "2xx" and p95 > budget})
    return out


def main() -> int:
    rows = summarise(sys.stdin)
    print(f"{'endpoint':42} {'status':6} {'n':>5} {'p50 ms':>9} {'p95 ms':>9} {'p99 ms':>9} {'budget':>8}")
    for r in rows:
        print(f"{r['route']:42} {r['status']:6} {r['n']:5} {r['p50']:9.0f} {r['p95']:9.0f} {r['p99']:9.0f} {r['budget']:8.0f}{'  OVER' if r['over'] else ''}")
    return 1 if any(r["over"] for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
