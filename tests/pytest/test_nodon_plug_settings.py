"""NodOn plug settings and Soft Button through a real Home Assistant start-up."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send

import custom_components.enocean_custom as integration
from custom_components.enocean_custom.const import DOMAIN, SIGNAL_RECEIVE_MESSAGE
from custom_components.enocean_custom.enocean_library.protocol.constants import (
    PACKET,
    RORG,
)
from custom_components.enocean_custom.enocean_library.protocol.packet import (
    RadioPacket,
)
from custom_components.enocean_custom.enocean_library.utils import combine_hex
from custom_components.enocean_custom.schema import UI_DEVICE_SCHEMA
from tests.pytest.test_metering_rows import OTHER, PLUG, THIRD, _plug_switch
from tests.pytest.test_subentries import FakeDongle, _load

ANSWERS = {
    "status_led": "day",
    "default_state": "off",
    "local_control": "enabled",
    "power_failure_detection": "disabled",
    "taught_in_devices": "enabled",
    "confirm_overwrite": True,
}


@pytest.fixture
def fake_dongle():
    with patch.object(integration, "EnOceanDongle", FakeDongle):
        yield


def _soft_button():
    return UI_DEVICE_SCHEMA(
        {
            "id": THIRD,
            "platform": "sensor",
            "name": "Soft Button",
            "device_class": "eep",
            "radio_metadata": {"eep": "D2-03-0A"},
        }
    )


async def test_start_up_and_reload_transmit_nothing(
    hass: HomeAssistant, fake_dongle
) -> None:
    rows = [
        _plug_switch(),
        _plug_switch("D2-01-0A", channel=1, name="Plug 2", sender=OTHER),
        _soft_button(),
    ]
    entry = await _load(hass, rows)
    assert entry.runtime_data.sent == []
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.sent == []


async def test_settings_are_sent_only_by_the_confirmed_form(
    hass: HomeAssistant, fake_dongle
) -> None:
    entry = await _load(hass, [_plug_switch()])
    options = dict(entry.options)

    def send(packet, response_callback=None, written_callback=None):
        entry.runtime_data.sent.append(packet)
        if written_callback is not None:
            hass.loop.call_soon(written_callback)
        if response_callback is not None:
            hass.loop.call_soon(response_callback, True)
        return True

    entry.runtime_data.send = send
    flows = hass.config_entries.options
    result = await flows.async_init(entry.entry_id)
    for step in ("preferences", "plug_settings"):
        result = await flows.async_configure(result["flow_id"], {"next_step_id": step})
    result = await flows.async_configure(
        result["flow_id"], {"device": f"{combine_hex(PLUG):08X}-0"}
    )
    assert result["step_id"] == "plug_settings_form"
    result = await flows.async_configure(
        result["flow_id"], {**ANSWERS, "confirm_overwrite": False}
    )
    assert result["errors"] == {"confirm_overwrite": "plug_overwrite_unconfirmed"}
    assert entry.runtime_data.sent == []

    result = await flows.async_configure(result["flow_id"], ANSWERS)
    assert result["type"] is FlowResultType.ABORT
    # This plug stays silent, so the settings are not reported as applied.
    assert result["reason"] == "plug_settings_unanswered"
    base = entry.runtime_data.base_id
    assert [packet.data for packet in entry.runtime_data.sent] == [
        [0xD2, 0x82, 0x20, 0x00, 0x00, *base, 0x00],
        [0xD2, 0x03, 0x00, *base, 0x00],
    ]
    assert dict(entry.options) == options


async def test_soft_button_creates_battery_and_event(
    hass: HomeAssistant, fake_dongle
) -> None:
    await _load(hass, [_soft_button()])
    registry = er.async_get(hass)
    sender = combine_hex(THIRD)
    event_id = registry.async_get_entity_id(
        "event", DOMAIN, f"{sender}-d2-03-0a-button-event"
    )
    battery_id = registry.async_get_entity_id("sensor", DOMAIN, f"{sender}-eep_batt")
    assert event_id and battery_id
    async_dispatcher_send(
        hass,
        SIGNAL_RECEIVE_MESSAGE,
        RadioPacket(
            PACKET.RADIO_ERP1,
            data=[RORG.VLD, 0x55, 0x03, *THIRD, 0x00],
            optional=[3, 0xFF, 0xFF, 0xFF, 0xFF, 0x40, 0],
        ),
    )
    await hass.async_block_till_done()
    assert hass.states.get(event_id).attributes["event_type"] == "long_press"
    assert float(hass.states.get(battery_id).state) == 85
