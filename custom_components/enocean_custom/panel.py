"""Admin-only EnOcean side panel and bounded live telegram stream.

The static JavaScript asset contains no data. Every runtime fact is returned by
an admin-decorated websocket command. Telegram recording is off until at least
one admin subscribes, is bounded to 100 in-memory entries, and is cleared when
the last subscription ends. No preference or telegram is persisted.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

import voluptuous as vol
from homeassistant.components import panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.loader import async_get_integration

from .const import CONF_ALLOW_SIMULATION, DOMAIN, SIGNAL_RECEIVE_MESSAGE
from .d2_05 import parse_d2_05_00_status
from .device_rows import configured_rows, device_subentries
from .eep_catalog import generic_profile
from .enocean_library.protocol.constants import RORG
from .enocean_library.protocol.d2 import parse_d2_01_actuator_status
from .enocean_library.utils import combine_hex, to_hex_string
from .identity import ui_device_entity_identities
from .inbox import packet_observation, parse_reference_text, parse_sender_text
from .runtime import get_gateway

PANEL_URL_PATH: Final = "enocean_custom"
PANEL_COMPONENT: Final = "enocean-custom-panel"
PANEL_JS_URL: Final = "/api/enocean_custom/panel.js"
PANEL_COMMAND: Final = "enocean_custom/panel"
PANEL_STREAM_COMMAND: Final = "enocean_custom/telegram_stream/subscribe"
PANEL_ADOPT_COMMAND: Final = "enocean_custom/adopt"
MASKED_ID: Final = "••:••:••:••"
MAX_TELEGRAMS: Final = 100
ADOPTION_URL: Final = "/config/integrations/integration/enocean_custom"
_DATA_PANEL_REGISTERED: Final = "enocean_custom_panel_registered"
# Fixed texts only: a refusal never echoes the submitted value back.
_ADOPT_REFUSALS: Final = {
    "invalid_sender": "The sender must be a four-byte ID formatted AA:BB:CC:DD",
    "sender_not_observed": "This transmitter is no longer in the passive inbox",
    "sender_already_configured": "This transmitter is already configured",
}


def _format_sender(sender: int, anonymize: bool) -> str:
    if anonymize:
        return MASKED_ID
    return to_hex_string(list(sender.to_bytes(4, "big")))


def _summary(packet: Any, profile: dict[str, Any] | None) -> tuple[str | None, str]:
    """Decode only a profile declared by configuration, never infer one from ID."""
    data = getattr(packet, "data", [])
    rorg = data[0] if data else None
    eep = (profile or {}).get("eep")
    if rorg == RORG.RPS:
        if len(data) < 2:
            return eep, "RPS telegram"
        message_kind = getattr(packet, "status", 0) >> 4
        # Match binary_sensor.py: only T1=3 is pressed and T1=2 released.
        # Other ERP1 status values do not prove a rocker transition.
        action = {3: "pressed", 2: "released"}.get(message_kind, "unknown")
        if eep == "F6-05-02" and len(data) > 1:
            state = {0x00: "clear", 0x10: "alarm", 0x30: "battery low"}.get(data[1])
            if state:
                return eep, f"Smoke {state}"
        return eep, f"RPS {action} (0x{data[1]:02X})"
    if rorg == RORG.BS1 and len(data) > 1:
        state = {0x08: "open", 0x09: "closed"}.get(data[1])
        return eep, f"Contact {state}" if state else "1BS telegram"
    if rorg == RORG.BS4:
        if eep == "A5-20-04" and len(data) >= 5:
            if data[4] & 0x01:
                return eep, f"Valve failure 0x{data[3]:02X}"
            temperature = round(10 + data[3] * 20 / 255, 1)
            return eep, f"Valve {min(data[1], 100)} %, {temperature} °C"
        if eep:
            generic = generic_profile(eep)
            if generic is not None and (decoded := generic.decode(data)):
                facts = ", ".join(f"{key}={value}" for key, value in decoded.items())
                return eep, facts or "4BS data"
        return eep, "4BS data"
    if rorg == RORG.VLD:
        if eep == "D2-05-00":
            status = parse_d2_05_00_status(data)
            if status is not None:
                position = (
                    "unknown" if status.position is None else f"{status.position} %"
                )
                return eep, f"Cover {position} open, lock {status.locking_mode}"
        if eep and eep.startswith("D2-01-"):
            status = parse_d2_01_actuator_status(data)
            if status is not None:
                return eep, f"Channel {status.channel} output {status.output_value} %"
        return eep, "VLD telegram"
    if rorg == RORG.UTE:
        return eep, "UTE teach-in telegram"
    return eep, f"RORG 0x{rorg:02X}" if rorg is not None else "Radio telegram"


@dataclass(frozen=True, slots=True)
class TelegramRecord:
    """One bounded record; raw and sanitized views are derived per subscriber."""

    received_at: str
    sender_int: int
    rorg: int
    data: tuple[int, ...]
    sanitized_data: tuple[int, ...] | None
    rssi_dbm: int | None
    repeater_count: int | None
    simulated: bool
    eep: str | None
    summary: str


class TelegramMonitor:
    """Record only while an admin subscription exists; never persist anything."""

    def __init__(
        self, profile_for_sender: Callable[[int], dict[str, Any] | None] | None = None
    ) -> None:
        self._profile_for_sender = profile_for_sender or (lambda sender: None)
        self._records: list[TelegramRecord] = []
        self._listeners: list[tuple[Callable[[dict[str, Any]], None], bool]] = []

    @property
    def enabled(self) -> bool:
        """Return whether recording is currently enabled by a subscriber."""
        return bool(self._listeners)

    @callback
    def subscribe(
        self, listener: Callable[[dict[str, Any]], None], *, anonymize: bool
    ) -> Callable[[], None]:
        """Attach one subscriber and return its idempotent unsubscribe callback."""
        item = (listener, anonymize)
        self._listeners.append(item)
        subscribed = True

        def unsubscribe() -> None:
            nonlocal subscribed
            if not subscribed:
                return
            subscribed = False
            if item in self._listeners:
                self._listeners.remove(item)
            if not self._listeners:
                self._records.clear()

        return unsubscribe

    @callback
    def record(self, packet: Any) -> None:
        """Capture one packet from the real dispatcher and notify subscribers."""
        if not self._listeners:
            return
        observation = packet_observation(packet)
        if observation is None:
            return
        data = getattr(packet, "data", [])
        profile = self._profile_for_sender(observation.sender_id)
        eep, summary = _summary(packet, profile)
        record = TelegramRecord(
            received_at=datetime.now(UTC).isoformat(),
            sender_int=observation.sender_id,
            rorg=observation.rorg,
            data=tuple(data),
            sanitized_data=observation.payload,
            rssi_dbm=observation.rssi_dbm,
            repeater_count=observation.repeater_count,
            simulated=getattr(packet, "simulated", False) is True,
            eep=eep,
            summary=summary,
        )
        self._records.append(record)
        del self._records[:-MAX_TELEGRAMS]
        for listener, anonymize in tuple(self._listeners):
            listener(self._view(record, anonymize))

    def _view(self, record: TelegramRecord, anonymize: bool) -> dict[str, Any]:
        data = record.sanitized_data if anonymize else record.data
        return {
            "received_at": record.received_at,
            "sender": _format_sender(record.sender_int, anonymize),
            "rorg": f"0x{record.rorg:02X}",
            "data": list(data) if data is not None else None,
            "rssi_dbm": record.rssi_dbm,
            "repeater_count": record.repeater_count,
            "simulated": record.simulated,
            "eep": record.eep,
            "summary": record.summary,
        }

    def snapshot(self, *, anonymize: bool = True) -> list[dict[str, Any]]:
        """Return a copy of the bounded backlog in the caller's privacy mode."""
        return [self._view(record, anonymize) for record in self._records]

    @callback
    def close(self) -> None:
        """Disable recording and forget every observation."""
        self._listeners.clear()
        self._records.clear()


def _observation_payload(observation: Any, anonymize: bool) -> dict[str, Any]:
    return {
        "last_seen": observation.last_seen.isoformat(),
        "packet_count": observation.packet_count,
        "last_rssi_dbm": observation.last_rssi_dbm,
        "last_repeater_count": observation.last_repeater_count,
    }


def _row_channel(
    hass: HomeAssistant, registry: er.EntityRegistry, row: dict[str, Any]
) -> dict[str, Any]:
    """Describe one configured row: its own entity and that entity's state."""
    identities = ui_device_entity_identities(row)
    entity_id = (
        registry.async_get_entity_id(identities[0][0], DOMAIN, identities[0][1])
        if identities
        else None
    )
    state = hass.states.get(entity_id) if entity_id is not None else None
    channel = row.get("channel")
    return {
        "name": row["name"],
        "platform": row["platform"],
        # Zero-based, exactly as stored; the panel shows it one-based.
        "channel": (
            channel
            if isinstance(channel, int) and not isinstance(channel, bool)
            else None
        ),
        "device_class": row.get("device_class"),
        "eep": (row.get("radio_metadata") or {}).get("eep"),
        "entity_id": entity_id,
        "state": state.state if state is not None else None,
        "unit": (
            state.attributes.get("unit_of_measurement") if state is not None else None
        ),
    }


def _channel_order(channel: dict[str, Any]) -> tuple[int, int]:
    """Sort relay outputs by channel; rows without one keep their order."""
    value = channel["channel"]
    return (0, value) if value is not None else (1, 0)


def build_panel_snapshot(
    hass: HomeAssistant,
    entry: ConfigEntry,
    gateway: Any,
    *,
    anonymize: bool,
) -> dict[str, Any]:
    """Build the current read-only devices/nearby/gateway view on the HA loop.

    One device per sender. Its radio facts (last seen, packets, RSSI,
    repeater) belong to the module; ``channels`` lists every configured row
    of the sender (two relay outputs, a rocker that is also a switch...)
    with the state of that row's own entity. The top-level ``name``,
    ``entity_id`` and ``state`` remain those of the first row, unchanged.
    """
    rows = configured_rows(entry)
    by_sender: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        by_sender.setdefault(combine_hex(row["id"]), []).append(row)
    inbox = gateway.inbox
    registry = er.async_get(hass)
    devices: list[dict[str, Any]] = []
    for sender, sender_rows in by_sender.items():
        first = sender_rows[0]
        observation = inbox.get(sender) if inbox is not None else None
        channels = [_row_channel(hass, registry, row) for row in sender_rows]
        primary = channels[0]
        devices.append(
            {
                "name": first["name"],
                "sender": _format_sender(sender, anonymize),
                "entity_id": primary["entity_id"],
                "state": primary["state"],
                "unit": primary["unit"],
                "available": gateway.available,
                "platforms": sorted({row["platform"] for row in sender_rows}),
                "eep": primary["eep"],
                "device_class": primary["device_class"],
                "channels": sorted(channels, key=_channel_order),
                **(
                    _observation_payload(observation, anonymize)
                    if observation is not None
                    else {
                        "last_seen": None,
                        "packet_count": 0,
                        "last_rssi_dbm": None,
                        "last_repeater_count": None,
                    }
                ),
            }
        )
    nearby: list[dict[str, Any]] = []
    if inbox is not None:
        for sender, observation in inbox.observations():
            sender_rows = by_sender.get(sender)
            nearby.append(
                {
                    "sender": _format_sender(sender, anonymize),
                    # Names this transmitter while its ID stays masked, so one
                    # can be followed between two snapshots and picked.
                    "ref": inbox.reference(sender),
                    "configured": sender_rows is not None,
                    # The name the user gave it, when it is already theirs.
                    "name": sender_rows[0]["name"] if sender_rows else None,
                    "rorgs": sorted(f"0x{rorg:02X}" for rorg in observation.rorgs),
                    **_observation_payload(observation, anonymize),
                }
            )
    info = gateway.gateway_info
    diagnostics = gateway.diagnostics()
    monitor = gateway.telegram_monitor
    return {
        "devices": devices,
        "nearby": nearby,
        "gateway": {
            "available": gateway.available,
            "worker_alive": diagnostics.get("thread_alive", False),
            "app_version": info.app_version if info else None,
            "api_version": info.api_version if info else None,
            "chip_version": info.chip_version if info else None,
            "app_description": info.app_description if info else None,
            "base_id": (
                _format_sender(combine_hex(gateway.base_id), anonymize)
                if gateway.base_id
                else None
            ),
            "repeater": (
                {
                    "enabled": gateway.repeater.enabled,
                    "level": gateway.repeater.level,
                }
                if gateway.repeater
                else None
            ),
            "received_radio_packets": gateway.received_radio_packets,
            "last_packet_at": (
                gateway.last_packet_at.isoformat() if gateway.last_packet_at else None
            ),
            "last_error": diagnostics.get("last_error"),
            # Since when the passive inbox has been filling: lets the panel
            # tell "not heard yet" from "silent for hours".
            "listening_since": inbox.since.isoformat() if inbox is not None else None,
        },
        "stream": {
            "enabled": bool(monitor and monitor.enabled),
            "size": len(monitor.snapshot()) if monitor else 0,
        },
        "simulation_allowed": entry.options.get(CONF_ALLOW_SIMULATION) is True,
        "adoption_url": ADOPTION_URL,
    }


def _loaded_panel_context(hass: HomeAssistant) -> tuple[ConfigEntry, Any] | None:
    gateway = get_gateway(hass)
    if gateway is None or gateway.entry_id is None:
        return None
    entry = hass.config_entries.async_get_entry(gateway.entry_id)
    if entry is None:
        return None
    return entry, gateway


@websocket_api.websocket_command(
    {
        vol.Required("type"): PANEL_COMMAND,
        vol.Optional("anonymize", default=True): bool,
    }
)
@websocket_api.require_admin
@callback
def ws_panel_snapshot(
    hass: HomeAssistant, connection: Any, msg: dict[str, Any]
) -> None:
    """Return one admin snapshot; no unauthenticated HTTP data endpoint exists."""
    context = _loaded_panel_context(hass)
    if context is None:
        connection.send_message(
            websocket_api.error_message(
                msg["id"], "gateway_not_loaded", "The EnOcean gateway is not loaded"
            )
        )
        return
    entry, gateway = context
    connection.send_message(
        websocket_api.result_message(
            msg["id"],
            build_panel_snapshot(hass, entry, gateway, anonymize=msg["anonymize"]),
        )
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): PANEL_STREAM_COMMAND,
        vol.Optional("anonymize", default=True): bool,
    }
)
@websocket_api.require_admin
@callback
def ws_telegram_subscribe(
    hass: HomeAssistant, connection: Any, msg: dict[str, Any]
) -> None:
    """Enable the bounded stream for one admin connection and send its backlog."""
    context = _loaded_panel_context(hass)
    if context is None:
        connection.send_message(
            websocket_api.error_message(
                msg["id"], "gateway_not_loaded", "The EnOcean gateway is not loaded"
            )
        )
        return
    _entry, gateway = context
    monitor = gateway.telegram_monitor
    message_id = msg["id"]
    if (previous := connection.subscriptions.pop(message_id, None)) is not None:
        previous()
    anonymize = msg["anonymize"]
    unsubscribe = monitor.subscribe(
        lambda record: connection.send_message(
            websocket_api.event_message(message_id, record)
        ),
        anonymize=anonymize,
    )
    connection.subscriptions[message_id] = unsubscribe
    connection.send_message(
        websocket_api.result_message(
            message_id,
            {
                "enabled": True,
                "anonymize": anonymize,
                "telegrams": monitor.snapshot(anonymize=anonymize),
            },
        )
    )


def _sender_text(value: Any) -> str:
    """Accept exactly one four-byte ``AA:BB:CC:DD`` sender, nothing looser."""
    if parse_sender_text(value) is None:
        raise vol.Invalid("sender must be a four-byte ID formatted AA:BB:CC:DD")
    return value


def _reference_text(value: Any) -> str:
    """Accept exactly one reference as handed out by the panel snapshot."""
    if parse_reference_text(value) is None:
        raise vol.Invalid("ref must be a reference from the panel snapshot")
    return value


def _one_adoption_target(message: dict[str, Any]) -> dict[str, Any]:
    """Require the transmitter to be named once: by its ID or by reference."""
    if ("sender" in message) == ("ref" in message):
        raise vol.Invalid("exactly one of sender or ref is required")
    return message


@websocket_api.websocket_command(
    vol.All(
        vol.Schema(
            {
                vol.Required("type"): PANEL_ADOPT_COMMAND,
                vol.Optional("sender"): _sender_text,
                vol.Optional("ref"): _reference_text,
            }
        ),
        _one_adoption_target,
    )
)
@websocket_api.require_admin
@callback
def ws_adopt(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Pre-fill the manual add form with one observed, unconfigured sender.

    Radio-silent and non-persistent: no learn window is opened and nothing is
    paired. The transmitter is named either by its revealed ID or by the
    reference the snapshot gave for it, which works while IDs are masked. Both
    are re-validated here even though the command schema already checked
    them, so the handler is safe when called directly.
    """
    context = _loaded_panel_context(hass)
    if context is None:
        connection.send_message(
            websocket_api.error_message(
                msg["id"], "gateway_not_loaded", "The EnOcean gateway is not loaded"
            )
        )
        return
    _entry, gateway = context
    inbox = gateway.inbox
    refusal: str | None
    if inbox is None:
        refusal = "invalid_sender"
    elif "ref" in msg and "sender" not in msg:
        if parse_reference_text(msg["ref"]) is None:
            refusal = "invalid_sender"
        elif (sender := inbox.sender_for_reference(msg["ref"])) is None:
            # Evicted, or handed out before the integration was reloaded.
            refusal = "sender_not_observed"
        else:
            refusal = inbox.request_adoption(sender)
    elif (sender := parse_sender_text(msg.get("sender"))) is None:
        refusal = "invalid_sender"
    else:
        refusal = inbox.request_adoption(sender)
    if refusal is not None:
        connection.send_message(
            websocket_api.error_message(msg["id"], refusal, _ADOPT_REFUSALS[refusal])
        )
        return
    connection.send_message(
        websocket_api.result_message(
            msg["id"], {"adoption_url": ADOPTION_URL, "prefilled": True}
        )
    )


def async_setup_entry_panel(
    hass: HomeAssistant, entry: ConfigEntry, gateway: Any
) -> None:
    """Attach one entry-scoped monitor to the real receive dispatcher."""
    if getattr(gateway, "telegram_monitor", None) is not None:
        return

    # Resolving the rows validates every one of them. While the stream is
    # open that would run for each telegram, so the first row of each sender
    # is kept for as long as the entry's row sources are the same objects.
    # Home Assistant never edits ``options`` or a subentry's ``data`` in
    # place: every write installs a new read-only mapping, so comparing
    # identities is an exact, O(devices) change test with no listener.
    cached_sources: tuple[Any, ...] | None = None
    cached_profiles: dict[int, dict[str, Any]] = {}

    def row_sources() -> tuple[Any, ...] | None:
        """Return the mappings the rows are read from, or None if mutable."""
        options = getattr(entry, "options", None)
        if not isinstance(options, MappingProxyType):
            return None
        sources: list[Any] = [options]
        for subentry in device_subentries(entry).values():
            if not isinstance(subentry.data, MappingProxyType):
                return None
            sources.append(subentry.data)
        return tuple(sources)

    def profile_for_sender(sender: int) -> dict[str, Any] | None:
        nonlocal cached_sources, cached_profiles
        sources = row_sources()
        if (
            sources is not None
            and cached_sources is not None
            and len(sources) == len(cached_sources)
            and all(
                new is old for new, old in zip(sources, cached_sources, strict=True)
            )
        ):
            return cached_profiles.get(sender)
        profiles: dict[int, dict[str, Any]] = {}
        for row in configured_rows(entry):
            profiles.setdefault(
                combine_hex(row["id"]),
                {
                    "eep": (row.get("radio_metadata") or {}).get("eep"),
                    "platform": row["platform"],
                    "device_class": row.get("device_class"),
                },
            )
        cached_sources, cached_profiles = sources, profiles
        return profiles.get(sender)

    monitor = TelegramMonitor(profile_for_sender)
    gateway.telegram_monitor = monitor
    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_RECEIVE_MESSAGE, monitor.record)
    )
    entry.async_on_unload(monitor.close)


async def async_setup_panel(hass: HomeAssistant) -> None:
    """Register the static shell, admin panel and admin websocket commands once."""
    if hass.data.get(_DATA_PANEL_REGISTERED):
        return
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                PANEL_JS_URL,
                str(Path(__file__).with_name("www") / "enocean-custom-panel.js"),
                False,
            )
        ]
    )
    integration = await async_get_integration(hass, DOMAIN)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_COMPONENT,
        sidebar_title="EnOcean",
        sidebar_icon="mdi:radio-tower",
        module_url=f"{PANEL_JS_URL}?v={integration.version}",
        require_admin=True,
    )
    websocket_api.async_register_command(hass, ws_panel_snapshot)
    websocket_api.async_register_command(hass, ws_telegram_subscribe)
    websocket_api.async_register_command(hass, ws_adopt)
    hass.data[_DATA_PANEL_REGISTERED] = True
