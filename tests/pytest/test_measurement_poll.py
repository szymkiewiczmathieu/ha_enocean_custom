"""Opt-in measurement read of metering plugs, end to end (2.19.0).

The integration is loaded for real (fake serial owner) and time is moved with
Home Assistant's own test helper. Wire contract, from a field capture of a
NodOn ASP-2-1-01 (D2-01-0B, I/O channel 0): the plug never reports power or
energy by itself; asked ``D2 06 00`` it answers ``D2 07 20 00 00 00 0A``
(10 Wh), asked ``D2 06 20`` it answers ``D2 07 60 00 00 00 0E`` (14 W).

* option absent or 0: no query is ever transmitted, not at start-up, not as
  time passes, not after a command;
* option N: every N minutes the two measurement queries per metering plug,
  and once three seconds after an ON/OFF command sent to it;
* a measurement row enabled later is read from the next period on, without a
  reload; saving the option reloads the entry; 0 and unloading stop it all.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

import custom_components.enocean_custom as integration
from custom_components.enocean_custom import d2_01
from custom_components.enocean_custom.const import (
    DOMAIN,
    SIGNAL_RECEIVE_MESSAGE,
    SUBENTRY_TYPE_DEVICE,
)
from custom_components.enocean_custom.device_rows import (
    subentries_by_sender,
    subentry_rows,
)
from custom_components.enocean_custom.enocean_library.protocol.constants import (
    PACKET,
    RORG,
)
from custom_components.enocean_custom.enocean_library.protocol.packet import (
    RadioPacket,
)
from custom_components.enocean_custom.schema import CONF_UI_DEVICES
from tests.pytest.test_metering_rows import (
    OTHER,
    PLUG,
    PLUG_INT,
    THIRD,
    _plug_entities,
    _plug_meter,
    _plug_switch,
)
from tests.pytest.test_subentries import FakeDongle, _row

OPTION = "d2_01_measurement_poll_minutes"
ENERGY_QUERY = [0xD2, 0x06, 0x00]
POWER_QUERY = [0xD2, 0x06, 0x20]
SWITCH_ON = [0xD2, 0x01, 0x00, 0x64]
SWITCH_OFF = [0xD2, 0x01, 0x00, 0x00]


@pytest.fixture
def fake_dongle():
    with patch.object(integration, "EnOceanDongle", FakeDongle):
        yield


@pytest.fixture
def setup_calls():
    """Count ``async_setup_entry`` calls: one means no reload happened."""
    calls: list[str] = []
    original = integration.async_setup_entry

    async def counting(hass, entry):
        calls.append(entry.entry_id)
        return await original(hass, entry)

    with patch.object(integration, "async_setup_entry", counting):
        yield calls


@pytest.fixture(autouse=True)
def fast_radio():
    """A silent actuator costs 300 ms per query; the timing is proved elsewhere."""
    with (
        patch.object(d2_01, "RESPONSE_WINDOW_SECONDS", 0.01),
        patch.object(d2_01, "MIN_SPACING_SECONDS", 0.0),
    ):
        yield


def _plug_answers(hass: HomeAssistant, entry) -> None:
    """Make the fake dongle confirm transport and the plug answer its queries."""
    dongle = entry.runtime_data

    def send(packet, response_callback=None, written_callback=None):
        dongle.sent.append(packet)
        if written_callback is not None:
            hass.loop.call_soon_threadsafe(written_callback)
        if response_callback is not None:
            hass.loop.call_soon_threadsafe(response_callback, True)
        data = packet.data
        if data[0] != RORG.VLD or packet.optional[1:5] != PLUG:
            return True
        command = data[1] & 0x0F
        if command == 0x06:
            power = bool(data[2] & 0x20)
            answer = [
                RORG.VLD,
                0x07,
                (0x60 if power else 0x20) | (data[2] & 0x1F),
                0x00,
                0x00,
                0x00,
                0x0E if power else 0x0A,
                *PLUG,
                0x80,
            ]
        elif command == 0x01:
            # CMD 0x4 status after a command: output value 100 % or 0 %.
            answer = [RORG.VLD, 0x04, 0x60, 0xE4 if data[3] else 0x80, *PLUG, 0x00]
        else:
            return True
        hass.loop.call_soon_threadsafe(
            async_dispatcher_send,
            hass,
            SIGNAL_RECEIVE_MESSAGE,
            RadioPacket(
                PACKET.RADIO_ERP1,
                data=answer,
                optional=[3, *dongle.base_id, 0xFF, 0],
            ),
        )
        return True

    dongle.send = send


async def _load(hass: HomeAssistant, rows, **options) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"device": "/dev/serial/by-id/fake"},
        options={CONF_UI_DEVICES: rows, **options},
        version=1,
        minor_version=3,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    _plug_answers(hass, entry)
    return entry


def _household(*, metering=True) -> list[dict]:
    """A metering plug, a plug without metering and a plain relay."""
    plug = _plug_switch("D2-01-0B")
    return [
        plug,
        *([_plug_meter(plug)] if metering else []),
        _plug_switch("D2-01-0A", channel=1, name="Desk plug", sender=THIRD),
        _row(OTHER, 0, "Hall"),
    ]


async def _advance(hass: HomeAssistant, **delta) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(**delta))
    await hass.async_block_till_done(wait_background_tasks=True)


async def _switch_plug(hass: HomeAssistant, service: str) -> None:
    await hass.services.async_call(
        "switch",
        service,
        {"entity_id": _plug_entities(hass)["switch"].entity_id},
        blocking=True,
    )
    await hass.async_block_till_done()


def _frames(entry) -> list[list[int]]:
    return [
        packet.data[: 4 if packet.data[1] == 0x01 else 3]
        for packet in entry.runtime_data.sent
    ]


def _sensor_states(hass: HomeAssistant) -> tuple[str, str]:
    entities = _plug_entities(hass)
    return (
        hass.states.get(entities["power"].entity_id).state,
        hass.states.get(entities["energy"].entity_id).state,
    )


async def test_nothing_is_read_while_the_option_is_off(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    for options in ({}, {OPTION: 0}):
        entry = await _load(hass, _household(), **options)
        assert entry.runtime_data.sent == []
        await _advance(hass, hours=2)
        assert entry.runtime_data.sent == []

        await _switch_plug(hass, "turn_on")
        await _advance(hass, seconds=10)
        await _switch_plug(hass, "turn_off")
        await _advance(hass, hours=2)
        # The two commands, and not one query before, between or after them.
        assert _frames(entry) == [SWITCH_ON, SWITCH_OFF]
        assert _sensor_states(hass) == ("unknown", "unknown")

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()


async def test_every_period_reads_the_metering_plug_into_its_sensors(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    entry = await _load(hass, _household(), **{OPTION: 5})
    # Nothing at start-up, and nothing before the first period is over.
    assert entry.runtime_data.sent == []
    await _advance(hass, minutes=4)
    assert entry.runtime_data.sent == []
    assert _sensor_states(hass) == ("unknown", "unknown")

    await _advance(hass, minutes=5)
    # Energy then power, for the metering plug only: the D2-01-0A plug and
    # the plain relay are never asked, and no status query is sent.
    assert _frames(entry) == [ENERGY_QUERY, POWER_QUERY]
    assert [packet.optional[1:5] for packet in entry.runtime_data.sent] == [PLUG] * 2
    assert _sensor_states(hass) == ("14", "10")

    await _advance(hass, minutes=5)
    assert _frames(entry) == [ENERGY_QUERY, POWER_QUERY] * 2
    assert setup_calls == [entry.entry_id]


async def test_a_command_is_followed_by_one_read_three_seconds_later(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    entry = await _load(hass, _household(), **{OPTION: 60})
    await _switch_plug(hass, "turn_on")
    assert _frames(entry) == [SWITCH_ON]
    assert hass.states.get(_plug_entities(hass)["switch"].entity_id).state == "on"

    await _advance(hass, seconds=2)
    assert _frames(entry) == [SWITCH_ON]
    await _advance(hass, seconds=3)
    assert _frames(entry) == [SWITCH_ON, ENERGY_QUERY, POWER_QUERY]
    assert _sensor_states(hass) == ("14", "10")
    # A single read: nothing more until the period (60 minutes) is over.
    await _advance(hass, minutes=30)
    assert len(entry.runtime_data.sent) == 3

    # The other plug has no metering: its command is followed by nothing.
    desk = er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{0x058F2235}-1")
    assert desk is not None
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": desk}, blocking=True
    )
    await _advance(hass, seconds=10)
    assert _frames(entry)[3:] == [[0xD2, 0x01, 0x01, 0x64]]
    assert setup_calls == [entry.entry_id]


async def test_metering_enabled_later_is_read_without_a_reload(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    entry = await _load(hass, _household(metering=False), **{OPTION: 5})
    await _advance(hass, minutes=5)
    await _switch_plug(hass, "turn_on")
    await _advance(hass, seconds=3)
    # Associated but not metered yet: the command only.
    assert _frames(entry) == [SWITCH_ON]
    switch_before = _plug_entities(hass)["switch"]

    subentry = subentries_by_sender(entry)[PLUG_INT]
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_DEVICE),
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "subentry_id": subentry.subentry_id,
        },
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Bedside lamp", "enable_metering": True}
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()
    rows = subentry_rows(subentries_by_sender(entry)[PLUG_INT])
    assert [row["platform"] for row in rows] == ["switch", "sensor"]
    assert _plug_entities(hass)["switch"].entity_id == switch_before.entity_id
    assert setup_calls == [entry.entry_id]

    entry.runtime_data.sent.clear()
    await _advance(hass, minutes=5)
    assert _frames(entry) == [ENERGY_QUERY, POWER_QUERY]
    assert _sensor_states(hass) == ("14", "10")
    # The rebuilt switch entity is now followed by its read too.
    await _switch_plug(hass, "turn_off")
    await _advance(hass, seconds=3)
    assert _frames(entry)[2:] == [SWITCH_OFF, ENERGY_QUERY, POWER_QUERY]
    assert setup_calls == [entry.entry_id]


async def test_saving_the_period_reloads_and_zero_stops_the_reads(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    entry = await _load(hass, _household())
    rows_before = list(entry.options[CONF_UI_DEVICES])
    unique_ids_before = sorted(
        entity.unique_id
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
    )

    async def save(minutes):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        # 2.20.0: the entry sits one level down in the grouped menu.
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "preferences"}
        )
        assert result["type"] is FlowResultType.MENU
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "actuators"}
        )
        assert result["type"] is FlowResultType.FORM
        defaults = {
            str(key.schema): key.default() for key in result["data_schema"].schema
        }
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                "d2_01_query_on_start": False,
                "d2_01_feedback_check": False,
                OPTION: minutes,
            },
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        _plug_answers(hass, entry)
        return defaults

    assert (await save(5))[OPTION] == 0
    assert entry.options[OPTION] == 5
    assert setup_calls == [entry.entry_id] * 2  # a setting: the entry reloads
    # Saving a setting changes no row and no entity identity.
    assert entry.options[CONF_UI_DEVICES] == rows_before
    assert unique_ids_before == sorted(
        entity.unique_id
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
    )
    assert entry.runtime_data.sent == []
    await _advance(hass, minutes=5)
    assert _frames(entry) == [ENERGY_QUERY, POWER_QUERY]

    assert (await save(0))[OPTION] == 5
    assert entry.options[OPTION] == 0
    assert setup_calls == [entry.entry_id] * 3
    await _switch_plug(hass, "turn_on")
    await _advance(hass, hours=1)
    assert _frames(entry) == [SWITCH_ON]


async def test_unloading_the_entry_stops_the_reads(
    hass: HomeAssistant, fake_dongle
) -> None:
    entry = await _load(hass, _household(), **{OPTION: 1})
    dongle = entry.runtime_data
    await _switch_plug(hass, "turn_on")
    assert _frames(entry) == [SWITCH_ON]

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    # Neither the read armed by the command nor the periodic one survives.
    await _advance(hass, minutes=10)
    assert [packet.data[:4] for packet in dongle.sent] == [SWITCH_ON]


async def test_deleting_the_plug_cancels_the_read_its_command_armed(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    entry = await _load(hass, _household(), **{OPTION: 5})
    await _switch_plug(hass, "turn_on")
    assert _frames(entry) == [SWITCH_ON]

    # The device is deleted from the integration page within the delay: the
    # entry stays loaded, but a plug that is gone is never asked anything.
    subentry = subentries_by_sender(entry)[PLUG_INT]
    hass.config_entries.async_remove_subentry(entry, subentry.subentry_id)
    await hass.async_block_till_done()
    assert PLUG_INT not in subentries_by_sender(entry)
    await _advance(hass, seconds=3)
    assert _frames(entry) == [SWITCH_ON]
    await _advance(hass, minutes=5)
    assert _frames(entry) == [SWITCH_ON]
    assert setup_calls == [entry.entry_id]
