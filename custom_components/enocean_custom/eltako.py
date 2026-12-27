"""Eltako radio actuators: telegrams, and the travel-time cover estimate.

Every frame below was checked against Eltako's own document "Inhalte der
Eltako-Funktelegramme" (main catalogue, chapter T):

* p. T-15, FSR61 and p. T-16, FR62/FL62: direct switching command, "similar to
  EEP A5-38-08", teach-in ``E0 40 0D 80``;
* p. T-15, FSB61/FSB71 and p. T-16, FJ62: direct drive command with a run time,
  FUNC 3F TYPE 7F, teach-in ``FF F8 0D 80``;
* p. T-17: confirmation telegrams of the bidirectional actuators.

The idea of a cover positioned by its run time comes from
grimmpp/home-assistant-eltako (MIT, see NOTICE). No code of the LGPL
``eltako14bus`` library is used. This module imports nothing from Home
Assistant, so the identity and schema modules can use it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from .enocean_library.protocol.constants import RORG

# Stored in ``switch_type`` / ``cover_type`` of a device row.
ELTAKO_TYPE: Final = "eltako"
COVER_TYPE_D2_05: Final = "d2_05_00"
COVER_TYPES: Final = (COVER_TYPE_D2_05, ELTAKO_TYPE)

RELAY_EEP: Final = "A5-38-08"
COVER_EEP: Final = "A5-3F-7F"

RELAY_TEACH_IN: Final = (0xE0, 0x40, 0x0D, 0x80)
COVER_TEACH_IN: Final = (0xFF, 0xF8, 0x0D, 0x80)

MIN_TRAVEL_SECONDS: Final = 1.0
MAX_TRAVEL_SECONDS: Final = 255.0
MAX_TILT_SECONDS: Final = 30.0

UP: Final = 1
DOWN: Final = -1
_DIRECTION_BYTE: Final = {UP: 0x01, DOWN: 0x02}
_BYTE_DIRECTION: Final = {0x01: UP, 0x02: DOWN}

# DB0: bit 3 marks a data telegram, bit 1 a run time in 100 ms over DB3/DB2.
_COVER_DB0: Final = 0x0A
_RPS_BYTES: Final = 7
_BS4_BYTES: Final = 10


def is_eltako_row(row: Mapping[str, Any]) -> bool:
    """Return whether a device row is an Eltako relay or cover."""
    platform = row.get("platform")
    return (platform == "switch" and row.get("switch_type") == ELTAKO_TYPE) or (
        platform == "cover" and row.get("cover_type") == ELTAKO_TYPE
    )


def _telegram(payload: tuple[int, ...], sender_id: list[int]) -> list[int]:
    return [int(RORG.BS4), *payload, *sender_id, 0x00]


def relay_command(sender_id: list[int], on: bool) -> list[int]:
    """Return "switch output on/off, not blocked" (p. T-15)."""
    return _telegram((0x01, 0x00, 0x00, 0x09 if on else 0x08), sender_id)


def relay_teach_in(sender_id: list[int]) -> list[int]:
    """Return the teach-in telegram of the switching command."""
    return _telegram(RELAY_TEACH_IN, sender_id)


def cover_command(sender_id: list[int], direction: int, seconds: float) -> list[int]:
    """Return "drive up/down for this long, not blocked" (p. T-15)."""
    ticks = round(seconds * 10)
    if not 1 <= ticks <= 0xFFFF:
        raise ValueError("run time out of range")
    return _telegram(
        (ticks >> 8, ticks & 0xFF, _DIRECTION_BYTE[direction], _COVER_DB0), sender_id
    )


def cover_stop(sender_id: list[int]) -> list[int]:
    """Return the stop command."""
    return _telegram((0x00, 0x00, 0x00, _COVER_DB0), sender_id)


def cover_teach_in(sender_id: list[int]) -> list[int]:
    """Return the teach-in telegram of the drive command."""
    return _telegram(COVER_TEACH_IN, sender_id)


def decode_relay(data: Any) -> bool | None:
    """Return the relay state of a confirmation: 0x70 on, 0x50 off (p. T-17)."""
    if (
        not isinstance(data, (list, tuple))
        or len(data) != _RPS_BYTES
        or data[0] != RORG.RPS
    ):
        return None
    return {0x70: True, 0x50: False}.get(data[1])


@dataclass(frozen=True, slots=True)
class CoverFeedback:
    """One confirmation: a start, an end position, or a stop after a run."""

    kind: str  # "start", "end" or "travel"
    direction: int
    seconds: float = 0.0


def decode_cover(data: Any) -> CoverFeedback | None:
    """Decode a cover confirmation (p. T-17), or return None."""
    if not isinstance(data, (list, tuple)) or not data:
        return None
    if data[0] == RORG.RPS and len(data) == _RPS_BYTES:
        return {
            0x70: CoverFeedback("end", UP),
            0x50: CoverFeedback("end", DOWN),
            0x01: CoverFeedback("start", UP),
            0x02: CoverFeedback("start", DOWN),
        }.get(data[1])
    if (
        data[0] == RORG.BS4
        and len(data) == _BS4_BYTES
        and data[4] in (0x0A, 0x0E)
        and data[3] in _BYTE_DIRECTION
    ):
        return CoverFeedback(
            "travel", _BYTE_DIRECTION[data[3]], (data[1] << 8 | data[2]) / 10
        )
    return None


@dataclass(frozen=True, slots=True)
class CoverTimes:
    """Measured run times of one cover, in seconds. ``tilt`` 0 means no slats."""

    opens: float
    closes: float
    tilt: float = 0.0

    def full(self, direction: int) -> float:
        """Return the full run time in one direction."""
        return self.opens if direction == UP else self.closes

    def moving(self, direction: int) -> float:
        """Return the full run time without the slats' own turn."""
        return self.full(direction) - self.tilt


@dataclass(frozen=True, slots=True)
class CoverEstimate:
    """Estimated position and slat angle, 0 closed to 100 open, None unknown."""

    position: float | None = None
    tilt: float | None = None


def end_estimate(direction: int, times: CoverTimes) -> CoverEstimate:
    """Return the estimate at an end position."""
    value = 100.0 if direction == UP else 0.0
    return CoverEstimate(value, value if times.tilt else None)


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, value))


def travel(
    start: CoverEstimate, direction: int, seconds: float, times: CoverTimes
) -> CoverEstimate:
    """Return the estimate after a run.

    The slats turn first, then the cover moves. A run at least as long as the
    full run time reaches the end position wherever it started.
    """
    if seconds >= times.full(direction):
        return end_estimate(direction, times)
    tilt = start.tilt if times.tilt else None
    turning = 0.0
    if times.tilt:
        if tilt is not None:
            remaining = 100.0 - tilt if direction == UP else tilt
            turning = min(seconds, remaining / 100 * times.tilt)
            tilt = _clamp(tilt + direction * turning / times.tilt * 100)
        elif seconds >= times.tilt:
            tilt = 100.0 if direction == UP else 0.0
    position = start.position
    if position is not None:
        position = _clamp(
            position + direction * (seconds - turning) / times.moving(direction) * 100
        )
    return CoverEstimate(position, tilt)


def run_to_position(
    start: CoverEstimate, target: float, times: CoverTimes
) -> tuple[int, float] | None:
    """Return ``(direction, seconds)`` to a partial position, None if there."""
    if start.position is None:
        raise ValueError("position unknown")
    delta = target - start.position
    direction = UP if delta > 0 else DOWN
    seconds = abs(delta) / 100 * times.moving(direction)
    if round(seconds * 10) < 1:
        return None
    if times.tilt and start.tilt is not None:
        remaining = 100.0 - start.tilt if direction == UP else start.tilt
        seconds += remaining / 100 * times.tilt
    return direction, seconds


def run_to_tilt(
    start: CoverEstimate, target: float, times: CoverTimes
) -> tuple[int, float] | None:
    """Return ``(direction, seconds)`` to a slat angle, None if there."""
    if start.tilt is None:
        raise ValueError("tilt unknown")
    delta = target - start.tilt
    seconds = abs(delta) / 100 * times.tilt
    if round(seconds * 10) < 1:
        return None
    return (UP if delta > 0 else DOWN), seconds
