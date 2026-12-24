"""The listening step of Configure -> Add a device, through the real flow manager.

Home Assistant runs a progress step again whenever the flow is read while the
progress screen is up (the REST ``GET`` of a flow does exactly that). The
frontend of Home Assistant 2026.12 reads the flow right after showing a
progress step; up to 2.19.0 the listening step took any second run for an
expired window, so the dialog ended at once with "Invalid flow specified".

When the window does close without a capture, 2.20.0 shows what the dongle
heard meanwhile and offers what to do next, instead of a one-line abort.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.dispatcher import async_dispatcher_send

import custom_components.enocean_custom as integration
from custom_components.enocean_custom.const import SIGNAL_RECEIVE_MESSAGE
from custom_components.enocean_custom.inbox import PacketObservation
from custom_components.enocean_custom.learn import get_learn_manager
from tests.pytest.test_subentries import OTHER, SENDER, FakeDongle, _load, _row


@pytest.fixture
def fake_dongle():
    with patch.object(integration, "EnOceanDongle", FakeDongle):
        yield


async def _open_listening(hass: HomeAssistant, entry) -> dict:
    """Open Configure and walk to the listening screen like a user."""
    options = hass.config_entries.options
    result = await options.async_init(entry.entry_id)
    for choice in ("add_device", "learn"):
        result = await options.async_configure(
            result["flow_id"], {"next_step_id": choice}
        )
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    assert result["progress_action"] == "waiting_for_device"
    return result


async def test_reading_the_flow_while_listening_keeps_listening(
    hass: HomeAssistant, fake_dongle
) -> None:
    entry = await _load(hass, [_row(SENDER, 0, "Stairs")], minor_version=3)
    listening = await _open_listening(hass, entry)
    manager = get_learn_manager(hass)
    assert manager.is_active
    window = manager.window_started_at

    # What the frontend's GET of the flow does, twice in a row.
    for _ in range(2):
        again = await hass.config_entries.options.async_configure(listening["flow_id"])
        assert again["type"] is FlowResultType.SHOW_PROGRESS
        assert again["step_id"] == "learn"
        assert again["progress_action"] == "waiting_for_device"

    # Same window, still open: nothing was restarted or closed.
    assert manager.is_active
    assert manager.window_started_at == window

    hass.config_entries.options.async_abort(listening["flow_id"])
    await hass.async_block_till_done()
    assert manager.is_active is False


async def test_a_device_heard_after_a_reread_still_reaches_the_form(
    hass: HomeAssistant, fake_dongle
) -> None:
    entry = await _load(hass, [_row(SENDER, 0, "Stairs")], minor_version=3)
    listening = await _open_listening(hass, entry)
    options = hass.config_entries.options
    await options.async_configure(listening["flow_id"])

    async_dispatcher_send(
        hass,
        SIGNAL_RECEIVE_MESSAGE,
        SimpleNamespace(sender_int=int.from_bytes(bytes(OTHER), "big")),
    )
    await hass.async_block_till_done()
    form = await options.async_configure(listening["flow_id"])
    assert form["type"] is FlowResultType.FORM
    assert form["step_id"] == "device_form"
    assert form["description_placeholders"]["captured_id"] == "05:8F:22:34"

    options.async_abort(listening["flow_id"])
    await hass.async_block_till_done()
    assert entry.options["ui_devices"] == [_row(SENDER, 0, "Stairs")]


async def _listen_until_the_window_closes(hass: HomeAssistant, entry, during=None):
    """Open the listening screen, let ``during`` happen, then end the window."""
    listening = await _open_listening(hass, entry)
    if during is not None:
        during()
    # The 60 seconds are over: the manager closes its own window.
    get_learn_manager(hass)._on_timeout()
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_configure(listening["flow_id"])
    return listening["flow_id"], result


async def test_a_window_that_heard_nothing_says_so_and_offers_what_next(
    hass: HomeAssistant, fake_dongle
) -> None:
    entry = await _load(hass, [_row(SENDER, 0, "Stairs")], minor_version=3)
    flow_id, ended = await _listen_until_the_window_closes(hass, entry)

    assert ended["type"] is FlowResultType.MENU
    assert ended["step_id"] == "learn_heard_nothing"
    assert list(ended["menu_options"]) == ["learn", "qr_code", "add_device"]
    assert ended["description_placeholders"] == {
        "timeout": "60",
        "packets": "0",
        "known": "—",
    }
    assert get_learn_manager(hass).is_active is False
    hass.config_entries.options.async_abort(flow_id)
    await hass.async_block_till_done()
    assert entry.options["ui_devices"] == [_row(SENDER, 0, "Stairs")]


async def test_the_result_names_the_configured_device_that_was_pressed(
    hass: HomeAssistant, fake_dongle
) -> None:
    """Issue #14: pressing a device that already exists must not look like silence."""
    entry = await _load(
        hass,
        [_row(SENDER, 0, "Stairs"), _row(OTHER, 0, "Kitchen")],
        minor_version=3,
    )
    gateway = entry.runtime_data
    inbox = gateway.inbox
    # Heard before the window opened: it must not be reported for this window.
    inbox.observe(PacketObservation(int.from_bytes(bytes(OTHER), "big"), 0xF6, -60, 0))
    gateway.received_radio_packets = 40

    def press_stairs_twice() -> None:
        for _ in range(2):
            inbox.observe(
                PacketObservation(int.from_bytes(bytes(SENDER), "big"), 0xF6, -55, 0)
            )
        gateway.received_radio_packets = 42

    flow_id, ended = await _listen_until_the_window_closes(
        hass, entry, press_stairs_twice
    )
    assert ended["type"] is FlowResultType.MENU
    assert ended["step_id"] == "learn_heard_known"
    assert ended["description_placeholders"] == {
        "timeout": "60",
        "packets": "2",
        "known": "Stairs",
    }

    # Traffic that arrives while the result is on screen is not added to it.
    inbox.observe(PacketObservation(int.from_bytes(bytes(OTHER), "big"), 0xF6, -60, 0))
    gateway.received_radio_packets = 50
    again = await hass.config_entries.options.async_configure(flow_id)
    assert again["step_id"] == "learn_heard_known"
    assert again["description_placeholders"]["packets"] == "2"
    assert again["description_placeholders"]["known"] == "Stairs"
    hass.config_entries.options.async_abort(flow_id)
    await hass.async_block_till_done()


async def test_listen_again_from_the_result_opens_a_new_window(
    hass: HomeAssistant, fake_dongle
) -> None:
    entry = await _load(hass, [_row(SENDER, 0, "Stairs")], minor_version=3)
    flow_id, ended = await _listen_until_the_window_closes(hass, entry)
    assert ended["step_id"] == "learn_heard_nothing"

    again = await hass.config_entries.options.async_configure(
        flow_id, {"next_step_id": "learn"}
    )
    assert again["type"] is FlowResultType.SHOW_PROGRESS
    assert again["progress_action"] == "waiting_for_device"
    assert get_learn_manager(hass).is_active

    hass.config_entries.options.async_abort(flow_id)
    await hass.async_block_till_done()
    assert get_learn_manager(hass).is_active is False


async def test_messages_without_a_new_or_a_named_device_get_their_own_screen(
    hass: HomeAssistant, fake_dongle
) -> None:
    entry = await _load(hass, [_row(SENDER, 0, "Stairs")], minor_version=3)
    gateway = entry.runtime_data
    gateway.received_radio_packets = 7

    def traffic_from_elsewhere() -> None:
        gateway.received_radio_packets = 10

    flow_id, ended = await _listen_until_the_window_closes(
        hass, entry, traffic_from_elsewhere
    )
    assert ended["type"] is FlowResultType.MENU
    assert ended["step_id"] == "learn_timeout"
    assert ended["description_placeholders"] == {
        "timeout": "60",
        "packets": "3",
        "known": "—",
    }
    hass.config_entries.options.async_abort(flow_id)
    await hass.async_block_till_done()


def test_the_three_result_screens_are_written_in_every_language() -> None:
    import json
    from pathlib import Path

    component = Path(integration.__file__).parent
    for name in (
        "strings.json",
        "translations/fr.json",
        "translations/de.json",
        "translations/nl.json",
    ):
        document = json.loads((component / name).read_text(encoding="utf-8"))
        steps = document["options"]["step"]
        assert "learn_timeout" not in document["options"]["abort"], name
        for step_id, needed in (
            ("learn_timeout", ("{timeout}", "{packets}")),
            ("learn_heard_known", ("{timeout}", "{packets}", "{known}")),
            ("learn_heard_nothing", ("{timeout}",)),
        ):
            step = steps[step_id]
            assert step["title"].strip(), (name, step_id)
            assert set(step["menu_options"]) == {"learn", "qr_code", "add_device"}
            for placeholder in needed:
                assert placeholder in step["description"], (name, step_id, placeholder)
