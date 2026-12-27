"""D2-01 actuator queries: status (CMD 0x3) and measurement (CMD 0x6).

Everything here is sourced from the EnOcean Equipment Profiles specification
2.6.7 (May 20, 2017), family D2-01 "Electronic switches and dimmers with
Energy Measurement and Local Control", pages 131-146:

* the capability matrix of TYPEs 0x00..0x14 (pages 131-132) decides which
  profiles report a measurement on query and whether that is energy, power
  or both; nothing is inferred from a product name or from traffic;
* CMD 0x3 "Actuator Status Query" (page 135): two data bytes, the command in
  the low nibble of the first, the I/O channel (0x00..0x1D, 0x1E = all output
  channels, 0x1F = input channel) in the low five bits of the second. "An
  Actuator Status Response message shall be received within a maximum of
  300ms from the time of transmission of this message. In case no such
  response is received within this time frame the action shall be treated as
  completed without result.";
* CMD 0x4 "Actuator Status Response" (pages 135-136): sent by the actuator
  "within a maximum of 50ms from the time of reception" of the query;
  decoded by ``protocol/d2.py``;
* CMD 0x6 "Actuator Measurement Query" (page 137): same two-byte layout with
  the ``qu`` bit (offset 10, 0 = energy, 1 = power) above the channel, and the
  same 300 ms response window; CMD 0x7 (pages 137-138) is decoded by the
  existing power/energy sensors.

CMD 0x2 "Actuator Set Local" (pages 133-134) rewrites every local setting at
once (taught-in devices enable, over current behaviour, local control, dim
timers, day/night, power failure detection, default state) with no "keep"
value, and the family defines no read-back for most of them ("Response Timing:
None"). It is therefore sent only to the TYPEs 0x0A and 0x0B, from one explicit
form in which the operator chooses every setting, and never from an entity, an
automation or at start-up. CMD 0x4 reports only local control and power failure
detection; nothing else is ever presented as read.

CMD 0xB "Set External Interface Settings" (auto-off timer) is not implemented:
the capability table does not give "Auto OFF Timer" to TYPEs 0x0A and 0x0B.
CMD 0x5 "Actuator Set Measurement" (page 136) changes the device's autonomous
reporting with no read-back and is not implemented either.

Radio discipline: a query is transmitted at start-up only when the operator
enabled ``d2_01_query_on_start`` (off by default), when the per-actuator
"Refresh state" button is pressed, during the explicitly consented UTE
association proof, or -- only when the operator set
``d2_01_measurement_poll_minutes`` above 0 (0 by default) -- to read the
measurements of the metering actuators: every that many minutes, and once
about three seconds after an ON/OFF command sent to one of them. Queries are
serialized, one ESP3 command in flight, at least 250 ms apart, at most one per
device and channel per pass, and never retried within a pass. The UTE flow
runs its own separately bounded passes.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_time_interval

from .const import DATA_ENOCEAN, DOMAIN, LOGGER, SIGNAL_RECEIVE_MESSAGE
from .enocean_library.protocol.constants import PACKET, RORG
from .enocean_library.protocol.d2 import parse_d2_01_actuator_status
from .enocean_library.protocol.packet import Packet as ESP3Packet
from .enocean_library.utils import combine_hex
from .entity import build_radio_optional, get_gateway_base_id
from .identity import (
    SENSOR_DEFAULT_DEVICE_CLASS,
    additive_ui_device_entity_identities,
    ui_device_entity_identities,
)
from .nodon import NODON_MANUFACTURER_ID
from .schema import UI_DEVICE_SCHEMA

# Entry option: query every D2-01 actuator once after start-up. Off by default:
# no D2-01 frame is ever transmitted without a user action unless it is set.
# (Other platforms have their own, documented automatic frames: one CMD 0x3
# per D2-05-00 cover after start-up, and the control frames of a climate row.)
CONF_D2_01_QUERY_ON_START: Final = "d2_01_query_on_start"
# Opt-in post-command verification: one command plus at most two resends.
CONF_D2_01_FEEDBACK_CHECK: Final = "d2_01_feedback_check"
# Entry option: read the measurements of every metering D2-01 actuator every
# that many minutes. 0, the default, disables it: neither the periodic read
# nor the read that follows a command is ever transmitted. Metering plugs such
# as the NodOn ASP-2-1-01 never report power or energy on their own; they only
# answer CMD 0x6.
CONF_D2_01_MEASUREMENT_POLL_MINUTES: Final = "d2_01_measurement_poll_minutes"
MEASUREMENT_POLL_MAX_MINUTES: Final = 24 * 60
# When the periodic read is enabled, one single measurement read also follows
# every ON/OFF command sent to a metering actuator, this long after the
# command (restarted by a newer command, so a burst is followed by one read).
# Only the commands this integration sends count: a change made with the
# actuator's own button is picked up by the next periodic read.
# Three seconds is a compromise, not a settling time: the plug reports a
# running average, so the value read then still mixes the load before and
# after the switch. Field capture of an ASP-2-1-01 driving a 14 W lamp
# (2026-12-18): 4 W about 3 s after switching on, 8 W about 3 s after
# switching off, 14 W from the reads taken 19 s and more after switching on.
# The read shows that the consumption changed without waiting for the period;
# the next periodic read brings the settled value.
POST_COMMAND_READ_DELAY_SECONDS: Final = 3.0

DATA_D2_01_RUNNERS: Final = "d2_01_runners"

CMD_SET_LOCAL: Final = 0x02
CMD_STATUS_QUERY: Final = 0x03
CMD_STATUS_RESPONSE: Final = 0x04
CMD_MEASUREMENT_QUERY: Final = 0x06
CMD_MEASUREMENT_RESPONSE: Final = 0x07
CMD_PILOT_WIRE_SET: Final = 0x08
CMD_PILOT_WIRE_QUERY: Final = 0x09
CMD_PILOT_WIRE_RESPONSE: Final = 0x0A
PILOT_WIRE_OPTIONS: Final = (
    "off",
    "comfort",
    "eco",
    "anti_freeze",
    "comfort_1",
    "comfort_2",
)
# CMD 0x6 offset 10 ("qu": 0 = query energy, 1 = query power), EEP 2.6.7 p.137.
MEASUREMENT_QUERY_POWER_BIT: Final = 0x20
IO_CHANNEL_MASK: Final = 0x1F

# EEP 2.6.7 p.135 (CMD 0x3) and p.137 (CMD 0x6): the response "shall be
# received within a maximum of 300ms from the time of transmission".
RESPONSE_WINDOW_SECONDS: Final = 0.300
# Minimum spacing between two transmissions of one pass (duty-cycle courtesy).
MIN_SPACING_SECONDS: Final = 0.250
# Upper bound on the wait for the dongle's ESP3 result of one query; the
# serial worker itself stops the transport after 1 s without a response.
TRANSPORT_TIMEOUT_SECONDS: Final = 2.0
# How long the start-up pass waits for the dongle Base ID before giving up.
BASE_ID_WAIT_SECONDS: Final = 20.0

# EEP 2.6.7, D2-01 capability table, pages 131-132. Each set lists the TYPEs
# whose column carries an "X" on the named row; only the rows this module
# needs are transcribed. Every TYPE 0x00..0x14 supports CMD 0x1/0x3/0x4
# (pages 132-136 define them for the family; the per-type command tables on
# pages 144 and 146 mark 0x3 and 0x4 for 0x0C and 0x0D..0x12).
D2_01_TYPES: Final = frozenset(range(0x15))
ENERGY_MEASUREMENT_TYPES: Final = frozenset(
    {0x00, 0x02, 0x04, 0x05, 0x06, 0x08, 0x09, 0x0B, 0x0C, 0x0E, 0x10}
)
POWER_MEASUREMENT_TYPES: Final = frozenset({0x04, 0x05, 0x08, 0x09, 0x0B, 0x0C, 0x0E})
MEASUREMENT_REPORT_ON_QUERY_TYPES: Final = frozenset(
    {0x00, 0x02, 0x04, 0x05, 0x06, 0x08, 0x09, 0x0B, 0x0C, 0x0E, 0x10}
)
LOCAL_CONTROL_TYPES: Final = D2_01_TYPES - {0x06, 0x07}
POWER_FAILURE_DETECTION_TYPES: Final = frozenset({0x0A, 0x0B})
# TYPEs offered the CMD 0x2 form: the two NodOn ASP plugs. Both support local
# control, taught-in devices, day/night, default state and power failure
# detection; neither dims nor has a configurable over current shut down.
LOCAL_SETTINGS_TYPES: Final = frozenset({0x0A, 0x0B})
# CMD 0x2 offsets 26..27 (DS), EEP 2.6.7 p.134; 0b11 is "Not used".
DEFAULT_STATES: Final[Mapping[str, int]] = {"off": 0, "on": 1, "previous": 2}
OUTPUT_CHANNELS_BY_TYPE: Final[Mapping[int, int]] = {
    **dict.fromkeys(range(0x10), 1),
    0x10: 2,
    0x11: 2,
    0x12: 2,
    0x13: 4,
    0x14: 8,
}


def d2_01_type(eep: Any) -> int | None:
    """Return the TYPE of a D2-01 EEP string, or None for anything else."""
    if not isinstance(eep, str):
        return None
    parts = eep.upper().split("-")
    if len(parts) != 3 or parts[0] != "D2" or parts[1] != "01":
        return None
    try:
        type_ = int(parts[2], 16)
    except ValueError:
        return None
    return type_ if type_ in D2_01_TYPES else None


def supports_status_query(eep: Any) -> bool:
    """Return whether CMD 0x3 applies: every D2-01 TYPE, nothing else."""
    return d2_01_type(eep) is not None


def measurement_queries(eep: Any) -> tuple[bool, bool]:
    """Return ``(energy, power)``: which CMD 0x6 queries the profile answers.

    Both require "Measurement report on query" for the TYPE; energy and power
    follow their own rows of the capability table. A profile not in the table
    (an undeclared row, a non-D2-01 EEP) answers neither.
    """
    type_ = d2_01_type(eep)
    if type_ is None or type_ not in MEASUREMENT_REPORT_ON_QUERY_TYPES:
        return False, False
    return type_ in ENERGY_MEASUREMENT_TYPES, type_ in POWER_MEASUREMENT_TYPES


@dataclass(frozen=True, slots=True)
class D201Target:
    """One actuator channel to query, and which queries it is entitled to."""

    dev_id: tuple[int, ...]
    channel: int
    name: str
    eep: str | None
    query_energy: bool = False
    query_power: bool = False

    @property
    def sender(self) -> int:
        """Return the actuator's identifier as an integer."""
        return combine_hex(list(self.dev_id))


def is_measurement_row(row: Mapping[str, Any]) -> bool:
    """Return whether a row is the power/energy sensor row of its sender.

    That ``sensor`` row with the default ``powersensor`` device class is the
    one that receives D2-01 CMD 0x7 measurement responses (and A5-12-01
    reports); it is the companion of the switch row on the same sender.
    """
    return (
        row.get("platform") == "sensor"
        and row.get("device_class") == SENSOR_DEFAULT_DEVICE_CLASS
    )


def d2_01_targets(rows: Iterable[Mapping[str, Any]]) -> list[D201Target]:
    """Return the D2-01 actuator channels of a group of rows, deduplicated.

    A ``switch`` row with ``switch_type: default`` is driven with D2-01 CMD
    0x1 and is therefore queried with CMD 0x3. Rows emulating a rocker
    (``RPS``, including every Ubiwizz UBID1507C profile row) are not D2
    actuators from this integration's point of view and are never queried.
    Measurement queries additionally require a declared D2-01 TYPE that
    reports on query *and* a power/energy sensor row on the same sender to
    receive the answer; otherwise the answer would reach nothing.
    """
    rows = list(rows)
    metering_senders = {
        combine_hex(row["id"]) for row in rows if is_measurement_row(row)
    }
    targets: list[D201Target] = []
    seen: set[tuple[int, int]] = set()
    for row in rows:
        if row.get("platform") != "switch" or (row.get("switch_type") or "default") != (
            "default"
        ):
            continue
        key = (combine_hex(row["id"]), int(row.get("channel", 0)))
        if key in seen:
            continue
        seen.add(key)
        eep = (row.get("radio_metadata") or {}).get("eep")
        energy, power = measurement_queries(eep)
        metering = key[0] in metering_senders
        targets.append(
            D201Target(
                dev_id=tuple(row["id"]),
                channel=key[1],
                name=str(row.get("name", "")),
                eep=eep if isinstance(eep, str) else None,
                query_energy=energy and metering,
                query_power=power and metering,
            )
        )
    return targets


def d2_01_measurement_targets(rows: Iterable[Mapping[str, Any]]) -> list[D201Target]:
    """Return the actuator channels whose measurements can be read on query.

    These are the targets of ``d2_01_targets`` entitled to at least one CMD
    0x6 query: a declared D2-01 TYPE that reports energy or power on query,
    with a power/energy sensor row on the same sender to receive the answer.
    """
    return [
        target
        for target in d2_01_targets(rows)
        if target.query_energy or target.query_power
    ]


def measurement_poll_minutes(options: Any) -> int:
    """Return the period of the measurement read in minutes, 0 when disabled.

    Only an exact integer within 1..``MEASUREMENT_POLL_MAX_MINUTES`` enables
    the read. A missing key, 0 and anything a hand edit could have left there
    (a boolean, a float, a string, an out-of-range number) all mean disabled:
    the integration never transmits on its own because of a malformed option.
    """
    try:
        value = options.get(CONF_D2_01_MEASUREMENT_POLL_MINUTES)
    except AttributeError:
        return 0
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value if 0 < value <= MEASUREMENT_POLL_MAX_MINUTES else 0


def measurement_companion_rows(
    device: Mapping[str, Any], existing_rows: Iterable[Mapping[str, Any]]
) -> list[dict]:
    """Return the power/energy sensor row a metering actuator needs.

    Empty unless ``device`` is a ``switch`` row driven with directed D2-01
    commands (``switch_type`` default) whose declared D2-01 TYPE reports energy
    or power on query (capability table, EEP 2.6.7 pp. 131-132: D2-01-0B does,
    D2-01-0A and the Ubiwizz D2-01-12 do not) and no ``powersensor`` sensor
    row exists yet for that sender among ``existing_rows``. The companion
    mirrors the switch row's identity -- same sender, channel, name and radio
    metadata -- so its two sensors (``{sender}-powersensor`` and
    ``{sender}-energy``) join the same device.

    The caller decides when the row is wanted (an association that just
    succeeded, or the operator ticking the box in the device's reconfigure
    form) and persists it next to the switch row through the path it uses for
    every row; the update listener then keeps ``ui_devices`` and the device
    subentry equal.
    """
    if (
        device.get("platform") != "switch"
        or (device.get("switch_type") or "default") != "default"
        or not isinstance(device.get("id"), list)
    ):
        return []
    metadata = device.get("radio_metadata") or {}
    energy, power = measurement_queries(metadata.get("eep"))
    if not (energy or power):
        return []
    sender = combine_hex(device["id"])
    for row in existing_rows:
        if (
            is_measurement_row(row)
            and isinstance(row.get("id"), list)
            and combine_hex(row["id"]) == sender
        ):
            return []
    return [
        UI_DEVICE_SCHEMA(
            {
                "id": list(device["id"]),
                "platform": "sensor",
                "name": device["name"],
                "channel": device.get("channel", 0),
                "device_class": SENSOR_DEFAULT_DEVICE_CLASS,
                "radio_metadata": dict(metadata),
            }
        )
    ]


def measurement_row_collides(
    row: Mapping[str, Any],
    other_rows: Iterable[Mapping[str, Any]],
    registry: Any,
    entry_id: str,
) -> bool:
    """Return whether a measurement row cannot be added next to its switch.

    An entity another row already creates is a collision, and so is one
    registered outside this config entry (a YAML platform). An entity this
    entry registered and that no row creates any more is not: it is what an
    earlier measurement row of the same sender left behind (its identities
    start with the sender), and the new row re-attaches it with its
    ``entity_id``, name and history instead of leaving it orphaned.
    """
    claimed = {
        identity
        for existing in other_rows
        for identity in (
            *ui_device_entity_identities(existing),
            *additive_ui_device_entity_identities(existing),
        )
    }
    for platform, unique_id in (
        *ui_device_entity_identities(row),
        *additive_ui_device_entity_identities(row),
    ):
        if (platform, unique_id) in claimed:
            return True
        entity_id = registry.async_get_entity_id(platform, DOMAIN, unique_id)
        if entity_id is None:
            continue
        registered = registry.async_get(entity_id)
        if registered is None or registered.config_entry_id != entry_id:
            return True
    return False


def build_ubiwizz_repeater_command(
    sender_id: list[int], destination: list[int], level: int
) -> ESP3Packet:
    """Return the directed Ubiwizz MSC repeater write from the Jeedom reference.

    ``jeedom/plugin-openenocean``'s ``repeater()`` function encodes D2-01
    actuator repeater writes as ``D1 00 46 08 mode level <sender> 00``:
    manufacturer ``0x046`` is Ubiwizz, ``mode`` is zero only for off, and the
    level is 0, 1 or 2. The ERP1 optional data addresses the module itself.
    ESP3 acceptance is only transport evidence; no repeater read-back exists.
    """
    if isinstance(level, bool) or not isinstance(level, int):
        raise TypeError("Ubiwizz repeater level must be an integer")
    if level not in (0, 1, 2):
        raise ValueError("Ubiwizz repeater level must be 0, 1 or 2")
    return ESP3Packet(
        PACKET.RADIO_ERP1,
        data=[
            RORG.MSC,
            0x00,
            0x46,
            0x08,
            0x00 if level == 0 else 0x01,
            level,
            *sender_id,
            0x00,
        ],
        optional=build_radio_optional(destination),
    )


def build_status_query(
    sender_id: list[int], destination: list[int], channel: int
) -> ESP3Packet:
    """Return the ERP1 frame of a CMD 0x3 Actuator Status Query (EEP 2.6.7 p.135)."""
    return ESP3Packet(
        PACKET.RADIO_ERP1,
        data=[RORG.VLD, CMD_STATUS_QUERY, channel & IO_CHANNEL_MASK, *sender_id, 0x00],
        optional=build_radio_optional(destination),
    )


@dataclass(frozen=True, slots=True)
class D201LocalSettings:
    """Every CMD 0x2 setting a D2-01-0A/0B plug supports; none has a default."""

    taught_in_devices: bool
    local_control: bool
    night_indication: bool
    power_failure_detection: bool
    default_state: str


def supports_local_settings(eep: Any) -> bool:
    """Return whether the CMD 0x2 form applies to a declared profile."""
    return d2_01_type(eep) in LOCAL_SETTINGS_TYPES


def local_settings_targets(rows: Iterable[Mapping[str, Any]]) -> list[D201Target]:
    """Return the configured plugs CMD 0x2 may be sent to.

    The declared TYPE must be 0x0A or 0x0B, and a manufacturer captured by
    radio or label must not contradict NodOn (``0x046``).
    """
    rows = list(rows)
    contradicted = {
        combine_hex(row["id"])
        for row in rows
        if (row.get("radio_metadata") or {}).get("manufacturer_id")
        not in (None, NODON_MANUFACTURER_ID)
    }
    return [
        target
        for target in d2_01_targets(rows)
        if supports_local_settings(target.eep) and target.sender not in contradicted
    ]


def build_set_local(
    sender_id: list[int],
    destination: list[int],
    channel: int,
    settings: D201LocalSettings,
) -> ESP3Packet:
    """Return the CMD 0x2 Actuator Set Local frame (EEP 2.6.7 pp.133-134).

    Over current (OC, RO) and the three dim timers stay 0: "static off", "not
    active" and "not used". The two supported TYPEs have none of them.
    """
    flags = (
        settings.taught_in_devices,
        settings.local_control,
        settings.night_indication,
        settings.power_failure_detection,
    )
    if any(type(flag) is not bool for flag in flags):
        raise TypeError("local settings flags must be booleans")
    if settings.default_state not in DEFAULT_STATES:
        raise ValueError("default state must be off, on or previous")
    if type(channel) is not int or not 0 <= channel <= 0x1D:
        raise ValueError("local settings need one output channel (0..29)")
    return ESP3Packet(
        PACKET.RADIO_ERP1,
        data=[
            RORG.VLD,
            (0x80 if settings.taught_in_devices else 0x00) | CMD_SET_LOCAL,
            (0x20 if settings.local_control else 0x00) | channel,
            0x00,
            (0x80 if settings.night_indication else 0x00)
            | (0x40 if settings.power_failure_detection else 0x00)
            | (DEFAULT_STATES[settings.default_state] << 4),
            *sender_id,
            0x00,
        ],
        optional=build_radio_optional(destination),
    )


def build_measurement_query(
    sender_id: list[int], destination: list[int], channel: int, *, power: bool
) -> ESP3Packet:
    """Return the ERP1 frame of a CMD 0x6 Actuator Measurement Query (p.137)."""
    qu = MEASUREMENT_QUERY_POWER_BIT if power else 0x00
    return ESP3Packet(
        PACKET.RADIO_ERP1,
        data=[
            RORG.VLD,
            CMD_MEASUREMENT_QUERY,
            qu | (channel & IO_CHANNEL_MASK),
            *sender_id,
            0x00,
        ],
        optional=build_radio_optional(destination),
    )


def build_pilot_wire_set(
    sender_id: list[int], destination: list[int], mode: int
) -> ESP3Packet:
    """Return CMD 0x8 for PM 0..5; reject anything else before queueing.

    The 2.15 acceptance vectors and D2-01-0C product protocol use the second
    payload byte directly (Eco = ``08 02``). No CMD 0x2 or CMD 0x5 is involved.
    """
    if isinstance(mode, bool) or not isinstance(mode, int):
        raise TypeError("pilot-wire mode must be an integer")
    if not 0 <= mode < len(PILOT_WIRE_OPTIONS):
        raise ValueError("pilot-wire mode must be between 0 and 5")
    return ESP3Packet(
        PACKET.RADIO_ERP1,
        data=[RORG.VLD, CMD_PILOT_WIRE_SET, mode, *sender_id, 0x00],
        optional=build_radio_optional(destination),
    )


def build_pilot_wire_query(sender_id: list[int], destination: list[int]) -> ESP3Packet:
    """Return the CMD 0x9 Pilot Wire Mode Query (EEP 2.6.8 p.141)."""
    return ESP3Packet(
        PACKET.RADIO_ERP1,
        data=[RORG.VLD, CMD_PILOT_WIRE_QUERY, *sender_id, 0x00],
        optional=build_radio_optional(destination),
    )


def decode_pilot_wire_mode(packet: Any) -> str | None:
    """Decode a valid CMD 0xA response; PM 6/7 and other commands are ignored."""
    data = getattr(packet, "data", packet)
    if not isinstance(data, (list, tuple)) or len(data) < 3 or data[0] != RORG.VLD:
        return None
    if data[1] & 0x0F != CMD_PILOT_WIRE_RESPONSE:
        return None
    mode = data[2] & 0x07
    return PILOT_WIRE_OPTIONS[mode] if mode < len(PILOT_WIRE_OPTIONS) else None


def is_matching_response(packet: Any, target: D201Target, command: int) -> bool:
    """Return whether a radio packet answers a query of ``command`` for the target."""
    if getattr(packet, "sender_int", None) != target.sender:
        return False
    data = getattr(packet, "data", None)
    if not isinstance(data, (list, tuple)) or len(data) < 3 or data[0] != RORG.VLD:
        return False
    if command == CMD_STATUS_QUERY:
        status = parse_d2_01_actuator_status(list(data))
        return status is not None and status.channel == target.channel
    if command == CMD_MEASUREMENT_QUERY:
        # CMD 0x7, EEP 2.6.7 pp.137-138: command in the low nibble of the
        # first data byte, I/O channel in the low five bits of the second.
        return (
            data[1] & 0x0F == CMD_MEASUREMENT_RESPONSE
            and data[2] & IO_CHANNEL_MASK == target.channel
        )
    if command == CMD_PILOT_WIRE_QUERY:
        return decode_pilot_wire_mode(packet) is not None
    return False


@dataclass(slots=True)
class D201QueryReport:
    """What one pass did, for logs and diagnostics; never identifiers."""

    sent: int = 0
    answered: int = 0
    unanswered: int = 0
    rejected: int = 0
    skipped_no_base_id: int = 0
    outcomes: list[str] = field(default_factory=list)


class D201QueryRunner:
    """Serialize D2-01 queries for one config entry.

    One pass is a list of targets; for each, a status query and, where the
    profile and the configured sensors justify it, an energy and/or a power
    measurement query. A measurement read (``status=False``) leaves the status
    query out and transmits the measurement queries only. Every transmission
    waits for the dongle's ESP3 result, then for the actuator's answer up to
    the specification's 300 ms window counted from the physical write, and
    keeps at least 250 ms between two writes. Nothing is retried; a pass runs
    once.
    """

    def __init__(self, hass: HomeAssistant, gateway: Any) -> None:
        """Bind to the dongle of one entry."""
        self.hass = hass
        self.gateway = gateway
        self._lock = asyncio.Lock()
        self._last_write_at: float | None = None

    async def async_run(
        self, targets: Iterable[D201Target], *, reason: str, status: bool = True
    ) -> D201QueryReport:
        """Run one pass over the targets, one query at a time.

        ``status=False`` is a measurement read: the CMD 0x3 status query is
        left out, and a target entitled to no measurement query is skipped
        without a transmission.
        """
        report = D201QueryReport()
        async with self._lock:
            for target in targets:
                if not (status or target.query_energy or target.query_power):
                    continue
                sender_id = get_gateway_base_id(self.gateway)
                if sender_id is None:
                    report.skipped_no_base_id += 1
                    report.outcomes.append("no_base_id")
                    continue
                destination = list(target.dev_id)
                commands = []
                if status:
                    commands.append(
                        (
                            CMD_STATUS_QUERY,
                            build_status_query(sender_id, destination, target.channel),
                        )
                    )
                if target.query_energy:
                    commands.append(
                        (
                            CMD_MEASUREMENT_QUERY,
                            build_measurement_query(
                                sender_id, destination, target.channel, power=False
                            ),
                        )
                    )
                if target.query_power:
                    commands.append(
                        (
                            CMD_MEASUREMENT_QUERY,
                            build_measurement_query(
                                sender_id, destination, target.channel, power=True
                            ),
                        )
                    )
                for command, packet in commands:
                    outcome = await self._async_send_and_wait(target, command, packet)
                    report.outcomes.append(outcome)
                    if outcome == "rejected":
                        report.rejected += 1
                        continue
                    report.sent += 1
                    if outcome == "answered":
                        report.answered += 1
                    else:
                        report.unanswered += 1
        LOGGER.debug(
            "D2-01 %s pass: %d sent, %d answered, %d unanswered, %d rejected, "
            "%d skipped (Base ID)",
            reason,
            report.sent,
            report.answered,
            report.unanswered,
            report.rejected,
            report.skipped_no_base_id,
        )
        return report

    async def async_ubiwizz_repeater_set(self, target: D201Target, level: int) -> str:
        """Send exactly one explicit MSC write and report only ESP3 acceptance.

        The shared runner lock serializes this write with D2 queries and pilot-
        wire commands. ``expect_response=False`` is deliberate: an ESP3 OK says
        the dongle accepted the frame, not that the module changed its repeater.
        """
        async with self._lock:
            sender_id = get_gateway_base_id(self.gateway)
            if sender_id is None:
                return "no_base_id"
            packet = build_ubiwizz_repeater_command(
                sender_id, list(target.dev_id), level
            )
            outcome = await self._async_send_and_wait(
                target,
                RORG.MSC,
                packet,
                expect_response=False,
            )
        if outcome == "answered":
            LOGGER.info(
                "Ubiwizz repeater level %d command for %s accepted by the dongle; "
                "module activation requires hop/RSSI field verification",
                level,
                target.name,
            )
            return "accepted"
        return outcome

    async def async_set_local(
        self, target: D201Target, settings: D201LocalSettings
    ) -> str:
        """Send one CMD 0x2, then one CMD 0x3, on an explicit form submission.

        Returns ``no_base_id``, ``rejected``, ``unanswered``, ``mismatch`` or
        ``reported``. CMD 0x4 carries only local control and power failure
        detection: ``reported`` means those two match the request, and says
        nothing about the other settings. Nothing is retried.
        """
        if not supports_local_settings(target.eep):
            raise ValueError("CMD 0x2 is limited to D2-01-0A and D2-01-0B")
        statuses: list[Any] = []

        @callback
        def _status_received(packet: Any) -> None:
            if is_matching_response(packet, target, CMD_STATUS_QUERY):
                statuses.append(parse_d2_01_actuator_status(list(packet.data)))

        async with self._lock:
            sender_id = get_gateway_base_id(self.gateway)
            if sender_id is None:
                return "no_base_id"
            destination = list(target.dev_id)
            outcome = await self._async_send_and_wait(
                target,
                CMD_SET_LOCAL,
                build_set_local(sender_id, destination, target.channel, settings),
                expect_response=False,
            )
            if outcome != "answered":
                return outcome
            unsubscribe = async_dispatcher_connect(
                self.hass, SIGNAL_RECEIVE_MESSAGE, _status_received
            )
            try:
                outcome = await self._async_send_and_wait(
                    target,
                    CMD_STATUS_QUERY,
                    build_status_query(sender_id, destination, target.channel),
                )
            finally:
                unsubscribe()
        if outcome != "answered" or not statuses:
            # The write left the dongle; only the read-back is missing.
            return "unanswered"
        status = statuses[-1]
        if (
            status.local_control_enabled is settings.local_control
            and status.power_failure_detection_enabled
            is settings.power_failure_detection
        ):
            return "reported"
        return "mismatch"

    async def async_pilot_wire_set(self, target: D201Target, mode: int) -> str:
        """Run exactly CMD 0x8 → ESP3 result → CMD 0x9 → CMD 0xA.

        This coroutine is called only by the pilot-wire select's explicit user
        action. It never configures autonomous reporting and never retries.
        """
        if isinstance(mode, bool) or not isinstance(mode, int):
            raise TypeError("pilot-wire mode must be an integer")
        if not 0 <= mode < len(PILOT_WIRE_OPTIONS):
            raise ValueError("pilot-wire mode must be between 0 and 5")
        async with self._lock:
            sender_id = get_gateway_base_id(self.gateway)
            if sender_id is None:
                return "no_base_id"
            destination = list(target.dev_id)
            outcome = await self._async_send_and_wait(
                target,
                CMD_PILOT_WIRE_SET,
                build_pilot_wire_set(sender_id, destination, mode),
                expect_response=False,
            )
            if outcome != "answered":
                return outcome
            return await self._async_send_and_wait(
                target,
                CMD_PILOT_WIRE_QUERY,
                build_pilot_wire_query(sender_id, destination),
            )

    async def _async_send_and_wait(
        self,
        target: D201Target,
        command: int,
        packet: ESP3Packet,
        *,
        expect_response: bool = True,
    ) -> str:
        """Transmit one query and wait for its answer within the EEP window."""
        loop = asyncio.get_running_loop()
        await self._async_respect_spacing(loop)
        accepted: asyncio.Future[bool] = loop.create_future()
        written: asyncio.Future[float] = loop.create_future()
        answered = asyncio.Event()

        @callback
        def _esp3_result(ok: bool) -> None:
            if not accepted.done():
                accepted.set_result(bool(ok))

        @callback
        def _written() -> None:
            if not written.done():
                written.set_result(loop.time())

        @callback
        def _radio_received(received: Any) -> None:
            if is_matching_response(received, target, command):
                answered.set()

        unsubscribe = async_dispatcher_connect(
            self.hass, SIGNAL_RECEIVE_MESSAGE, _radio_received
        )
        try:
            queued = self.gateway.send(
                packet, response_callback=_esp3_result, written_callback=_written
            )
            if not queued:
                return "rejected"
            try:
                ok = await asyncio.wait_for(accepted, TRANSPORT_TIMEOUT_SECONDS)
            except TimeoutError:
                ok = False
            self._last_write_at = written.result() if written.done() else loop.time()
            if not ok:
                return "rejected"
            if not expect_response:
                return "answered"
            # The 300 ms window runs from the physical write (EEP 2.6.7
            # p.135/p.137 "from the time of transmission").
            deadline = self._last_write_at + RESPONSE_WINDOW_SECONDS
            remaining = deadline - loop.time()
            if remaining > 0 and not answered.is_set():
                try:
                    await asyncio.wait_for(answered.wait(), remaining)
                except TimeoutError:
                    pass
            return "answered" if answered.is_set() else "unanswered"
        finally:
            unsubscribe()

    async def _async_respect_spacing(self, loop: asyncio.AbstractEventLoop) -> None:
        if self._last_write_at is None:
            return
        wait = self._last_write_at + MIN_SPACING_SECONDS - loop.time()
        if wait > 0:
            await asyncio.sleep(wait)


def get_d2_01_runner(
    hass: HomeAssistant, entry_id: str, gateway: Any
) -> D201QueryRunner:
    """Return the runner of one entry, creating it on first use."""
    data = hass.data.setdefault(DATA_ENOCEAN, {})
    runners = data.setdefault(DATA_D2_01_RUNNERS, {})
    runner = runners.get(entry_id)
    if runner is None or runner.gateway is not gateway:
        runner = D201QueryRunner(hass, gateway)
        runners[entry_id] = runner
    return runner


def drop_d2_01_runner(hass: HomeAssistant, entry_id: str) -> None:
    """Forget the runner of an entry being unloaded."""
    runners = hass.data.get(DATA_ENOCEAN, {}).get(DATA_D2_01_RUNNERS, {})
    runners.pop(entry_id, None)


async def async_startup_pass(
    hass: HomeAssistant, gateway: Any, entry_id: str, targets: list[D201Target]
) -> D201QueryReport | None:
    """Query every target once after start-up, when the operator enabled it.

    Waits (bounded) for the dongle's Base ID, which the start-up
    ``CO_RD_IDBASE`` read provides shortly after the worker starts; without
    it no D2 frame can be addressed and the pass is skipped with a log line.
    """
    if not targets:
        return None
    deadline = time.monotonic() + BASE_ID_WAIT_SECONDS
    while get_gateway_base_id(gateway) is None:
        if time.monotonic() >= deadline:
            LOGGER.warning(
                "D2-01 start-up state query skipped: the dongle Base ID was not "
                "resolved within %d s",
                int(BASE_ID_WAIT_SECONDS),
            )
            return None
        await asyncio.sleep(0.5)
    runner = get_d2_01_runner(hass, entry_id, gateway)
    report = await runner.async_run(targets, reason="start-up")
    LOGGER.info(
        "D2-01 start-up state query: %d actuator channel(s), %d query(ies) sent, "
        "%d answered",
        len(targets),
        report.sent,
        report.answered,
    )
    return report


@callback
def async_start_measurement_poll(
    hass: HomeAssistant,
    entry: Any,
    gateway: Any,
    rows: Callable[[], Iterable[Mapping[str, Any]]],
) -> CALLBACK_TYPE | None:
    """Start the opt-in periodic measurement read of one entry.

    Returns None, and schedules nothing, unless the operator set
    ``d2_01_measurement_poll_minutes`` above 0. Otherwise every period one
    pass reads the measurements of every metering actuator channel: one CMD
    0x6 per measurement the profile reports on query (energy, power), no
    status query, through the entry's runner -- so the queries are serialized
    with every other D2-01 query, at least 250 ms apart, and never retried.
    The first pass runs one period after start-up, not at start-up.

    ``rows`` is called at every period: adding or removing a device does not
    reload the entry, and the read must follow the rows as they are then. A
    period that comes while the previous pass is still running, or while the
    dongle is unavailable, is skipped rather than queued. The returned
    callback stops the timer and cancels a pass in progress.
    """
    minutes = measurement_poll_minutes(entry.options)
    if not minutes:
        return None
    running: asyncio.Task[Any] | None = None

    async def _async_pass(targets: list[D201Target]) -> None:
        runner = get_d2_01_runner(hass, entry.entry_id, gateway)
        await runner.async_run(targets, reason="periodic measurement", status=False)

    @callback
    def _async_period_elapsed(_now: datetime) -> None:
        nonlocal running
        if running is not None and not running.done():
            LOGGER.debug(
                "D2-01 periodic measurement read skipped: the previous pass is "
                "still running"
            )
            return
        if not getattr(gateway, "available", False):
            LOGGER.debug(
                "D2-01 periodic measurement read skipped: the dongle is unavailable"
            )
            return
        targets = d2_01_measurement_targets(rows())
        if not targets:
            return
        running = entry.async_create_background_task(
            hass, _async_pass(targets), "EnOcean D2-01 periodic measurement read"
        )

    unsubscribe = async_track_time_interval(
        hass, _async_period_elapsed, timedelta(minutes=minutes)
    )

    @callback
    def _async_stop() -> None:
        unsubscribe()
        if running is not None and not running.done():
            running.cancel()

    LOGGER.info(
        "D2-01 periodic measurement read enabled: every %d min for the metering "
        "actuators, plus one read %g s after each ON/OFF command sent to them",
        minutes,
        POST_COMMAND_READ_DELAY_SECONDS,
    )
    return _async_stop
