"""Eltako radio relay and cover entities (``eltako.py`` holds the telegrams).

Both transmit from their own virtual sender ID, taught to the actuator with
the device-page button, and receive the actuator's confirmations on its own ID.
Nothing is transmitted when Home Assistant starts.
"""

from __future__ import annotations

from datetime import UTC, datetime
from time import monotonic
from typing import Any

from homeassistant.components.cover import (
    ATTR_CURRENT_POSITION,
    ATTR_CURRENT_TILT_POSITION,
    ATTR_POSITION,
    ATTR_TILT_POSITION,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.components.switch import SwitchEntity
from homeassistant.core import CALLBACK_TYPE, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN
from .eltako import (
    COVER_EEP,
    DOWN,
    MAX_TRAVEL_SECONDS,
    RELAY_EEP,
    UP,
    CoverEstimate,
    CoverTimes,
    cover_command,
    cover_stop,
    cover_teach_in,
    decode_cover,
    decode_relay,
    end_estimate,
    relay_command,
    relay_teach_in,
    run_to_position,
    run_to_tilt,
    travel,
)
from .enocean_library.utils import to_hex_string
from .entity import EnOceanEntity, build_radio_optional
from .identity import eltako_cover_unique_id, switch_unique_id

# Added to a full run so that the end position is reached for certain.
FULL_RUN_MARGIN_SECONDS = 1.0
# A run without a closing confirmation leaves the position unknown after this.
RUN_TIMEOUT_SECONDS = MAX_TRAVEL_SECONDS + 45.0
# A repeater can deliver the same stop telegram twice; count the run once.
REPEAT_SECONDS = 1.0


class _EltakoActuator(EnOceanEntity):
    """Shared transmit side: broadcast from the row's virtual sender ID."""

    def __init__(self, dev_id: list[int], dev_name: str, sender_id: list[int]) -> None:
        """Keep the receive ID and the virtual sender apart."""
        super().__init__(dev_id, dev_name)
        self._attr_name = dev_name
        self._sender_id = list(sender_id)
        self._last_command_esp3_accepted: bool | None = None

    def _transport_attributes(self, eep: str) -> dict[str, Any]:
        attributes: dict[str, Any] = {
            "eep": eep,
            "sender_id": to_hex_string(self._sender_id),
            "last_status": self._last_status,
        }
        if self._last_command_esp3_accepted is not None:
            attributes["last_command_esp3_accepted"] = self._last_command_esp3_accepted
        return attributes

    def _transport_result(self, accepted: bool) -> None:
        self._last_command_esp3_accepted = accepted
        self.schedule_update_ha_state()

    def _transmit(self, data: list[int], error: str = "command_rejected") -> None:
        """Queue one telegram; its acceptance says nothing about the actuator."""
        if not self.send_command(
            data,
            build_radio_optional(),
            0x01,
            response_callback=self._transport_result,
        ):
            self._last_command_esp3_accepted = False
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key=error,
                translation_placeholders={"name": self.dev_name},
            )

    def _note_status(self) -> None:
        self._last_status = datetime.now(UTC).isoformat()


class EnOceanEltakoSwitch(_EltakoActuator, SwitchEntity):
    """Eltako radio relay; its state only comes from the relay's confirmation."""

    def __init__(self, dev_id: list[int], dev_name: str, sender_id: list[int]) -> None:
        """Start with an unknown state."""
        super().__init__(dev_id, dev_name, sender_id)
        self._attr_unique_id = switch_unique_id(dev_id, 0)
        self._attr_is_on = None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose the profile, the virtual sender and the transport result."""
        return self._transport_attributes(RELAY_EEP)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Request ON."""
        self._transmit(relay_command(self._sender_id, True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Request OFF."""
        self._transmit(relay_command(self._sender_id, False))

    async def async_eltako_teach_in(self) -> None:
        """Send the teach-in telegram once."""
        self._transmit(relay_teach_in(self._sender_id), "teach_in_rejected")

    def value_changed(self, packet: Any) -> None:
        """Apply a confirmation telegram."""
        state = decode_relay(getattr(packet, "data", None))
        if state is None:
            return
        self._attr_is_on = state
        self._note_status()
        self.async_write_ha_state()


class EnOceanEltakoCover(_EltakoActuator, CoverEntity, RestoreEntity):
    """Eltako radio cover actuator with a position estimated from run times."""

    # The end positions are confirmed; anything in between is an estimate.
    _attr_assumed_state = True

    def __init__(
        self,
        dev_id: list[int],
        dev_name: str,
        sender_id: list[int],
        times: CoverTimes,
    ) -> None:
        """Start with an unknown position."""
        super().__init__(dev_id, dev_name, sender_id)
        self._attr_unique_id = eltako_cover_unique_id(dev_id)
        self._times = times
        self._attr_device_class = (
            CoverDeviceClass.BLIND if times.tilt else CoverDeviceClass.SHUTTER
        )
        features = (
            CoverEntityFeature.OPEN
            | CoverEntityFeature.CLOSE
            | CoverEntityFeature.STOP
            | CoverEntityFeature.SET_POSITION
        )
        if times.tilt:
            features |= (
                CoverEntityFeature.OPEN_TILT
                | CoverEntityFeature.CLOSE_TILT
                | CoverEntityFeature.STOP_TILT
                | CoverEntityFeature.SET_TILT_POSITION
            )
        self._attr_supported_features = features
        self._estimate = CoverEstimate()
        self._at_end = False
        self._moving = 0
        self._moving_since = 0.0
        self._last_travel: tuple[Any, float] | None = None
        self._timeout_unsub: CALLBACK_TYPE | None = None

    # -- state ---------------------------------------------------------------

    @property
    def current_cover_position(self) -> int | None:
        """Return the estimated position."""
        position = self._estimate.position
        return None if position is None else round(position)

    @property
    def current_cover_tilt_position(self) -> int | None:
        """Return the estimated slat angle."""
        tilt = self._estimate.tilt
        return None if tilt is None else round(tilt)

    @property
    def is_closed(self) -> bool | None:
        """Return whether the cover is closed, None while unknown."""
        position = self.current_cover_position
        return None if position is None else position == 0

    @property
    def is_opening(self) -> bool:
        """Return whether the actuator reported an upward start."""
        return self._moving == UP

    @property
    def is_closing(self) -> bool:
        """Return whether the actuator reported a downward start."""
        return self._moving == DOWN

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Say whether the position is an estimate or a confirmed end position."""
        return {
            **self._transport_attributes(COVER_EEP),
            "position_estimated": not self._at_end,
        }

    async def async_added_to_hass(self) -> None:
        """Restore the last estimate; transmit nothing."""
        await super().async_added_to_hass()
        self.async_on_remove(self._cancel_timeout)
        last = await self.async_get_last_state()
        # A run interrupted by the restart ended somewhere unknown.
        if last is None or last.state not in ("open", "closed"):
            return
        self._estimate = CoverEstimate(
            _percentage(last.attributes.get(ATTR_CURRENT_POSITION)),
            _percentage(last.attributes.get(ATTR_CURRENT_TILT_POSITION))
            if self._times.tilt
            else None,
        )

    # -- commands ------------------------------------------------------------

    async def async_open_cover(self, **kwargs: Any) -> None:
        """Run up for the full time."""
        self._full_run(UP)

    async def async_close_cover(self, **kwargs: Any) -> None:
        """Run down for the full time."""
        self._full_run(DOWN)

    async def async_stop_cover(self, **kwargs: Any) -> None:
        """Stop; the actuator answers with the time it really ran."""
        self._transmit(cover_stop(self._sender_id))

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        """Run for the time the requested position needs."""
        target = kwargs[ATTR_POSITION]
        if target in (0, 100):
            self._full_run(UP if target else DOWN)
            return
        self._partial_run(run_to_position, target)

    async def async_open_cover_tilt(self, **kwargs: Any) -> None:
        """Open the slats."""
        self._partial_run(run_to_tilt, 100)

    async def async_close_cover_tilt(self, **kwargs: Any) -> None:
        """Close the slats."""
        self._partial_run(run_to_tilt, 0)

    async def async_set_cover_tilt_position(self, **kwargs: Any) -> None:
        """Turn the slats to an angle."""
        self._partial_run(run_to_tilt, kwargs[ATTR_TILT_POSITION])

    async def async_stop_cover_tilt(self, **kwargs: Any) -> None:
        """Stop."""
        self._transmit(cover_stop(self._sender_id))

    async def async_eltako_teach_in(self) -> None:
        """Send the teach-in telegram once."""
        self._transmit(cover_teach_in(self._sender_id), "teach_in_rejected")

    def _full_run(self, direction: int) -> None:
        self._transmit(
            cover_command(
                self._sender_id,
                direction,
                self._times.full(direction) + FULL_RUN_MARGIN_SECONDS,
            )
        )

    def _partial_run(self, planner: Any, target: float) -> None:
        """Send a run computed from the estimate, or refuse without one."""
        if self._moving:
            raise self._refused("cover_moving")
        try:
            run = planner(self._estimate, target, self._times)
        except ValueError:
            raise self._refused("cover_position_unknown") from None
        if run is not None:
            self._transmit(cover_command(self._sender_id, *run))

    def _refused(self, key: str) -> ServiceValidationError:
        return ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key=key,
            translation_placeholders={"name": self.dev_name},
        )

    # -- feedback ------------------------------------------------------------

    def value_changed(self, packet: Any) -> None:
        """Move the estimate from the actuator's confirmations only."""
        feedback = decode_cover(getattr(packet, "data", None))
        if feedback is None:
            return
        now = monotonic()
        if feedback.kind == "start":
            if self._moving == feedback.direction:
                return
            if self._moving:
                # Reversed without a stop telegram: count the time observed.
                self._estimate = travel(
                    self._estimate,
                    self._moving,
                    now - self._moving_since,
                    self._times,
                )
            self._moving = feedback.direction
            self._moving_since = now
            self._at_end = False
            self._arm_timeout()
        elif feedback.kind == "end":
            self._estimate = end_estimate(feedback.direction, self._times)
            self._at_end = True
            self._stopped()
        else:
            if (
                not self._moving
                and self._last_travel is not None
                and self._last_travel[0] == feedback
                and now - self._last_travel[1] < REPEAT_SECONDS
            ):
                return
            self._last_travel = (feedback, now)
            self._estimate = travel(
                self._estimate, feedback.direction, feedback.seconds, self._times
            )
            self._at_end = False
            self._stopped()
        self._note_status()
        self.async_write_ha_state()

    def _stopped(self) -> None:
        self._moving = 0
        self._cancel_timeout()

    def _contact_lost(self) -> None:
        """Forget the position of a run whose end can no longer be heard."""
        if self._moving:
            self._forget_run()

    def _forget_run(self) -> None:
        self._estimate = CoverEstimate()
        self._at_end = False
        self._stopped()

    def _arm_timeout(self) -> None:
        self._cancel_timeout()
        self._timeout_unsub = async_call_later(
            self.hass, RUN_TIMEOUT_SECONDS, self._run_timed_out
        )

    @callback
    def _cancel_timeout(self) -> None:
        if self._timeout_unsub is not None:
            self._timeout_unsub()
            self._timeout_unsub = None

    @callback
    def _run_timed_out(self, _now: Any) -> None:
        self._timeout_unsub = None
        self._forget_run()
        self.async_write_ha_state()


def _percentage(value: Any) -> float | None:
    """Return a restored 0..100 attribute, or None."""
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not 0 <= value <= 100
    ):
        return None
    return float(value)
