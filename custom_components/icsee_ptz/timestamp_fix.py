"""TEST ONLY: repair timestamps that step back, instead of dropping the frames.

Some cameras send RTSP timestamps that step back by a few frames now and then.
Home Assistant drops every frame until the timestamps pass the last good one, and
the picture is broken until the next keyframe.

This patches Home Assistant's stream worker, for all cameras, to try the idea
before proposing it to Home Assistant. It is not meant for a release.
"""

from __future__ import annotations

import logging
from typing import Any

_LOGGER = logging.getLogger(__name__)


class TimestampRepair:
    """Keeps the timestamps of one stream moving forward.

    When one steps back, it and the ones after it are shifted, so that it comes
    one normal frame after the last. When the camera's timestamps jump forward
    again, the shift shrinks, so the times do not drift away.
    """

    def __init__(self) -> None:
        self.shift = 0
        self._raw: int | None = None  # last timestamp from the camera
        self._out = 0  # last timestamp given to Home Assistant
        self._step = 1  # last normal time between two frames

    def repair(self, raw: int, max_gap: float) -> int:
        """Return the timestamp to use. Gaps over max_gap are left as they are."""
        if self._raw is not None and abs(raw - self._raw) <= max_gap:
            step = raw - self._raw
            if step <= 0:
                self.shift = self._out + self._step - raw
            else:
                if self.shift and step > 1.5 * self._step:
                    self.shift = max(0, self._out + self._step - raw)
                else:
                    self._step = step
        else:
            self.shift = 0
        self._raw = raw
        self._out = raw + self.shift
        return self._out


def install() -> None:
    """Patch the stream worker, once. Imports it, so run in the executor."""
    try:
        from homeassistant.components.stream import worker  # noqa: PLC0415
    except ImportError as err:
        _LOGGER.warning("Test build: can't repair stream timestamps: %s", err)
        return

    validator = worker.TimestampValidator
    if hasattr(validator, "icsee_ptz_original"):
        return
    original = validator.icsee_ptz_original = validator.is_valid

    def is_valid(self: Any, packet: Any) -> bool:
        if packet.dts is not None:
            repairs = self.__dict__.setdefault("icsee_ptz_repairs", {})
            index = packet.stream.index
            repair = repairs.setdefault(index, TimestampRepair())
            last, raw, before = repair._raw, packet.dts, repair.shift
            shift = repair.repair(raw, self._max_dts_gap) - raw
            if last is not None and raw <= last:
                _LOGGER.warning(
                    "Stream %s (%s): timestamp stepped back by %.0f ms, repaired "
                    "(shift now %.0f ms)",
                    index,
                    packet.stream.type,
                    float((last - raw) * packet.time_base * 1000),
                    float(shift * packet.time_base * 1000),
                )
            elif shift != before:
                _LOGGER.warning(
                    "Stream %s (%s): timestamp jumped forward by %.0f ms "
                    "(shift now %.0f ms)",
                    index,
                    packet.stream.type,
                    float((raw - (last or raw)) * packet.time_base * 1000),
                    float(shift * packet.time_base * 1000),
                )
            if shift:
                packet.dts = raw + shift
                if packet.pts is not None:
                    packet.pts += shift
        return original(self, packet)

    validator.is_valid = is_valid
    _LOGGER.warning("Test build: repairing stream timestamps of all cameras")
