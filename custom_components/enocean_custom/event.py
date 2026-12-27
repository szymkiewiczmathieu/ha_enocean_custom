"""Event platform: RPS rockers and the D2-03-0A single push button.

One companion ``event`` entity exists per RPS rocker sender, and one per
sensor row declaring D2-03-0A (:class:`EnOceanSoftButtonEvent`, which decodes
its own telegram). The rest of this text is about the rocker entity.

Home Assistant's native ``event`` domain is the modern way to expose a
remote-control press: a translatable, typed timeline entry with no custom
device trigger needed to react to it from a dashboard or a template. It is
added *in addition to* the existing ``button_pressed`` bus event and the
native device triggers (``device_trigger.py``), which are both untouched
and keep firing exactly as before.

This entity never decodes a radio telegram itself. It listens to the same
``button_pressed`` bus event ``binary_sensor.EnOceanBinarySensor`` already
fires on every RPS telegram, the single source of truth for
press/release/which/onoff, so the two can never disagree. A rocker never
sends a dedicated "long press" telegram, so that event type is computed
locally: the time between a channel's press and its release is measured
against a fixed, non-configurable one-second threshold.

Each single-rocker telegram is reported twice: first under the EEP F6-02 button
name (``button_ai`` ... ``button_bo``), then under the older channel name. The
channel event stays last, so the entity's final ``event_type`` is unchanged for
anything that already reads it.
"""

from __future__ import annotations

from datetime import datetime
from time import monotonic
from typing import Any, ClassVar, Final, override

from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .binary_sensor import EVENT_BUTTON_PRESSED
from .device_rows import (
    add_entities_for_group,
    async_connect_subentry_setup,
    rows_by_subentry,
)
from .enocean_library.protocol.constants import RORG
from .enocean_library.utils import combine_hex
from .entity import EnOceanEntity
from .identity import (
    A514_EEP,
    D2_14_30_EEP,
    SINGLE_INPUT_EEP,
    SMOKE_EEP,
    WATER_LEAK_EEP,
    is_soft_button_row,
    rocker_event_unique_id,
    soft_button_event_unique_id,
)

# Nothing here polls, and reacting to the bus event never sends radio.
PARALLEL_UPDATES = 0

LONG_PRESS_SECONDS: Final = 1.0

# Matches the ``which`` values binary_sensor.py's action_map already assigns
# (0/1 single channel, 10 both channels pressed as one RPS bitfield telegram).
CHANNEL_NAMES: Final[dict[int, str]] = {0: "channel_0", 1: "channel_1", 10: "both"}
_SUFFIXES: Final = ("pressed", "released", "long_pressed")
# EEP F6-02-01/02 "Rocker 1st action" (R1) button behind each (which, onoff)
# pair of binary_sensor.py's action_map: 0x10 AI, 0x30 AO, 0x50 BI, 0x70 BO.
# The two-rocker bitfield telegrams (which == 10) name no single button.
BUTTON_NAMES: Final[dict[tuple[int, int], str]] = {
    (1, 1): "button_ai",
    (1, 0): "button_ao",
    (0, 1): "button_bi",
    (0, 0): "button_bo",
}
# Channel types keep their original order; button types are only appended.
EVENT_TYPES: Final = tuple(
    f"{name}_{suffix}"
    for names in (CHANNEL_NAMES.values(), BUTTON_NAMES.values())
    for name in names
    for suffix in _SUFFIXES
)
# EEPs whose primary binary_sensor entity is not EnOceanBinarySensor and so
# never fires button_pressed: offering this companion for them would be dead.
_NOT_A_ROCKER_EEPS: Final = frozenset(
    (A514_EEP, SMOKE_EEP, D2_14_30_EEP, WATER_LEAK_EEP, SINGLE_INPUT_EEP)
)

# D2-03-0A offset 8, "Button Action" (EEPViewer D2-03-0A.pdf p.5); every other
# value is reserved. The button sends its own long press telegram.
SOFT_BUTTON_ACTIONS: Final[dict[int, str]] = {
    0x01: "simple_press",
    0x02: "double_press",
    0x03: "long_press",
    0x04: "long_press_released",
}
# A repeated copy (repeater count above 0) of the telegram just handled is the
# same press heard again through a repeater, not a new one.
SOFT_BUTTON_REPEAT_SECONDS: Final = 0.5


def _event_entities(rows: list[dict]) -> list[EnOceanEntity]:
    """Build every event entity of one group of rows."""
    return [*_rocker_event_entities(rows), *_soft_button_event_entities(rows)]


def _soft_button_event_entities(rows: list[dict]) -> list[EnOceanSoftButtonEvent]:
    """Build one event entity per sender declared as D2-03-0A."""
    senders = {combine_hex(row["id"]): row for row in rows if is_soft_button_row(row)}
    return [EnOceanSoftButtonEvent(row["id"], row["name"]) for row in senders.values()]


def _rocker_event_entities(rows: list[dict]) -> list[EnOceanRockerEvent]:
    """Build one rocker event entity per sender of a group that may fire button_pressed."""
    entities: list[EnOceanRockerEvent] = []
    seen: set[int] = set()
    for row in rows:
        if row["platform"] != "binary_sensor":
            continue
        metadata = row.get("radio_metadata") or {}
        if metadata.get("eep") in _NOT_A_ROCKER_EEPS:
            continue
        sender = combine_hex(row["id"])
        if sender in seen:
            continue
        seen.add(sender)
        entities.append(EnOceanRockerEvent(row["id"], row["name"]))
    return entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create one event entity per button sender, one batch per device subentry."""
    for subentry_id, rows in rows_by_subentry(entry):
        add_entities_for_group(
            async_add_entities, _event_entities(rows), subentry_id, rows
        )
    async_connect_subentry_setup(hass, entry, async_add_entities, _event_entities)


class EnOceanRockerEvent(EnOceanEntity, EventEntity):
    """Typed press/release/long-press timeline of one rocker sender."""

    _attr_has_entity_name = True
    _attr_translation_key = "rocker_event"
    _attr_device_class = EventDeviceClass.BUTTON
    _attr_event_types: ClassVar[list[str]] = list(EVENT_TYPES)
    # The button_pressed bus event is the sole source of truth, not raw radio.
    _tracks_radio = False

    def __init__(self, dev_id: list[int], dev_name: str) -> None:
        """Bind the companion event entity to one rocker sender."""
        super().__init__(dev_id, dev_name)
        self._attr_unique_id = rocker_event_unique_id(dev_id)
        self._pressed_at: dict[int, datetime] = {}

    @override
    async def async_added_to_hass(self) -> None:
        """Connect to the bus event binary_sensor.py already fires."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.hass.bus.async_listen(EVENT_BUTTON_PRESSED, self._handle_button_event)
        )

    @override
    def value_changed(self, packet: Any) -> None:
        """Do nothing: decoding happens once, in EnOceanBinarySensor."""

    @callback
    def _handle_button_event(self, event: Event) -> None:
        """Translate one button_pressed bus event into a typed event state."""
        data = event.data
        if data.get("id") != self.dev_id:
            return
        pushed = data.get("pushed")
        which = data.get("which")
        channel = CHANNEL_NAMES.get(which)
        if pushed is None or channel is None:
            return
        attributes = {
            "onoff": data.get("onoff"),
            "repeated_telegram": data.get("repeated_telegram"),
        }
        # A release telegram names no button: binary_sensor.py repeats the
        # which/onoff of the last press, and so does the button name here.
        button = BUTTON_NAMES.get((which, data.get("onoff")))
        names = (channel,) if button is None else (button, channel)
        now = dt_util.utcnow()
        if pushed:
            self._pressed_at[which] = now
            self._fire(names, "pressed", attributes)
            return
        self._fire(names, "released", attributes)
        pressed_at = self._pressed_at.pop(which, None)
        if pressed_at is None:
            return
        if (now - pressed_at).total_seconds() >= LONG_PRESS_SECONDS:
            self._fire(names, "long_pressed", attributes)

    def _fire(
        self, names: tuple[str, ...], suffix: str, attributes: dict[str, Any]
    ) -> None:
        """Report one action under each of its names, the channel name last."""
        for name in names:
            self._trigger_event(f"{name}_{suffix}", attributes)
            self.async_write_ha_state()


class EnOceanSoftButtonEvent(EnOceanEntity, EventEntity):
    """Button actions of a D2-03-0A single push button, decoded from radio."""

    _attr_has_entity_name = True
    _attr_translation_key = "soft_button"
    _attr_device_class = EventDeviceClass.BUTTON
    _attr_event_types: ClassVar[list[str]] = list(SOFT_BUTTON_ACTIONS.values())

    def __init__(self, dev_id: list[int], dev_name: str) -> None:
        """Bind the event entity to one button."""
        super().__init__(dev_id, dev_name)
        self._attr_unique_id = soft_button_event_unique_id(dev_id)
        self._last_payload: tuple[int, ...] | None = None
        self._last_at = 0.0

    @override
    def value_changed(self, packet: Any) -> None:
        """Fire the action of a two-byte D2-03-0A telegram; ignore the rest."""
        data = packet.data
        # RORG, two payload bytes, four sender bytes, status.
        if len(data) != 8 or data[0] != RORG.VLD:
            return
        action = SOFT_BUTTON_ACTIONS.get(data[2])
        if action is None:
            return
        now = monotonic()
        payload = tuple(data[1:3])
        if (
            data[-1] & 0x0F
            and payload == self._last_payload
            and now - self._last_at < SOFT_BUTTON_REPEAT_SECONDS
        ):
            return
        self._last_payload, self._last_at = payload, now
        self._trigger_event(action)
        self.schedule_update_ha_state()
