"""Measurement rows of metering plugs survive every store rewrite (2.19.0).

The live installation once lost the hand-added ``powersensor`` row of its
NodOn ASP-2-1-01: the row sat in the device subentry only, and the next
options-flow association (which writes ``ui_devices`` and lets the listener
rebuild the subentries from it) dropped it. These tests load the integration
for real (fake serial owner) and prove, through the real flow manager:

* a UTE association of a metering plug writes the switch row *and* its
  sensor row together, into one subentry and the ``ui_devices`` mirror;
* the reconfigure flow's *Enable consumption metering* box adds the row to
  an already-associated plug without touching the switch's identity;
* a mirror that fell behind is healed at start-up;
* associating another device afterwards, through the options flow, keeps the
  sensor row and its entities -- the regression that motivated the release.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from pytest_homeassistant_custom_component.common import MockConfigEntry

import custom_components.enocean_custom as integration
from custom_components.enocean_custom.const import (
    DOMAIN,
    SIGNAL_RECEIVE_MESSAGE,
    SUBENTRY_TYPE_DEVICE,
)
from custom_components.enocean_custom.device_rows import (
    mirror_rows,
    subentries_by_sender,
    subentry_rows,
)
from custom_components.enocean_custom.enocean_library.protocol.constants import (
    PACKET,
    RORG,
)
from custom_components.enocean_custom.enocean_library.protocol.packet import (
    RadioPacket,
    UTETeachInPacket,
)
from custom_components.enocean_custom.enocean_library.utils import combine_hex
from custom_components.enocean_custom.schema import CONF_UI_DEVICES, UI_DEVICE_SCHEMA
from tests.pytest.test_subentries import FakeDongle, _load, _row
from tests.test_ute_commissioning import ute_request

PLUG = [0x05, 0x8F, 0x22, 0x33]
PLUG_INT = combine_hex(PLUG)
OTHER = [0x05, 0x8F, 0x22, 0x34]
THIRD = [0x05, 0x8F, 0x22, 0x35]
PLUG_LABEL = "05:8F:22:33"


def _plug_switch(eep="D2-01-0B", *, channel=0, name="Bedside lamp", sender=PLUG):
    """A switch row exactly as the UTE association flow proves a NodOn plug."""
    return UI_DEVICE_SCHEMA(
        {
            "id": sender,
            "platform": "switch",
            "name": name,
            "channel": channel,
            "switch_type": "default",
            "radio_metadata": {
                "sender_id": sender,
                "eep": eep,
                "eep_source": "radio_declared",
                "evidence": "exact",
                "manufacturer_id": 0x046,
                "support": "supported",
            },
        }
    )


def _plug_meter(switch):
    """The sensor row 2.19.0 derives from a metering plug's switch row."""
    return UI_DEVICE_SCHEMA(
        {
            "id": switch["id"],
            "platform": "sensor",
            "name": switch["name"],
            "channel": switch["channel"],
            "device_class": "powersensor",
            "radio_metadata": dict(switch["radio_metadata"]),
        }
    )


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


def _answering_send(hass: HomeAssistant, entry):
    """Return a dongle ``send`` that confirms transport and answers CMD 0x3."""

    def send(packet, response_callback=None, written_callback=None):
        entry.runtime_data.sent.append(packet)
        if written_callback is not None:
            hass.loop.call_soon_threadsafe(written_callback)
        if response_callback is not None:
            hass.loop.call_soon_threadsafe(response_callback, True)
        if packet.data[0] == RORG.VLD and packet.data[1] & 0x0F == 0x03:
            channel = packet.data[2] & 0x1F
            destination = packet.optional[1:5]
            response = RadioPacket(
                PACKET.RADIO_ERP1,
                data=[RORG.VLD, 0x04, 0x60 | channel, 0x80, *destination, 0],
                optional=[3, *entry.runtime_data.base_id, 0xFF, 0],
            )
            hass.loop.call_soon_threadsafe(
                async_dispatcher_send, hass, SIGNAL_RECEIVE_MESSAGE, response
            )
        return True

    return send


async def _associate_plug(
    hass: HomeAssistant, entry, *, sender, eep_type, channel, name
) -> None:
    """Associate a NodOn plug through the real options flow (UTE request)."""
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
        {
            "name": name,
            "qr_code": ":".join(f"{byte:02X}" for byte in sender),
            "channel": str(channel),
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "ute_discover_confirm"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"ute_ready": True}
    )
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    flow_id = result["flow_id"]
    # The capture-shaped request of the plugs: D4 A0 01 46 00 <type> 01 D2.
    async_dispatcher_send(
        hass,
        SIGNAL_RECEIVE_MESSAGE,
        ute_request(
            sender=sender,
            eep_type=eep_type,
            channels=0x01,
            request_type=UTETeachInPacket.NOT_SPECIFIC,
        ),
    )
    await hass.async_block_till_done()
    for _attempt in range(8):
        result = await hass.config_entries.options.async_configure(flow_id)
        await hass.async_block_till_done()
        if result["type"] is FlowResultType.CREATE_ENTRY:
            break
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


def _plug_entities(hass: HomeAssistant) -> dict[str, er.RegistryEntry | None]:
    registry = er.async_get(hass)

    def lookup(platform, unique_id):
        entity_id = registry.async_get_entity_id(platform, DOMAIN, unique_id)
        return registry.async_get(entity_id) if entity_id else None

    return {
        "switch": lookup("switch", f"{PLUG_INT}-0"),
        "power": lookup("sensor", f"{PLUG_INT}-powersensor"),
        "energy": lookup("sensor", f"{PLUG_INT}-energy"),
        "a5_12_01": lookup("sensor", f"{PLUG_INT}-a5_12_01_energy"),
        "refresh": lookup("button", f"{PLUG_INT}-0-d2-01-refresh"),
    }


def _assert_plug_has_meter(hass: HomeAssistant, entry, switch_before) -> None:
    """Both rows in the subentry and the mirror; the switch identity untouched."""
    subentry = subentries_by_sender(entry)[PLUG_INT]
    rows = subentry_rows(subentry)
    assert [row["platform"] for row in rows] == ["switch", "sensor"]
    assert rows[1]["device_class"] == "powersensor"
    assert rows[1]["name"] == rows[0]["name"]
    assert rows[1]["channel"] == 0
    assert rows[1]["radio_metadata"] == rows[0]["radio_metadata"]
    mirrored = [row for row in entry.options[CONF_UI_DEVICES] if row["id"] == PLUG]
    assert mirrored == rows
    assert mirror_rows(entry) == entry.options[CONF_UI_DEVICES]

    entities = _plug_entities(hass)
    assert entities["switch"] is not None
    assert entities["switch"].entity_id == switch_before.entity_id
    assert entities["switch"].device_id == switch_before.device_id
    assert entities["switch"].config_subentry_id == subentry.subentry_id
    for key in ("power", "energy", "refresh"):
        entity = entities[key]
        assert entity is not None, key
        assert entity.device_id == switch_before.device_id, key
        assert entity.config_subentry_id == subentry.subentry_id, key
        assert entity.disabled_by is None, key
        assert hass.states.get(entity.entity_id) is not None, key
    # The additive A5-12-01 kWh counter exists but stays disabled for a D2 plug.
    assert entities["a5_12_01"] is not None
    assert entities["a5_12_01"].disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(entities["switch"].entity_id) is not None


async def _assert_measurements_reach_the_sensors(hass: HomeAssistant, entry) -> None:
    """cap11: CMD 0x7 ``60 00 00 00 0E`` is 14 W, ``20 00 00 00 0A`` is 10 Wh."""
    entities = _plug_entities(hass)
    for data_bytes, key, expected in (
        ([0x60, 0x00, 0x00, 0x00, 0x0E], "power", "14"),
        ([0x20, 0x00, 0x00, 0x00, 0x0A], "energy", "10"),
    ):
        async_dispatcher_send(
            hass,
            SIGNAL_RECEIVE_MESSAGE,
            RadioPacket(
                PACKET.RADIO_ERP1,
                data=[RORG.VLD, 0x07, *data_bytes, *PLUG, 0],
                optional=[3, *entry.runtime_data.base_id, 0xFF, 0],
            ),
        )
        await hass.async_block_till_done()
        assert hass.states.get(entities[key].entity_id).state == expected, key


async def test_ute_association_of_a_metering_plug_writes_both_rows_together(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    entry = await _load(hass, [_row(OTHER, 0, "Hall")], minor_version=3)
    entry.runtime_data.send = _answering_send(hass, entry)

    await _associate_plug(
        hass, entry, sender=PLUG, eep_type=0x0B, channel=0, name="Bedside lamp"
    )
    switch = _plug_entities(hass)["switch"]
    assert switch is not None
    _assert_plug_has_meter(hass, entry, switch)
    assert subentries_by_sender(entry)[PLUG_INT].title == "Bedside lamp"
    # The Hall relay is untouched by the write.
    assert subentry_rows(subentries_by_sender(entry)[0x058F2234]) == [
        UI_DEVICE_SCHEMA(_row(OTHER, 0, "Hall"))
    ]
    await _assert_measurements_reach_the_sensors(hass, entry)
    # Radio: one UTE response, one CMD 0x3 verification, nothing else.
    assert [packet.data[:2] for packet in entry.runtime_data.sent] == [
        [RORG.UTE, 0x91],
        [RORG.VLD, 0x03],
    ]

    # The regression: associating another device through the options flow
    # rewrites ``ui_devices`` and rebuilds the subentries from it. The meter
    # row and its entities must still be there afterwards.
    entry.runtime_data.sent.clear()
    await _associate_plug(
        hass, entry, sender=THIRD, eep_type=0x0A, channel=1, name="Desk plug"
    )
    _assert_plug_has_meter(hass, entry, switch)
    third = subentry_rows(subentries_by_sender(entry)[combine_hex(THIRD)])
    # A D2-01-0A plug meters nothing: a switch row only, on I/O channel 1.
    assert [(row["platform"], row["channel"]) for row in third] == [("switch", 1)]
    assert len(entry.options[CONF_UI_DEVICES]) == 4
    await _assert_measurements_reach_the_sensors(hass, entry)
    assert setup_calls == [entry.entry_id]


async def test_reconfigure_enables_metering_on_an_already_associated_plug(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    switch_row = _plug_switch("D2-01-0B")
    entry = await _load(hass, [switch_row, _row(OTHER, 0, "Hall")], minor_version=3)
    entry.runtime_data.send = _answering_send(hass, entry)
    subentry = subentries_by_sender(entry)[PLUG_INT]
    before = _plug_entities(hass)
    assert before["switch"] is not None
    assert before["power"] is None and before["energy"] is None

    # The box is offered to the metering plug only.
    hall = subentries_by_sender(entry)[0x058F2234]
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_DEVICE),
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "subentry_id": hall.subentry_id,
        },
    )
    assert "enable_metering" not in {str(key) for key in result["data_schema"].schema}
    hass.config_entries.subentries.async_abort(result["flow_id"])

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_DEVICE),
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "subentry_id": subentry.subentry_id,
        },
    )
    assert result["type"] is FlowResultType.FORM
    keys = {str(key): key for key in result["data_schema"].schema}
    assert "enable_metering" in keys
    assert keys["enable_metering"].default() is False

    # Submitting with the box left unticked changes nothing.
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Bedside lamp", "enable_metering": False}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert subentry_rows(subentry) == [switch_row]
    assert _plug_entities(hass)["power"] is None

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
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()

    _assert_plug_has_meter(hass, entry, before["switch"])
    assert subentry_rows(subentry)[0] == switch_row
    assert subentry_rows(subentry)[1] == _plug_meter(switch_row)
    assert before["refresh"] is not None
    assert _plug_entities(hass)["refresh"].entity_id == before["refresh"].entity_id
    await _assert_measurements_reach_the_sensors(hass, entry)

    # Once the row exists the box is no longer offered.
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_DEVICE),
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "subentry_id": subentry.subentry_id,
        },
    )
    assert "enable_metering" not in {str(key) for key in result["data_schema"].schema}
    hass.config_entries.subentries.async_abort(result["flow_id"])

    # The regression: another device associated through the options flow.
    await _associate_plug(
        hass, entry, sender=THIRD, eep_type=0x0A, channel=1, name="Desk plug"
    )
    _assert_plug_has_meter(hass, entry, before["switch"])
    assert combine_hex(THIRD) in subentries_by_sender(entry)
    # And a plain options-flow-style write (what every guided flow does).
    hass.config_entries.async_update_entry(
        entry,
        options={
            **entry.options,
            CONF_UI_DEVICES: [
                *entry.options[CONF_UI_DEVICES],
                _row([0x05, 0x8F, 0x22, 0x36], 0, "Garage"),
            ],
        },
    )
    await hass.async_block_till_done()
    _assert_plug_has_meter(hass, entry, before["switch"])
    assert hass.states.get("switch.garage") is not None
    assert setup_calls == [entry.entry_id]


async def _reconfigure(hass: HomeAssistant, entry, subentry, user_input):
    """Run the device's reconfigure form once and return its result."""
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_DEVICE),
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "subentry_id": subentry.subentry_id,
        },
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], user_input
    )
    await hass.async_block_till_done()
    return result


async def test_reconfigure_refuses_a_meter_registered_outside_this_entry(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    """A ``-powersensor`` entity of another owner (a YAML platform) blocks the row."""
    switch_row = _plug_switch("D2-01-0B")
    entry = await _load(hass, [switch_row], minor_version=3)
    subentry = subentries_by_sender(entry)[PLUG_INT]
    er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        f"{PLUG_INT}-powersensor",
        suggested_object_id="yaml_power",
    )
    result = await _reconfigure(
        hass, entry, subentry, {"name": "Bedside lamp", "enable_metering": True}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unique_id_exists"}
    hass.config_entries.subentries.async_abort(result["flow_id"])
    await hass.async_block_till_done()
    assert subentry_rows(subentry) == [switch_row]
    assert entry.options[CONF_UI_DEVICES] == [switch_row]
    assert setup_calls == [entry.entry_id]


async def test_reconfigure_reattaches_the_sensors_a_lost_row_left_behind(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    """The production trap, replayed: the row is gone, its entities are not.

    A subentry rebuilt without its measurement row removes the two running
    sensors but keeps their registry entries. Ticking the box must bring the
    row back and re-attach those very entities (same ``entity_id``, same
    registry id), not refuse them as duplicates.
    """
    switch_row = _plug_switch("D2-01-0B")
    meter_row = _plug_meter(switch_row)
    entry = await _load(hass, [switch_row, meter_row], minor_version=3)
    subentry = subentries_by_sender(entry)[PLUG_INT]
    before = _plug_entities(hass)
    assert before["power"] is not None and before["energy"] is not None
    registry = er.async_get(hass)
    registry.async_update_entity(before["power"].entity_id, name="Bedside watts")

    # What the pre-2.19 trap did: an options write whose list lacks the row.
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_UI_DEVICES: [switch_row]}
    )
    await hass.async_block_till_done()
    assert subentry_rows(subentry) == [switch_row]
    orphans = _plug_entities(hass)
    assert orphans["power"] is not None, "the registry entry outlives the row"
    assert orphans["power"].id == before["power"].id
    state = hass.states.get(before["power"].entity_id)
    assert state is None or state.attributes.get("restored") is True

    result = await _reconfigure(
        hass, entry, subentry, {"name": "Bedside lamp", "enable_metering": True}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"

    _assert_plug_has_meter(hass, entry, before["switch"])
    after = _plug_entities(hass)
    for key in ("power", "energy", "a5_12_01"):
        assert after[key].id == before[key].id, key
        assert after[key].entity_id == before[key].entity_id, key
    assert after["power"].name == "Bedside watts", "the custom name survives"
    await _assert_measurements_reach_the_sensors(hass, entry)
    assert setup_calls == [entry.entry_id]


async def test_reconfigure_rename_and_metering_in_one_submit(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    """The new sensor row takes the name typed in the same form."""
    switch_row = _plug_switch("D2-01-0B", name="Old name")
    entry = await _load(hass, [switch_row], minor_version=3)
    subentry = subentries_by_sender(entry)[PLUG_INT]
    switch_before = _plug_entities(hass)["switch"]

    result = await _reconfigure(
        hass, entry, subentry, {"name": "Bedside lamp", "enable_metering": True}
    )
    assert result["type"] is FlowResultType.ABORT
    rows = subentry_rows(subentries_by_sender(entry)[PLUG_INT])
    assert [row["name"] for row in rows] == ["Bedside lamp", "Bedside lamp"]
    assert subentries_by_sender(entry)[PLUG_INT].title == "Bedside lamp"
    _assert_plug_has_meter(hass, entry, switch_before)
    assert _plug_entities(hass)["switch"].unique_id == f"{PLUG_INT}-0"
    assert setup_calls == [entry.entry_id]


async def test_adding_a_device_by_hand_never_adds_a_measurement_row(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    """Only an association brings the sensors; the plain add form does not.

    The *Add device* subentry flow is radio-silent and proves nothing: a
    switch declared as D2-01-0B there stays a single row, and its reconfigure
    form then offers the metering box.
    """
    entry = await _load(hass, [], minor_version=3)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_DEVICE),
        context={"source": config_entries.SOURCE_USER},
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "qr_code": PLUG_LABEL,
            "name": "Typed plug",
            "platform": "switch",
            "manual_eep": "D2-01-0B",
        },
    )
    assert result["type"] is FlowResultType.FORM, result
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"channel": 0, "switch_type": "default"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    await hass.async_block_till_done()
    subentry = subentries_by_sender(entry)[PLUG_INT]
    rows = subentry_rows(subentry)
    assert [row["platform"] for row in rows] == ["switch"]
    assert rows[0]["radio_metadata"]["eep"] == "D2-01-0B"
    assert _plug_entities(hass)["power"] is None

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_DEVICE),
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "subentry_id": subentry.subentry_id,
        },
    )
    assert "enable_metering" in {str(key) for key in result["data_schema"].schema}
    hass.config_entries.subentries.async_abort(result["flow_id"])
    assert entry.runtime_data.sent == [], "no radio at all"
    assert setup_calls == [entry.entry_id]


async def test_a_mirror_that_fell_behind_is_healed_at_start_up(
    hass: HomeAssistant, fake_dongle, setup_calls, caplog: pytest.LogCaptureFixture
) -> None:
    """The live hotfix shape: the meter row in the subentry, not in ``ui_devices``.

    Before 2.19.0 the next options-flow write rebuilt the subentry from the
    stale mirror and the row vanished. Start-up now rewrites the mirror from
    the subentries first, so every later write carries the row along.
    """
    switch_row = _plug_switch("D2-01-0B")
    meter_row = _plug_meter(switch_row)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"device": "/dev/serial/by-id/fake"},
        options={CONF_UI_DEVICES: [switch_row, _row(OTHER, 0, "Hall")]},
        version=1,
        minor_version=3,
        subentries_data=[
            {
                "data": {"rows": [switch_row, meter_row]},
                "subentry_type": SUBENTRY_TYPE_DEVICE,
                "title": "Bedside lamp",
                "unique_id": "058F2233",
                "subentry_id": "01STALEMIRROR00000000000PLUG",
            },
            {
                "data": {"rows": [_row(OTHER, 0, "Hall")]},
                "subentry_type": SUBENTRY_TYPE_DEVICE,
                "title": "Hall",
                "unique_id": "058F2234",
                "subentry_id": "01STALEMIRROR00000000000HALL",
            },
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    entry.runtime_data.send = _answering_send(hass, entry)

    assert "0 row(s) added to a subentry, mirror rewritten" in caplog.text
    # Rows already mirrored keep their place; the missing one is appended.
    assert entry.options[CONF_UI_DEVICES] == [
        switch_row,
        _row(OTHER, 0, "Hall"),
        meter_row,
    ]
    switch = _plug_entities(hass)["switch"]
    assert switch is not None
    _assert_plug_has_meter(hass, entry, switch)

    await _associate_plug(
        hass, entry, sender=THIRD, eep_type=0x0A, channel=1, name="Desk plug"
    )
    _assert_plug_has_meter(hass, entry, switch)
    assert setup_calls == [entry.entry_id]

    # Healing is idempotent: a reload finds the stores equal and says nothing.
    caplog.clear()
    options_before = dict(entry.options)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert "Aligned the device subentries" not in caplog.text
    assert entry.options == options_before
    _assert_plug_has_meter(hass, entry, switch)


async def test_start_up_alignment_never_drops_a_row_of_either_store(
    hass: HomeAssistant, fake_dongle, setup_calls, caplog: pytest.LogCaptureFixture
) -> None:
    """Rows only one store holds end up in both; a conflict keeps the subentry's.

    * the plug's meter row sits in ``ui_devices`` only (a row written by a
      release that knows nothing of subentries): it joins the subentry;
    * the Hall relay has a second output in its subentry only: it joins the
      mirror;
    * the Desk relay is named differently in the two stores: one row, with the
      subentry's name, not two rows of one identity.
    """
    switch_row = _plug_switch("D2-01-0B")
    meter_row = _plug_meter(switch_row)
    hall = UI_DEVICE_SCHEMA(_row(OTHER, 0, "Hall"))
    hall_second = UI_DEVICE_SCHEMA(_row(OTHER, 1, "Hall ceiling"))
    desk_in_subentry = UI_DEVICE_SCHEMA(_row(THIRD, 0, "Desk"))
    desk_in_options = UI_DEVICE_SCHEMA(_row(THIRD, 0, "Desk (old name)"))
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"device": "/dev/serial/by-id/fake"},
        options={CONF_UI_DEVICES: [switch_row, meter_row, hall, desk_in_options]},
        version=1,
        minor_version=3,
        subentries_data=[
            {
                "data": {"rows": [switch_row]},
                "subentry_type": SUBENTRY_TYPE_DEVICE,
                "title": "Bedside lamp",
                "unique_id": "058F2233",
                "subentry_id": "01ALIGNSTORES00000000000PLUG",
            },
            {
                "data": {"rows": [hall, hall_second]},
                "subentry_type": SUBENTRY_TYPE_DEVICE,
                "title": "Hall",
                "unique_id": "058F2234",
                "subentry_id": "01ALIGNSTORES00000000000HALL",
            },
            {
                "data": {"rows": [desk_in_subentry]},
                "subentry_type": SUBENTRY_TYPE_DEVICE,
                "title": "Desk",
                "unique_id": "058F2235",
                "subentry_id": "01ALIGNSTORES00000000000DESK",
            },
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED

    assert "1 row(s) added to a subentry, mirror rewritten" in caplog.text
    by_sender = subentries_by_sender(entry)
    assert subentry_rows(by_sender[PLUG_INT]) == [switch_row, meter_row]
    assert subentry_rows(by_sender[0x058F2234]) == [hall, hall_second]
    assert subentry_rows(by_sender[combine_hex(THIRD)]) == [desk_in_subentry]
    # Equal rows keep their place; the stale Desk row leaves and the rows the
    # mirror lacked are appended in subentry order.
    assert entry.options[CONF_UI_DEVICES] == [
        switch_row,
        meter_row,
        hall,
        hall_second,
        desk_in_subentry,
    ]
    assert mirror_rows(entry) == entry.options[CONF_UI_DEVICES]
    switch = _plug_entities(hass)["switch"]
    _assert_plug_has_meter(hass, entry, switch)
    registry = er.async_get(hass)
    for unique_id in ("93266484-0", "93266484-1", "93266485-0"):
        assert registry.async_get_entity_id("switch", DOMAIN, unique_id), unique_id
    assert hass.states.get("switch.desk") is not None
    assert setup_calls == [entry.entry_id]


async def test_no_metering_plug_and_ubiwizz_relay_get_no_sensor_row(
    hass: HomeAssistant, fake_dongle, setup_calls
) -> None:
    entry = await _load(hass, [], minor_version=3)
    entry.runtime_data.send = _answering_send(hass, entry)
    await _associate_plug(
        hass, entry, sender=PLUG, eep_type=0x0A, channel=1, name="Desk plug"
    )
    rows = subentry_rows(subentries_by_sender(entry)[PLUG_INT])
    assert [(row["platform"], row["channel"]) for row in rows] == [("switch", 1)]
    assert rows[0]["radio_metadata"]["eep"] == "D2-01-0A"
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("switch", DOMAIN, f"{PLUG_INT}-1") is not None
    assert registry.async_get_entity_id(
        "sensor", DOMAIN, f"{PLUG_INT}-powersensor"
    ) is (None)
    device_registry = dr.async_get(hass)
    switch = registry.async_get(
        registry.async_get_entity_id("switch", DOMAIN, f"{PLUG_INT}-1")
    )
    assert device_registry.async_get(switch.device_id).name == "Desk plug"
    assert setup_calls == [entry.entry_id]
