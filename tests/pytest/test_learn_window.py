"""The listening step of Configure -> Add a device, through the real flow manager.

Home Assistant runs a progress step again whenever the flow is read while the
progress screen is up (the REST ``GET`` of a flow does exactly that). The
frontend of Home Assistant 2026.12 reads the flow right after showing a
progress step; up to 2.19.0 the listening step took any second run for an
expired window, so the dialog ended at once with "Invalid flow specified".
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


async def test_a_window_that_really_closed_is_still_a_timeout(
    hass: HomeAssistant, fake_dongle
) -> None:
    entry = await _load(hass, [_row(SENDER, 0, "Stairs")], minor_version=3)
    listening = await _open_listening(hass, entry)
    options = hass.config_entries.options

    # The 60 seconds are over: the manager closes its own window.
    get_learn_manager(hass)._on_timeout()
    await hass.async_block_till_done()
    ended = await options.async_configure(listening["flow_id"])
    assert ended["type"] is FlowResultType.ABORT
    assert ended["reason"] == "learn_timeout"
    assert get_learn_manager(hass).is_active is False
