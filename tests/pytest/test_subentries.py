"""Device subentries through the real loader, flow manager and platforms (M9/A1).

Where ``tests/test_subentry_lifecycle.py`` stands the platforms in, this file
lets Home Assistant load the integration for real (dongle replaced by a fake
serial owner): the minor-3 migration runs inside ``async_setup``, the
platforms create entities under their subentry, the *Add device* subentry
flow and a reconfigure run through ``hass.config_entries.subentries``, and
adding or removing a device is proven to leave ``async_setup_entry`` at one
call -- no reload.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from pytest_homeassistant_custom_component.common import MockConfigEntry

import custom_components.enocean_custom as integration
from custom_components.enocean_custom import panel
from custom_components.enocean_custom.const import DOMAIN, SUBENTRY_TYPE_DEVICE
from custom_components.enocean_custom.device_rows import (
    device_subentries,
    device_subentry_id,
    subentries_by_sender,
    subentry_rows,
)
from custom_components.enocean_custom.inbox import PacketObservation
from custom_components.enocean_custom.learn import get_learn_manager
from custom_components.enocean_custom.schema import CONF_UI_DEVICES

SENDER = [0x05, 0x8F, 0x22, 0x33]
OTHER = [0x05, 0x8F, 0x22, 0x34]


class FakeDongle:
    """A serial owner that never opens a port and accepts every command."""

    def __init__(self, hass, serial_path, entry_id=None) -> None:
        self.hass = hass
        self.serial_path = serial_path
        self.entry_id = entry_id
        self.available = True
        self.base_id = [0xFF, 0x87, 0xCA, 0x00]
        self.gateway_info = None
        self.repeater = None
        self.received_radio_packets = 0
        self.last_packet_at = None
        self._inbox = None
        self.sent = []

    def set_inbox(self, inbox):
        self._inbox = inbox

    @property
    def inbox(self):
        return self._inbox

    async def async_setup(self):
        return None

    async def async_unload(self):
        return True

    def send(self, packet, response_callback=None, written_callback=None):
        self.sent.append(packet)
        return True

    def retry_base_id(self):
        return False

    def diagnostics(self):
        return {"base_id_resolved": True}


def _row(sender, channel=0, name="Relay"):
    return {
        "id": sender,
        "platform": "switch",
        "name": name,
        "channel": channel,
        "switch_type": "default",
    }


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


async def _load(hass: HomeAssistant, rows, *, minor_version=2) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"device": "/dev/serial/by-id/fake"},
        options={CONF_UI_DEVICES: rows},
        version=1,
        minor_version=minor_version,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    return entry


async def test_migration_then_setup_puts_every_radio_entity_in_its_subentry(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    rows = [_row(SENDER, 0, "Stairs"), _row(SENDER, 1, "Stairs bottom"), _row(OTHER)]
    entry = await _load(hass, rows, minor_version=2)

    assert entry.minor_version == 3
    subentries = device_subentries(entry)
    assert len(subentries) == 2
    by_sender = subentries_by_sender(entry)
    assert subentry_rows(by_sender[0x058F2233])[0]["name"] == "Stairs"
    assert len(subentry_rows(by_sender[0x058F2233])) == 2
    # The mirror is untouched by the migration.
    assert entry.options[CONF_UI_DEVICES] == rows

    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    entities = er.async_entries_for_config_entry(entity_registry, entry.entry_id)
    switches = [e for e in entities if e.domain == "switch"]
    assert {e.unique_id for e in switches} == {"93266483-0", "93266483-1", "93266484-0"}
    for entity in entities:
        device = device_registry.async_get(entity.device_id)
        sender = next(
            (
                identifier
                for domain, identifier in device.identifiers
                if domain == DOMAIN
            ),
        )
        if sender.startswith("gateway:"):
            assert entity.config_subentry_id is None
            assert device_subentry_id(device, entry.entry_id) is None
        else:
            expected = by_sender[int(sender, 16)].subentry_id
            assert entity.config_subentry_id == expected, entity.entity_id
            assert device_subentry_id(device, entry.entry_id) == expected
    assert hass.states.get("switch.stairs") is not None
    assert setup_calls == [entry.entry_id]


async def test_add_device_subentry_flow_creates_entities_without_a_reload(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    entry = await _load(hass, [_row(SENDER, 0, "Stairs")], minor_version=3)
    assert entry.supported_subentry_types == {
        SUBENTRY_TYPE_DEVICE: {"supports_reconfigure": True}
    }

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_DEVICE),
        context={"source": config_entries.SOURCE_USER},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    # A malformed ID is refused on the form, nothing is created.
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Kitchen", "qr_code": "not-an-id", "platform": "binary_sensor"},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"qr_code": "invalid_qr_code"}

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Kitchen", "qr_code": "05:8F:22:34", "platform": "binary_sensor"},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "details"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"device_class": "door"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    subentry = subentries_by_sender(entry)[0x058F2234]
    assert subentry.title == "Kitchen"
    assert subentry.unique_id == "058F2234"
    rows = subentry_rows(subentry)
    assert len(rows) == 1
    assert rows[0]["platform"] == "binary_sensor"
    assert rows[0]["device_class"] == "door"
    # Mirror: the options flow and a 2.10.x downgrade both see the row.
    assert [row["name"] for row in entry.options[CONF_UI_DEVICES]] == [
        "Stairs",
        "Kitchen",
    ]
    # The entities exist, attached to the subentry, and the entry was never
    # reloaded: async_setup_entry ran exactly once.
    entity_registry = er.async_get(hass)
    door = entity_registry.async_get_entity_id("binary_sensor", DOMAIN, "93266484-door")
    assert door is not None
    assert entity_registry.async_get(door).config_subentry_id == subentry.subentry_id
    assert hass.states.get(door) is not None
    event = entity_registry.async_get_entity_id(
        "event", DOMAIN, "93266484-rocker-event"
    )
    assert event is not None
    assert setup_calls == [entry.entry_id]

    # The same ID a second time is refused as already configured.
    again = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_DEVICE),
        context={"source": config_entries.SOURCE_USER},
    )
    again = await hass.config_entries.subentries.async_configure(
        again["flow_id"],
        {"name": "Twice", "qr_code": "05:8F:22:34", "platform": "binary_sensor"},
    )
    assert again["type"] is FlowResultType.ABORT
    assert again["reason"] == "already_configured"


async def test_reconfigure_renames_the_device_and_recreates_its_entities(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    entry = await _load(hass, [_row(SENDER, 0, "Stairs")], minor_version=3)
    subentry = subentries_by_sender(entry)[0x058F2233]
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    switch_id = entity_registry.async_get_entity_id("switch", DOMAIN, "93266483-0")
    assert switch_id == "switch.stairs"
    device = device_registry.async_get(entity_registry.async_get(switch_id).device_id)
    assert device.name == "Stairs"

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_DEVICE),
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "subentry_id": subentry.subentry_id,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Staircase", "row": "0", "manual_eep": ""}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()

    assert subentry.title == "Staircase"
    assert subentry_rows(subentry)[0]["name"] == "Staircase"
    assert entry.options[CONF_UI_DEVICES][0]["name"] == "Staircase"
    # Same entity, same device: identity is never touched by a rename.
    assert (
        entity_registry.async_get_entity_id("switch", DOMAIN, "93266483-0") == switch_id
    )
    assert entity_registry.async_get(switch_id).device_id == device.id
    assert device_registry.async_get(device.id).name == "Staircase"
    assert hass.states.get(switch_id) is not None
    assert setup_calls == [entry.entry_id]


def _sender_device(hass: HomeAssistant, sender: str) -> dr.DeviceEntry:
    matches = [
        device
        for device in dr.async_get(hass).devices
        if (DOMAIN, sender) in device.identifiers
    ]
    assert len(matches) == 1
    return matches[0]


async def test_adding_a_second_channel_never_renames_the_device(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    """2.18.0 regression: the device keeps the name of its first row.

    Every entity of a sender reported its own row name as the device name,
    so the device took the name of the row registered last: adding
    "Stairs Canal 2" renamed the whole module, and the first channel was then
    shown as "Stairs Canal 2" while the second read "Stairs Canal 2 Canal 2".
    """
    entry = await _load(hass, [_row(SENDER, 0, "Stairs")], minor_version=3)
    entity_registry = er.async_get(hass)
    first = entity_registry.async_get_entity_id("switch", DOMAIN, "93266483-0")
    assert _sender_device(hass, "058F2233").name == "Stairs"
    first_name = hass.states.get(first).attributes["friendly_name"]
    assert first_name == "Stairs"

    hass.config_entries.async_update_entry(
        entry,
        options={
            **entry.options,
            CONF_UI_DEVICES: [
                *entry.options[CONF_UI_DEVICES],
                _row(SENDER, 1, "Stairs Canal 2"),
            ],
        },
    )
    await hass.async_block_till_done()

    second = entity_registry.async_get_entity_id("switch", DOMAIN, "93266483-1")
    assert second is not None
    assert [
        row["name"] for row in subentry_rows(subentries_by_sender(entry)[0x058F2233])
    ] == [
        "Stairs",
        "Stairs Canal 2",
    ]
    device = _sender_device(hass, "058F2233")
    assert device.name == "Stairs"
    # Both channels sit on that one device, and neither name repeats a prefix.
    assert entity_registry.async_get(first).device_id == device.id
    assert entity_registry.async_get(second).device_id == device.id
    assert hass.states.get(first).attributes["friendly_name"] == first_name
    second_name = hass.states.get(second).attributes["friendly_name"]
    assert second_name == "Stairs Canal 2"
    assert "Canal 2 Canal 2" not in second_name
    assert setup_calls == [entry.entry_id]

    # A reload rebuilds every entity: the device name still does not move.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _sender_device(hass, "058F2233").name == "Stairs"
    assert hass.states.get(first).attributes["friendly_name"] == first_name
    assert hass.states.get(second).attributes["friendly_name"] == second_name


async def test_device_name_follows_the_first_stored_row_whatever_its_channel(
    hass: HomeAssistant, fake_dongle
) -> None:
    """A module whose rows were stored channel 1 first is named by that row.

    The live ``Miroir SDB2`` module stores its rows in that order; the
    device name, the subentry title and the entity that carries the device
    name must all agree on that same first row, and stay put across reloads.
    """
    entry = await _load(
        hass,
        [_row(SENDER, 1, "Mirror"), _row(SENDER, 0, "Ceiling"), _row(OTHER, 0, "Hall")],
        minor_version=2,
    )
    subentry = subentries_by_sender(entry)[0x058F2233]
    assert subentry.title == "Mirror"
    for _ in range(2):
        device = _sender_device(hass, "058F2233")
        assert device.name == "Mirror"
        assert _sender_device(hass, "058F2234").name == "Hall"
        assert hass.states.get("switch.mirror").attributes["friendly_name"] == "Mirror"
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()


async def test_removing_a_device_from_its_page_removes_its_subentry_only(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    entry = await _load(
        hass, [_row(SENDER, 0, "Stairs"), _row(OTHER, 0, "Hall")], minor_version=3
    )
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    hall_switch = entity_registry.async_get("switch.hall")
    hall_device = device_registry.async_get(hall_switch.device_id)

    assert await integration.async_remove_config_entry_device(hass, entry, hall_device)
    await hass.async_block_till_done()

    assert device_registry.async_get(hall_device.id) is None
    assert entity_registry.async_get("switch.hall") is None
    assert hass.states.get("switch.hall") is None
    assert list(subentries_by_sender(entry)) == [0x058F2233]
    assert [row["name"] for row in entry.options[CONF_UI_DEVICES]] == ["Stairs"]
    # The other device is untouched and the entry was not reloaded.
    assert hass.states.get("switch.stairs") is not None
    assert setup_calls == [entry.entry_id]


async def test_options_flow_style_write_adds_a_device_without_a_reload(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    entry = await _load(hass, [_row(SENDER, 0, "Stairs")], minor_version=3)
    hass.config_entries.async_update_entry(
        entry,
        options={
            **entry.options,
            CONF_UI_DEVICES: [*entry.options[CONF_UI_DEVICES], _row(OTHER, 0, "Hall")],
        },
    )
    await hass.async_block_till_done()
    assert 0x058F2234 in subentries_by_sender(entry)
    assert hass.states.get("switch.hall") is not None
    hall = er.async_get(hass).async_get("switch.hall")
    assert (
        hall.config_subentry_id == subentries_by_sender(entry)[0x058F2234].subentry_id
    )
    assert setup_calls == [entry.entry_id]
    # Unloading tears everything down cleanly, subentry entities included.
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.NOT_LOADED


async def test_ute_conversion_preserves_real_registry_identity_and_uses_d2(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    """A legacy RPS row keeps its real registry objects through UTE conversion."""
    from custom_components.enocean_custom.const import SIGNAL_RECEIVE_MESSAGE
    from custom_components.enocean_custom.enocean_library.protocol.constants import (
        PACKET,
        RORG,
    )
    from custom_components.enocean_custom.enocean_library.protocol.packet import (
        RadioPacket,
    )
    from tests.test_ute_commissioning import ute_request

    existing = {**_row(SENDER, 0, "Existing relay"), "switch_type": "RPS"}
    entry = await _load(hass, [existing], minor_version=3)
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    entity_id = entity_registry.async_get_entity_id("switch", DOMAIN, "93266483-0")
    assert entity_id == "switch.existing_relay"
    before = entity_registry.async_get(entity_id)
    device = device_registry.async_get(before.device_id)
    area = ar.async_get(hass).async_create("Test area")
    device_registry.async_update_device(device.id, area_id=area.id)
    subentry_id = before.config_subentry_id

    def send(packet, response_callback=None, written_callback=None):
        entry.runtime_data.sent.append(packet)
        if written_callback is not None:
            hass.loop.call_soon_threadsafe(written_callback)
        if response_callback is not None:
            hass.loop.call_soon_threadsafe(response_callback, True)
        if packet.data[0] == RORG.VLD and packet.data[1] & 0x0F == 0x03:
            channel = packet.data[2] & 0x1F
            response = RadioPacket(
                PACKET.RADIO_ERP1,
                data=[RORG.VLD, 0x04, 0x60 | channel, 0x80, *SENDER, 0],
                optional=[3, *entry.runtime_data.base_id, 0xFF, 0],
            )
            hass.loop.call_soon_threadsafe(
                async_dispatcher_send, hass, SIGNAL_RECEIVE_MESSAGE, response
            )
        return True

    entry.runtime_data.send = send
    result = await hass.config_entries.options.async_init(entry.entry_id)
    # 2.20.0: the entry sits one level down in the grouped menu.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "add_device"}
    )
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "ute_discover"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"name": "Ignored replacement", "qr_code": "05:8F:22:33", "channel": "0"},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "ute_discover_convert_confirm"
    assert result["description_placeholders"] == {"name": "Existing relay"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"ute_ready": True}
    )
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    flow_id = result["flow_id"]
    async_dispatcher_send(hass, SIGNAL_RECEIVE_MESSAGE, ute_request(sender=SENDER))
    await hass.async_block_till_done()
    seen_actions = []
    for _attempt in range(8):
        result = await hass.config_entries.options.async_configure(flow_id)
        await hass.async_block_till_done()
        if result["type"] is FlowResultType.SHOW_PROGRESS:
            seen_actions.append((result["step_id"], result["progress_action"]))
        if result["type"] is FlowResultType.CREATE_ENTRY:
            break
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # The real flow manager must have shown the verification screen itself,
    # not stayed on "waiting for the module request" while D2 queries ran.
    assert ("ute_discover_verify", "verifying_ute_association") in seen_actions
    assert ("ute_discover_progress", "waiting_for_ute_request") not in seen_actions

    after = entity_registry.async_get(entity_id)
    assert after.unique_id == before.unique_id == "93266483-0"
    assert after.device_id == before.device_id
    assert after.config_subentry_id == subentry_id
    assert device_registry.async_get(after.device_id).area_id == area.id
    assert entity_registry.async_get("switch.existing_relay_2") is None
    rows = entry.options[CONF_UI_DEVICES]
    assert len(rows) == 1
    assert rows[0]["name"] == "Existing relay"
    assert rows[0]["switch_type"] == "default"
    assert rows[0]["radio_metadata"]["evidence"] == "exact"

    entry.runtime_data.sent.clear()
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": entity_id}, blocking=True
    )
    command = entry.runtime_data.sent[0]
    assert command.data == [
        RORG.VLD,
        0x01,
        0,
        100,
        *entry.runtime_data.base_id,
        0,
    ]
    assert command.optional == [3, *SENDER, 0xFF, 0]
    assert setup_calls == [entry.entry_id]

    # Re-association of that exact UTE row is a separately consented retry.
    # It must preserve the same real registry objects and raw options row.
    exact_rows = entry.options[CONF_UI_DEVICES]
    entry.runtime_data.sent.clear()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    # 2.20.0: the entry sits one level down in the grouped menu.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "add_device"}
    )
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "ute_discover"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"name": "Ignored retry name", "qr_code": "05:8F:22:33", "channel": "0"},
    )
    assert result["step_id"] == "ute_discover_retry_confirm"
    assert result["description_placeholders"] == {"name": "Existing relay"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"ute_ready": False}
    )
    assert result["type"] is FlowResultType.FORM
    assert entry.runtime_data.sent == []
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"ute_ready": True}
    )
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    retry_flow_id = result["flow_id"]
    async_dispatcher_send(hass, SIGNAL_RECEIVE_MESSAGE, ute_request(sender=SENDER))
    await hass.async_block_till_done()
    seen_actions = []
    for _attempt in range(8):
        result = await hass.config_entries.options.async_configure(retry_flow_id)
        await hass.async_block_till_done()
        if result["type"] is FlowResultType.SHOW_PROGRESS:
            seen_actions.append((result["step_id"], result["progress_action"]))
        if result["type"] is FlowResultType.CREATE_ENTRY:
            break
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # The real flow manager must have shown the verification screen itself,
    # not stayed on "waiting for the module request" while D2 queries ran.
    assert ("ute_discover_verify", "verifying_ute_association") in seen_actions
    assert ("ute_discover_progress", "waiting_for_ute_request") not in seen_actions
    retried = entity_registry.async_get(entity_id)
    assert retried.unique_id == before.unique_id
    assert retried.device_id == before.device_id
    assert retried.config_subentry_id == subentry_id
    assert device_registry.async_get(retried.device_id).area_id == area.id
    assert entity_registry.async_get("switch.existing_relay_2") is None
    assert entry.options[CONF_UI_DEVICES] == exact_rows
    assert setup_calls == [entry.entry_id]


async def test_teach_in_buttons_use_the_real_entity_services_on_the_same_device(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    sender_id = [0xFF, 0x87, 0xCA, 0x01]
    rocker_sender_id = [0xFF, 0x87, 0xCA, 0x02]
    rows = [
        {
            "id": SENDER,
            "platform": "light",
            "name": "Dimmer",
            "sender_id": sender_id,
        },
        {
            "id": SENDER,
            "platform": "climate",
            "name": "Panel",
            "id_switch": rocker_sender_id,
            "device_type": "SRC-D08",
            "sensor_entity_id": "sensor.room",
        },
    ]
    entry = await _load(hass, rows, minor_version=3)
    registry = er.async_get(hass)
    light_button = registry.async_get_entity_id("button", DOMAIN, "93266483-teach-in")
    climate_button = registry.async_get_entity_id(
        "button", DOMAIN, "93266483-0-teach-in"
    )
    rocker_button = registry.async_get_entity_id(
        "button", DOMAIN, "93266483-0-teach-in-rocker"
    )
    light = registry.async_get_entity_id("light", DOMAIN, "93266483")
    climate = registry.async_get_entity_id("climate", DOMAIN, "93266483-0")
    assert all((light_button, climate_button, rocker_button, light, climate))
    for button_id, target_id in (
        (light_button, light),
        (climate_button, climate),
        (rocker_button, climate),
    ):
        button_entry = registry.async_get(button_id)
        target_entry = registry.async_get(target_id)
        assert button_entry.device_id == target_entry.device_id
        assert button_entry.config_subentry_id == target_entry.config_subentry_id
        await hass.services.async_call(
            "button", "press", {"entity_id": button_id}, blocking=True
        )

    assert [packet.data for packet in entry.runtime_data.sent] == [
        [0xA5, 0xE0, 0x40, 0x0D, 0x80, *sender_id, 0x00],
        [0xA5, 0x40, 0x30, 0x02, 0x86, *SENDER, 0x00],
        [0xF6, 0x70, *rocker_sender_id, 0x30],
    ]
    assert setup_calls == [entry.entry_id]


async def test_radio_devices_link_to_the_gateway_without_deprecated_via_device(
    hass: HomeAssistant, fake_dongle, setup_calls, caplog: pytest.LogCaptureFixture
) -> None:
    """Every radio device hangs off the gateway via ``via_device_id``.

    HA 2026.10 logs a deprecation (breaking in 2027.8) when ``via_device`` is
    passed to the device registry; the integration must never trigger it.
    """
    rows = [_row(SENDER, 0, "Stairs"), _row(OTHER)]
    entry = await _load(hass, rows, minor_version=2)

    device_registry = dr.async_get(hass)
    devices = dr.async_entries_for_config_entry(device_registry, entry.entry_id)
    gateway = [
        d for d in devices if any(i.startswith("gateway:") for _, i in d.identifiers)
    ]
    assert len(gateway) == 1
    radio = [d for d in devices if d is not gateway[0]]
    assert len(radio) == 2
    for device in radio:
        assert device.via_device_id == gateway[0].id, device.name
    assert "deprecated `via_device`" not in caplog.text


async def test_panel_adoption_prefills_add_device_without_a_learn_window(
    hass: HomeAssistant, fake_dongle
) -> None:
    """Issue #14: Adopt lands on a pre-filled manual form; learning stays free."""
    entry = await _load(hass, [_row(SENDER, 0, "Stairs")], minor_version=3)
    inbox = entry.runtime_data.inbox
    unknown = int.from_bytes(bytes(OTHER), "big")
    inbox.observe(PacketObservation(unknown, 0xF6, -70, 0, None))

    sent: list[dict] = []
    connection = SimpleNamespace(
        user=SimpleNamespace(is_admin=True), send_message=sent.append
    )
    panel.ws_adopt(
        hass,
        connection,
        {"id": 1, "type": panel.PANEL_ADOPT_COMMAND, "sender": "05:8F:22:34"},
    )
    assert sent[-1]["success"] is True
    assert get_learn_manager(hass).is_active is False

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_DEVICE),
        context={"source": config_entries.SOURCE_USER},
    )
    assert result["type"] is FlowResultType.FORM
    defaults = {
        str(key): key.default()
        for key in result["data_schema"].schema
        if callable(key.default)
    }
    assert defaults["qr_code"] == "05:8F:22:34"

    # Radio learning is still available: nothing holds the single learn window.
    options = await hass.config_entries.options.async_init(entry.entry_id)
    # 2.20.0: the entry sits one level down in the grouped menu.
    options = await hass.config_entries.options.async_configure(
        options["flow_id"], {"next_step_id": "add_device"}
    )
    assert options["type"] is FlowResultType.MENU
    learning = await hass.config_entries.options.async_configure(
        options["flow_id"], {"next_step_id": "learn"}
    )
    assert learning["type"] is FlowResultType.SHOW_PROGRESS
    assert learning["progress_action"] == "waiting_for_device"
    hass.config_entries.options.async_abort(options["flow_id"])
    await hass.async_block_till_done()
    assert get_learn_manager(hass).is_active is False

    # Once the device exists the default is gone: it never suggests a duplicate.
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Kitchen", "qr_code": "05:8F:22:34", "platform": "binary_sensor"},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"device_class": "window"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert inbox.pending_adoption() is None
    again = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_DEVICE),
        context={"source": config_entries.SOURCE_USER},
    )
    assert all(
        not callable(key.default)
        for key in again["data_schema"].schema
        if str(key) == "qr_code"
    )
