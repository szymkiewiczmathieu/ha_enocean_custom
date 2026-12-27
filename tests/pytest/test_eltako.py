"""Eltako relay and cover through a real Home Assistant start-up."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant, State
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
    mock_restore_cache,
)

import custom_components.enocean_custom as integration
from custom_components.enocean_custom.const import DOMAIN, SIGNAL_RECEIVE_MESSAGE
from custom_components.enocean_custom.eltako_entities import RUN_TIMEOUT_SECONDS
from custom_components.enocean_custom.enocean_library.protocol.constants import PACKET
from custom_components.enocean_custom.enocean_library.protocol.packet import (
    RadioPacket,
)
from custom_components.enocean_custom.schema import UI_DEVICE_SCHEMA
from tests.pytest.test_subentries import SUBENTRY_TYPE_DEVICE, FakeDongle, _load

RELAY, RELAY_SENDER = [1, 2, 3, 4], [0xFF, 0x80, 0, 5]
COVER, COVER_SENDER = [1, 2, 3, 5], [0xFF, 0x80, 0, 6]
SHUTTER = "cover.shutter"


@pytest.fixture
def fake_dongle():
    with patch.object(integration, "EnOceanDongle", FakeDongle):
        yield


def _rows(**cover):
    return [
        UI_DEVICE_SCHEMA(
            {
                "id": RELAY,
                "platform": "switch",
                "name": "Relay",
                "switch_type": "eltako",
                "sender_id": RELAY_SENDER,
            }
        ),
        UI_DEVICE_SCHEMA(
            {
                "id": COVER,
                "platform": "cover",
                "name": "Shutter",
                "cover_type": "eltako",
                "sender_id": COVER_SENDER,
                "time_opens": 20,
                "time_closes": 10,
                **cover,
            }
        ),
    ]


async def _receive(hass, sender, *payload, status=0x30):
    data = [*payload, *sender, status]
    packet = RadioPacket(
        PACKET.RADIO_ERP1, data=data, optional=[1, 255, 255, 255, 255, 60, 0]
    )
    packet.parse()
    async_dispatcher_send(hass, SIGNAL_RECEIVE_MESSAGE, packet)
    await hass.async_block_till_done()


async def _call(hass, domain, service, entity_id, **data):
    await hass.services.async_call(
        domain, service, {"entity_id": entity_id, **data}, blocking=True
    )


def _position(hass):
    return hass.states.get(SHUTTER).attributes.get("current_position")


async def test_start_up_and_reload_transmit_nothing(
    hass: HomeAssistant, fake_dongle
) -> None:
    entry = await _load(hass, _rows())
    assert hass.states.get("switch.relay").state == "unknown"
    assert hass.states.get(SHUTTER).state == "unknown"
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.sent == []


async def test_relay_state_only_follows_the_confirmation(
    hass: HomeAssistant, fake_dongle
) -> None:
    entry = await _load(hass, _rows())
    await _call(hass, "switch", "turn_on", "switch.relay")
    (packet,) = entry.runtime_data.sent
    assert packet.data == [0xA5, 0x01, 0, 0, 0x09, *RELAY_SENDER, 0]
    assert packet.optional == [0x03, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00]
    assert hass.states.get("switch.relay").state == "unknown"
    await _receive(hass, RELAY, 0xF6, 0x70)
    assert hass.states.get("switch.relay").state == "on"
    await _receive(hass, RELAY, 0xF6, 0x50)
    assert hass.states.get("switch.relay").state == "off"


async def test_teach_in_buttons_send_one_frame_each(
    hass: HomeAssistant, fake_dongle
) -> None:
    entry = await _load(hass, _rows())
    registry = er.async_get(hass)
    for target, frame in (
        ("16909060-0", [0xA5, 0xE0, 0x40, 0x0D, 0x80, *RELAY_SENDER, 0]),
        ("16909061-a5-3f-7f-cover", [0xA5, 0xFF, 0xF8, 0x0D, 0x80, *COVER_SENDER, 0]),
    ):
        entry.runtime_data.sent.clear()
        button = registry.async_get_entity_id("button", DOMAIN, f"{target}-teach-in")
        await _call(hass, "button", "press", button)
        assert [packet.data for packet in entry.runtime_data.sent] == [frame]


async def test_cover_position_is_learned_estimated_and_commanded(
    hass: HomeAssistant, fake_dongle
) -> None:
    entry = await _load(hass, _rows())
    sent = entry.runtime_data.sent
    with pytest.raises(ServiceValidationError):
        await _call(hass, "cover", "set_cover_position", SHUTTER, position=50)
    assert sent == []

    # A full closing run: 10 s plus the margin, 110 x 100 ms.
    await _call(hass, "cover", "close_cover", SHUTTER)
    assert sent[-1].data == [0xA5, 0, 110, 0x02, 0x0A, *COVER_SENDER, 0]
    await _receive(hass, COVER, 0xF6, 0x02)
    assert hass.states.get(SHUTTER).state == "closing"
    with pytest.raises(ServiceValidationError):
        await _call(hass, "cover", "set_cover_position", SHUTTER, position=50)
    await _receive(hass, COVER, 0xF6, 0x50)
    state = hass.states.get(SHUTTER)
    assert state.state == "closed"
    assert state.attributes["position_estimated"] is False

    # Half of the 20 s opening time.
    await _call(hass, "cover", "set_cover_position", SHUTTER, position=50)
    assert sent[-1].data == [0xA5, 0, 100, 0x01, 0x0A, *COVER_SENDER, 0]
    await _receive(hass, COVER, 0xF6, 0x01)
    assert _position(hass) == 0, "only the confirmed run time moves the position"
    # The same stop heard twice, once through a repeater, counts once.
    await _receive(hass, COVER, 0xA5, 0, 100, 0x01, 0x0A, status=0x00)
    await _receive(hass, COVER, 0xA5, 0, 100, 0x01, 0x0A, status=0x01)
    state = hass.states.get(SHUTTER)
    assert _position(hass) == 50
    assert state.attributes["position_estimated"] is True
    assert state.attributes["assumed_state"] is True

    await _call(hass, "cover", "stop_cover", SHUTTER)
    assert sent[-1].data == [0xA5, 0, 0, 0, 0x0A, *COVER_SENDER, 0]


async def test_a_run_without_an_end_forgets_the_position(
    hass: HomeAssistant, fake_dongle
) -> None:
    await _load(hass, _rows())
    await _receive(hass, COVER, 0xF6, 0x70)
    assert _position(hass) == 100
    await _receive(hass, COVER, 0xF6, 0x02)
    async_fire_time_changed(
        hass, dt_util.utcnow() + timedelta(seconds=RUN_TIMEOUT_SECONDS + 1)
    )
    await hass.async_block_till_done()
    assert hass.states.get(SHUTTER).state == "unknown"


@pytest.mark.parametrize(("state", "position"), [("open", 40), ("opening", None)])
async def test_restore_trusts_only_a_cover_that_was_still(
    hass: HomeAssistant, fake_dongle, state, position
) -> None:
    mock_restore_cache(hass, [State(SHUTTER, state, {"current_position": 40})])
    entry = await _load(hass, _rows())
    assert _position(hass) == position
    assert entry.runtime_data.sent == []


async def test_tilt_exists_only_with_a_configured_time(
    hass: HomeAssistant, fake_dongle
) -> None:
    entry = await _load(hass, _rows(time_tilts=2))
    await _receive(hass, COVER, 0xF6, 0x50)
    assert hass.states.get(SHUTTER).attributes["current_tilt_position"] == 0
    await _call(hass, "cover", "set_cover_tilt_position", SHUTTER, tilt_position=50)
    assert entry.runtime_data.sent[-1].data == [
        *(0xA5, 0, 10, 0x01, 0x0A),
        *COVER_SENDER,
        0,
    ]


async def test_a_full_transmit_queue_is_reported(
    hass: HomeAssistant, fake_dongle
) -> None:
    entry = await _load(hass, _rows())
    entry.runtime_data.send = lambda *args, **kwargs: False
    with pytest.raises(HomeAssistantError):
        await _call(hass, "switch", "turn_on", "switch.relay")
    assert hass.states.get("switch.relay").state == "unknown"


async def _add_device(hass, entry, name, sender, platform, details):
    flows = hass.config_entries.subentries
    result = await flows.async_init(
        (entry.entry_id, SUBENTRY_TYPE_DEVICE), context={"source": "user"}
    )
    result = await flows.async_configure(
        result["flow_id"], {"name": name, "qr_code": sender, "platform": platform}
    )
    assert result["step_id"] == "details"
    result = await flows.async_configure(result["flow_id"], details)
    await hass.async_block_till_done()
    return result


async def test_devices_are_added_from_the_real_forms(
    hass: HomeAssistant, fake_dongle
) -> None:
    entry = await _load(hass, _rows()[:1])
    details = {
        "channel": 0,
        "cover_type": "eltako",
        "sender_id": "FF:80:00:06",
        "time_opens": 20,
    }
    refused = await _add_device(hass, entry, "Blind", "01:02:03:06", "cover", details)
    assert refused["errors"] == {"time_closes": "invalid_number"}
    added = await _add_device(
        hass, entry, "Blind", "01:02:03:06", "cover", {**details, "time_closes": 20}
    )
    assert added["type"] is FlowResultType.CREATE_ENTRY
    assert hass.states.get("cover.blind").state == "unknown"

    await _add_device(hass, entry, "Leak", "01:02:03:07", "binary_sensor", {})
    subentry = next(s for s in entry.subentries.values() if s.title == "Leak")
    flows = hass.config_entries.subentries
    result = await flows.async_init(
        (entry.entry_id, SUBENTRY_TYPE_DEVICE),
        context={"source": "reconfigure", "subentry_id": subentry.subentry_id},
    )
    result = await flows.async_configure(
        result["flow_id"], {"name": "Leak", "catalog_product": "eltako_fws81"}
    )
    assert result["type"] is FlowResultType.ABORT, result
    await hass.async_block_till_done()
    await _receive(hass, [1, 2, 3, 7], 0xF6, 0x11)
    leak = hass.states.get("binary_sensor.leak")
    assert leak.state == "on"
    assert leak.attributes["device_class"] == "moisture"
    assert entry.runtime_data.sent == []
