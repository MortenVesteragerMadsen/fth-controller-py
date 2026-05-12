"""Recipe model and player.

A recipe is a sequence of timed segments. Each segment optionally
overrides config fields (pump intensity, target temperature, …) and may
mark the end of the shot. The `Player` opens the controller, applies the
initial config, triggers a drink, and at each segment timestamp issues
another config write. Telemetry is captured to CSV.

Whether the firmware honours mid-shot config writes is the open question
flagged in the implementation plan. Verify on hardware before relying on
multi-segment recipes.
"""

from __future__ import annotations

import csv
import json
import logging
import time
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import List, Optional

from .commands import Controller
from .decode import ConfigBlock, TelemetryFrame

log = logging.getLogger(__name__)


@dataclass
class Segment:
    """One step in a recipe: at time `t_s` (seconds after drink-start),
    apply these field overrides. Fields not listed are left unchanged.

    Set `stop=True` to send a `'S'` instead of a `'C'` at this timestamp.
    """

    t_s: float
    pump_intensity_pct: Optional[float] = None
    desired_temperature_c: Optional[float] = None
    desired_volume_ml: Optional[int] = None
    stop: bool = False

    def apply_to(self, base: ConfigBlock) -> ConfigBlock:
        changes: dict[str, int] = {}
        if self.pump_intensity_pct is not None:
            changes["pump_intensity"] = int(round(self.pump_intensity_pct * 10))
        if self.desired_temperature_c is not None:
            changes["desired_temperature"] = int(round(self.desired_temperature_c * 10))
        if self.desired_volume_ml is not None:
            changes["desired_volume_ml"] = int(self.desired_volume_ml)
        return replace(base, **changes) if changes else base


@dataclass
class Recipe:
    name: str
    segments: List[Segment] = field(default_factory=list)
    initial_pump_intensity_pct: Optional[float] = None
    initial_desired_temperature_c: Optional[float] = None
    initial_desired_volume_ml: Optional[int] = None

    @classmethod
    def from_json(cls, path: Path) -> "Recipe":
        data = json.loads(Path(path).read_text())
        segs = [Segment(**s) for s in data.pop("segments", [])]
        return cls(segments=segs, **data)

    def to_json(self, path: Path) -> None:
        payload = asdict(self)
        Path(path).write_text(json.dumps(payload, indent=2))

    def initial_config(self, base: ConfigBlock) -> ConfigBlock:
        seg0 = Segment(
            t_s=0.0,
            pump_intensity_pct=self.initial_pump_intensity_pct,
            desired_temperature_c=self.initial_desired_temperature_c,
            desired_volume_ml=self.initial_desired_volume_ml,
        )
        return seg0.apply_to(base)

    def sorted_segments(self) -> List[Segment]:
        return sorted(self.segments, key=lambda s: s.t_s)


TELEMETRY_CSV_COLUMNS = [
    "t_s",
    *[f.name for f in fields(TelemetryFrame)],
]


def _telemetry_row(t_s: float, frame: TelemetryFrame) -> dict:
    row = {"t_s": f"{t_s:.3f}"}
    row.update(asdict(frame))
    return row


class Player:
    """Run a `Recipe` against a `Controller`, logging telemetry to CSV.

    Synchronous and single-threaded — relies on the transport's background
    RX thread to keep delivering telemetry frames into its queue while the
    foreground loop runs the segment schedule.
    """

    def __init__(self, controller: Controller, recipe: Recipe, out_csv: Optional[Path] = None) -> None:
        self._fth = controller
        self._recipe = recipe
        self._out_csv = Path(out_csv) if out_csv else None

    def run(self) -> None:
        base = self._fth.read_config()
        initial = self._recipe.initial_config(base)
        self._fth.write_config(initial)
        log.info("initial config written; starting drink")
        self._fth.start_drink()

        start = time.monotonic()
        segments = self._recipe.sorted_segments()
        seg_iter = iter(segments)
        next_seg = next(seg_iter, None)

        csv_file = None
        writer: Optional[csv.DictWriter] = None
        if self._out_csv:
            csv_file = self._out_csv.open("w", newline="")
            writer = csv.DictWriter(csv_file, fieldnames=TELEMETRY_CSV_COLUMNS)
            writer.writeheader()

        try:
            current = initial
            for frame in self._fth.telemetry(timeout=2.0):
                elapsed = time.monotonic() - start
                if writer:
                    writer.writerow(_telemetry_row(elapsed, frame))
                while next_seg is not None and elapsed >= next_seg.t_s:
                    if next_seg.stop:
                        log.info("segment t=%.2fs: stop", next_seg.t_s)
                        self._fth.stop()
                        return
                    current = next_seg.apply_to(current)
                    log.info("segment t=%.2fs: writing config", next_seg.t_s)
                    self._fth.write_config(current)
                    next_seg = next(seg_iter, None)
                if next_seg is None:
                    # No more segments. Keep logging until telemetry stops.
                    continue
        finally:
            if csv_file:
                csv_file.close()
