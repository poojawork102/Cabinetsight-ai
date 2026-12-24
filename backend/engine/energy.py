"""Energy and time per inspection for the sustainability report (NFR-13, CodeCarbon).

Offline tracker (no IP geolocation, nothing leaves the machine). If CodeCarbon is missing or fails, the run still completes and
records only the wall-clock time."""
from __future__ import annotations

import logging
import os
import time

log = logging.getLogger("cabinetsight.energy")
logging.getLogger("codecarbon").setLevel(logging.ERROR)


class Tracker:
    """start() at construction, stop() once -> dict(tool, energy_kwh, co2e_kg, seconds)."""

    def __init__(self) -> None:
        self.t0 = time.perf_counter()
        self.tool: str | None = None
        self.tracker = None
        try:
            import codecarbon
            from codecarbon import OfflineEmissionsTracker
            self.tracker = OfflineEmissionsTracker(country_iso_code=os.environ.get("CABINETSIGHT_COUNTRY", "IND"), log_level="error",
                                                   save_to_file=False, measure_power_secs=1, tracking_mode="process")
            self.tracker.start()
            self.tool = f"codecarbon {getattr(codecarbon, '__version__', '')}".strip()
        except Exception as exc:  # noqa: BLE001 - energy logging must never break an inspection
            log.info("energy tracking unavailable: %s", exc)
            self.tracker = None

    def stop(self) -> dict:
        info: dict = {"tool": self.tool, "energy_kwh": None, "co2e_kg": None, "seconds": round(time.perf_counter() - self.t0, 3)}
        if self.tracker is not None:
            try:
                self.tracker.stop()
                d = self.tracker.final_emissions_data
                info["energy_kwh"] = float(d.energy_consumed)
                info["co2e_kg"] = float(d.emissions)
            except Exception as exc:  # noqa: BLE001
                log.info("energy tracking failed: %s", exc)
            self.tracker = None
        return info
