"""Regression coverage for request-driven, bounded UTE commissioning.

The fake dongle below delivers its callbacks the way ``EnOceanDongle`` does in
production: the serial worker reports the physical write and the ESP3 result
through ``loop.call_soon_threadsafe``, so both land on the event loop *after*
the flow has already closed its listener and queued the response. Tests that
need to control that ordering ask for a ``manual`` dongle instead.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType
from unittest.mock import patch

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

try:
    from homeassistant.config_entries import ConfigEntries, ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.data_entry_flow import FlowResultType
    from homeassistant.helpers import area_registry as ar
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers.dispatcher import async_dispatcher_send

    from custom_components.enocean_custom import d2_01, options_flow
    from custom_components.enocean_custom.const import DOMAIN, SIGNAL_RECEIVE_MESSAGE
    from custom_components.enocean_custom.enocean_library.protocol.constants import (
        PACKET,
        RORG,
    )
    from custom_components.enocean_custom.enocean_library.protocol.packet import (
        RadioPacket,
        UTETeachInPacket,
    )
    from custom_components.enocean_custom.learn import get_learn_manager
    from custom_components.enocean_custom.schema import (
        CONF_UI_DEVICES,
        UI_DEVICE_SCHEMA,
    )
    from custom_components.enocean_custom.ubiwizz import UBID1507C

    HA_AVAILABLE = True
except ModuleNotFoundError:  # pragma: no cover
    HA_AVAILABLE = False

TARGET_ID = [0x04, 0xB3, 0x82, 0xDA]
OTHER_ID = [0x04, 0xB3, 0x82, 0xDB]
BASE_ID = [0xA1, 0xB2, 0xC3, 0xD4]
TARGET_LABEL = ":".join(f"{byte:02X}" for byte in TARGET_ID)


class FakeDongle:
    """Capture outbound packets and deliver callbacks like ``EnOceanDongle``.

    ``written_callback`` and ``response_callback`` are scheduled on the event
    loop (``delay`` seconds apart, like the serial worker's later
    ``call_soon_threadsafe`` hand-offs) instead of being run inside ``send``.
    With ``manual=True`` nothing is delivered: the test fires the captured
    callbacks itself.
    """

    def __init__(self, base_id=BASE_ID, *, delay=0.0, manual=False):
        self.base_id = base_id
        self.hass = None
        self.sent = []
        self.response_callbacks = []
        self.written_callbacks = []
        self.queue_result = True
        self.transport_accepted = True
        self.delay = delay
        self.manual = manual
        self.auto_status = True
        self.status_after_attempt = 1
        self.status_queries = 0

    def send(self, packet, response_callback=None, written_callback=None):
        self.sent.append(packet)
        self.response_callbacks.append(response_callback)
        self.written_callbacks.append(written_callback)
        if not self.queue_result:
            return False
        if not self.manual:
            loop = asyncio.get_running_loop()
            if written_callback is not None:
                loop.call_later(self.delay, written_callback)
            if response_callback is not None:
                loop.call_later(
                    self.delay * 2, response_callback, self.transport_accepted
                )
            if packet.data[0] == RORG.VLD and packet.data[1] & 0x0F == 0x03:
                self.status_queries += 1
                if (
                    self.auto_status
                    and self.status_queries >= self.status_after_attempt
                ):
                    loop.call_later(
                        self.delay * 2 + 0.001, self._deliver_status, packet
                    )
        return True

    def _deliver_status(self, query):
        """Return a valid CMD4 on the queried channel from its destination."""
        channel = query.data[2] & 0x1F
        destination = query.optional[1:5]
        packet = RadioPacket(
            PACKET.RADIO_ERP1,
            data=[RORG.VLD, 0x04, 0x60 | channel, 0x80, *destination, 0],
            optional=[3, *BASE_ID, 0xFF, 0],
        )
        async_dispatcher_send(self.hass, SIGNAL_RECEIVE_MESSAGE, packet)


def ute_request(
    *,
    sender=TARGET_ID,
    eep_type=0x12,
    manufacturer=0x046,
    channels=0,
    flags=0x80,
    request_type=0,
    age_ms=0,
):
    """Build one inbound bidirectional UTE CMD0 as transmitted by an actuator."""
    packet = UTETeachInPacket(
        PACKET.RADIO_ERP1,
        data=[
            RORG.UTE,
            flags | (request_type << 4),
            channels,
            manufacturer & 0xFF,
            (manufacturer >> 8) & 0x07,
            eep_type,
            0x01,
            0xD2,
            *sender,
            0,
        ],
        optional=[3, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0],
    )
    packet.received = datetime.now(UTC) - timedelta(milliseconds=age_ms)
    return packet


def exact_ute_row(*, name="Existing relay", channel=0):
    """Return a synthetic switch row previously proven by this UTE flow."""
    return UI_DEVICE_SCHEMA(
        {
            "id": TARGET_ID,
            "platform": "switch",
            "name": name,
            "channel": channel,
            "switch_type": "default",
            "radio_metadata": {
                "sender_id": TARGET_ID,
                "eep": "D2-01-12",
                "eep_source": "radio_declared",
                "evidence": "exact",
                "manufacturer_id": 0x046,
                "support": "supported",
            },
        }
    )


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant not installed")
class UteRequestFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = TemporaryDirectory()
        self.hass = HomeAssistant(self.tmp.name)
        await ar.async_load(self.hass, load_empty=True)
        dr.async_setup(self.hass)
        await dr.async_load(self.hass, load_empty=True)
        await er.async_load(self.hass, load_empty=True)
        self.hass.config_entries = ConfigEntries(self.hass, {})
        self.flows = []

    async def asyncTearDown(self):
        for flow in self.flows:
            flow.async_remove()
            if flow._ute_discovery_task:
                with contextlib.suppress(asyncio.CancelledError):
                    await flow._ute_discovery_task
        await self.hass.async_stop(force=True)
        self.tmp.cleanup()

    def new_flow(self, *, base_id=BASE_ID, devices=None, delay=0.0, manual=False):
        entry = ConfigEntry(
            data={"device": "/dev/test"},
            discovery_keys=MappingProxyType({}),
            domain=DOMAIN,
            minor_version=1,
            options={CONF_UI_DEVICES: [] if devices is None else devices},
            source="user",
            subentries_data=None,
            title="EnOcean",
            unique_id=None,
            version=1,
        )
        entry.runtime_data = FakeDongle(base_id, delay=delay, manual=manual)
        entry.runtime_data.hass = self.hass
        self.hass.config_entries._entries[entry.entry_id] = entry
        flow = options_flow.EnOceanOptionsFlow()
        flow.hass, flow.handler = self.hass, entry.entry_id
        self.flows.append(flow)
        return flow, entry.runtime_data

    async def arm(self, flow, *, channel=0):
        result = await flow.async_step_ute_discover(
            {"name": "Dressing", "qr_code": TARGET_LABEL, "channel": channel}
        )
        if result["step_id"] == "ute_discover_retry_confirm":
            result = await flow.async_step_ute_discover_retry_confirm(
                {"ute_ready": True}
            )
        elif result["step_id"] == "ute_discover_convert_confirm":
            result = await flow.async_step_ute_discover_convert_confirm(
                {"ute_ready": True}
            )
        else:
            self.assertEqual(result["step_id"], "ute_discover_confirm")
            result = await flow.async_step_ute_discover_confirm({"ute_ready": True})
        self.assertEqual(result["type"], FlowResultType.SHOW_PROGRESS)
        # Hand control to the loop: the progress task is now blocked on the
        # listener, exactly where it waits when the physical PRESS happens.
        await asyncio.sleep(0)
        return result

    def module_sends(self, packet):
        """Inject one telegram the way the serial worker dispatches it."""
        async_dispatcher_send(self.hass, SIGNAL_RECEIVE_MESSAGE, packet)

    async def finish(self, flow):
        await self.hass.async_block_till_done()
        # Poll the listener progress screen until its task settles; the fake
        # dongle's written/accepted callbacks may land after small delays.
        result = None
        for _ in range(50):
            result = await flow.async_step_ute_discover_progress()
            if result["type"] is FlowResultType.SHOW_PROGRESS_DONE:
                break
            await asyncio.sleep(0.02)
        self.assertIsNotNone(result)
        self.assertEqual(result["type"], FlowResultType.SHOW_PROGRESS_DONE)
        if result["step_id"] == "ute_discover_verify":
            # Verification is its own progress screen with its own task.
            for _ in range(50):
                result = await flow.async_step_ute_discover_verify()
                if result["type"] is FlowResultType.SHOW_PROGRESS_DONE:
                    break
                await asyncio.sleep(0.02)
            self.assertEqual(result["type"], FlowResultType.SHOW_PROGRESS_DONE)
        self.assertEqual(result["step_id"], "ute_discover_result")
        return await flow.async_step_ute_discover_result()

    async def test_output_choices_are_explicit_and_keep_internal_channels(self):
        schema = options_flow._ute_discovery_schema()
        marker = next(key for key in schema.schema if key == "channel")
        select = schema.schema[marker]
        self.assertEqual(select.config["options"], ["0", "1"])
        self.assertEqual(select.config["translation_key"], "ute_output")
        self.assertEqual(marker.default(), "0")

        pairing_flow, _dongle = self.new_flow()
        pairing_flow._pairing_actuator_type = options_flow._ACTUATOR_RELAY
        pairing_schema = pairing_flow._pair_actuator_details_schema()
        pairing_marker = next(key for key in pairing_schema.schema if key == "channel")
        self.assertEqual(
            pairing_schema.schema[pairing_marker].config["options"], ["0", "1"]
        )

        for output, channel in (("0", 0), ("1", 1)):
            with self.subTest(output=output):
                flow, _dongle = self.new_flow()
                result = await flow.async_step_ute_discover(
                    {"name": "Relay", "qr_code": TARGET_LABEL, "channel": output}
                )
                self.assertEqual(result["step_id"], "ute_discover_confirm")
                self.assertEqual(flow._ute_discovery_channel, channel)
                flow.async_remove()

    async def test_status_query_follows_ute_transport_and_never_commands_relay(self):
        flow, dongle = self.new_flow()
        await self.arm(flow, channel=1)
        self.assertEqual(dongle.sent, [])
        self.module_sends(ute_request(channels=2))
        self.assertEqual(len(dongle.sent), 1, "UTE response is sent first")
        result = await self.finish(flow)
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(len(dongle.sent), 2)
        query = dongle.sent[1]
        self.assertEqual(query.data, [RORG.VLD, 0x03, 1, *BASE_ID, 0])
        self.assertEqual(query.optional, [3, *TARGET_ID, 0xFF, 0])
        self.assertTrue(
            all(
                packet.data[0] != RORG.VLD or packet.data[1] & 0x0F != 0x01
                for packet in dongle.sent
            ),
            "the flow must never emit a D2 relay command",
        )

    async def test_silent_module_is_not_persisted_and_has_dedicated_retry_message(self):
        flow, dongle = self.new_flow()
        dongle.auto_status = False
        with (
            patch.object(options_flow, "UTE_DISCOVERY_VERIFY_ATTEMPTS", 2),
            patch.object(options_flow, "UTE_DISCOVERY_VERIFY_INTERVAL", 0),
            patch.object(d2_01, "RESPONSE_WINDOW_SECONDS", 0.001),
            patch.object(
                self.hass.config_entries,
                "async_update_entry",
                wraps=self.hass.config_entries.async_update_entry,
            ) as update_entry,
        ):
            await self.arm(flow)
            self.module_sends(ute_request())
            result = await self.finish(flow)
        self.assertEqual(result["type"], FlowResultType.ABORT)
        self.assertEqual(result["reason"], "ute_discovery_unconfirmed")
        self.assertEqual(flow.config_entry.options[CONF_UI_DEVICES], [])
        update_entry.assert_not_called()
        self.assertEqual(dongle.status_queries, 2)

    async def test_progress_changes_to_application_verification(self):
        flow, dongle = self.new_flow()
        dongle.auto_status = False
        await self.arm(flow)
        self.module_sends(ute_request())
        await asyncio.sleep(0.01)
        result = await flow.async_step_ute_discover_progress()
        self.assertEqual(result["type"], FlowResultType.SHOW_PROGRESS_DONE)
        self.assertEqual(result["step_id"], "ute_discover_verify")
        result = await flow.async_step_ute_discover_verify()
        self.assertEqual(result["type"], FlowResultType.SHOW_PROGRESS)
        self.assertEqual(result["step_id"], "ute_discover_verify")
        self.assertEqual(result["progress_action"], "verifying_ute_association")
        self.assertEqual(flow.config_entry.options[CONF_UI_DEVICES], [])
        flow.async_remove()

    async def test_silent_existing_rows_stay_strictly_unchanged(self):
        unproven = UI_DEVICE_SCHEMA(
            {
                "id": TARGET_ID,
                "platform": "switch",
                "name": "Existing relay",
                "channel": 0,
                "switch_type": "RPS",
            }
        )
        for existing in (unproven, exact_ute_row()):
            with self.subTest(evidence=existing.get("radio_metadata")):
                flow, dongle = self.new_flow(devices=[existing])
                dongle.auto_status = False
                with (
                    patch.object(options_flow, "UTE_DISCOVERY_VERIFY_ATTEMPTS", 2),
                    patch.object(options_flow, "UTE_DISCOVERY_VERIFY_INTERVAL", 0),
                    patch.object(d2_01, "RESPONSE_WINDOW_SECONDS", 0.001),
                    patch.object(
                        self.hass.config_entries,
                        "async_update_entry",
                        wraps=self.hass.config_entries.async_update_entry,
                    ) as update_entry,
                ):
                    await self.arm(flow)
                    self.module_sends(ute_request())
                    result = await self.finish(flow)
                self.assertEqual(result["reason"], "ute_discovery_unconfirmed")
                self.assertEqual(flow.config_entry.options[CONF_UI_DEVICES], [existing])
                update_entry.assert_not_called()

    async def test_status_answer_after_an_early_silent_attempt_persists(self):
        flow, dongle = self.new_flow()
        dongle.status_after_attempt = 2
        with (
            patch.object(options_flow, "UTE_DISCOVERY_VERIFY_ATTEMPTS", 2),
            patch.object(options_flow, "UTE_DISCOVERY_VERIFY_INTERVAL", 0),
            patch.object(d2_01, "RESPONSE_WINDOW_SECONDS", 0.001),
        ):
            await self.arm(flow)
            self.module_sends(ute_request())
            result = await self.finish(flow)
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(dongle.status_queries, 2)

    async def test_exact_ute_row_can_retry_only_after_dedicated_consent(self):
        existing = exact_ute_row()
        flow, dongle = self.new_flow(devices=[existing])
        result = await flow.async_step_ute_discover(
            {"name": "Ignored", "qr_code": TARGET_LABEL, "channel": "0"}
        )
        self.assertEqual(result["step_id"], "ute_discover_retry_confirm")
        self.assertEqual(result["description_placeholders"], {"name": "Existing relay"})
        result = await flow.async_step_ute_discover_retry_confirm({"ute_ready": False})
        self.assertEqual(result["type"], FlowResultType.FORM)
        self.assertFalse(get_learn_manager(self.hass).is_active)
        self.assertEqual(dongle.sent, [])
        result = await flow.async_step_ute_discover_retry_confirm({"ute_ready": True})
        self.assertEqual(result["type"], FlowResultType.SHOW_PROGRESS)
        self.module_sends(ute_request())
        result = await self.finish(flow)
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(result["data"][CONF_UI_DEVICES], [existing])

    async def test_exact_row_without_ubiwizz_ute_origin_remains_refused(self):
        existing = exact_ute_row()
        existing["radio_metadata"]["manufacturer_id"] = 0x047
        flow, dongle = self.new_flow(devices=[existing])
        result = await flow.async_step_ute_discover(
            {"name": "Other", "qr_code": TARGET_LABEL, "channel": 0}
        )
        self.assertEqual(result["reason"], "ute_discovery_collision")
        self.assertEqual(dongle.sent, [])

    async def test_arms_before_press_and_answers_matching_request_only(self):
        flow, dongle = self.new_flow()
        await self.arm(flow)
        self.assertEqual(dongle.sent, [], "arming never sends a blind UTE")
        self.module_sends(ute_request())
        self.assertEqual(len(dongle.sent), 1)
        answer = dongle.sent[0]
        self.assertEqual(
            answer.data, [RORG.UTE, 0x91, 0, 0x46, 0, 0x12, 1, 0xD2, *BASE_ID, 0]
        )
        self.assertEqual(answer.optional, [3, *TARGET_ID, 0xFF, 0])
        self.assertIsNone(flow._ute_discovery_outcome, "no verdict before transport")
        result = await self.finish(flow)
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        row = result["data"][CONF_UI_DEVICES][0]
        self.assertEqual(row["radio_metadata"]["eep"], "D2-01-12")
        self.assertEqual(row["radio_metadata"]["evidence"], "exact")

    async def test_teach_in_and_not_specific_requests_each_get_one_targeted_answer(
        self,
    ):
        for request_type in (
            UTETeachInPacket.TEACH_IN,
            UTETeachInPacket.NOT_SPECIFIC,
        ):
            with self.subTest(request_type=request_type):
                flow, dongle = self.new_flow()
                await self.arm(flow)
                request = ute_request(request_type=request_type)
                self.assertEqual(request.request_type, request_type)
                self.module_sends(request)
                self.module_sends(request)
                self.assertEqual(len(dongle.sent), 1)
                self.assertEqual(dongle.sent[0].data[1], 0x91)
                self.assertEqual(dongle.sent[0].optional, [3, *TARGET_ID, 0xFF, 0])
                result = await self.finish(flow)
                self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
                self.hass.config_entries.async_update_entry(
                    flow.config_entry, options={CONF_UI_DEVICES: []}
                )

    async def test_new_row_toggle_warning_precedes_listener_arming(self):
        flow, _dongle = self.new_flow()
        manager = get_learn_manager(self.hass)
        result = await flow.async_step_ute_discover(
            {"name": "Relay", "qr_code": TARGET_LABEL, "channel": "0"}
        )
        self.assertEqual(result["step_id"], "ute_discover_confirm")
        self.assertFalse(manager.is_active)
        result = await flow.async_step_ute_discover_confirm({"ute_ready": False})
        self.assertEqual(result["errors"], {"ute_ready": "ute_not_ready"})
        self.assertFalse(manager.is_active)
        result = await flow.async_step_ute_discover_confirm({"ute_ready": True})
        self.assertEqual(result["type"], FlowResultType.SHOW_PROGRESS)
        self.assertTrue(manager.is_active)
        flow.async_remove()

    async def test_association_listener_is_explicitly_bounded_to_180_seconds(self):
        flow, _dongle = self.new_flow()
        manager = get_learn_manager(self.hass)
        with patch.object(manager, "start_ute", wraps=manager.start_ute) as start:
            await self.arm(flow)
        self.assertEqual(options_flow.UTE_DISCOVERY_LISTEN_TIMEOUT, 180)
        self.assertEqual(start.call_args.kwargs["timeout"], 180)
        self.assertTrue(manager.is_active)

    async def test_asynchronous_dongle_callbacks_do_not_end_as_no_request(self):
        """Regression: the closed listener wakes the waiter before the callbacks.

        The flow stops the listener, then queues the response; the dongle only
        confirms the write and the ESP3 result on later loop iterations. The
        waiter must keep waiting for that transport result instead of
        concluding ``no_request`` and cancelling the response token.
        """
        for delay in (0.0, 0.001, 0.02):
            with self.subTest(callback_delay=delay):
                flow, dongle = self.new_flow(delay=delay)
                await self.arm(flow)
                self.module_sends(ute_request())
                self.assertEqual(len(dongle.sent), 1)
                await flow._ute_discovery_task
                # Phase one ends at transport acceptance; the application
                # proof now runs as the separate verification progress task
                # driven by finish() below.
                self.assertEqual(flow._ute_discovery_outcome, "transport_accepted")
                result = await self.finish(flow)
                self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
                self.assertEqual(result["data"][CONF_UI_DEVICES][0]["id"], TARGET_ID)
                self.hass.config_entries.async_update_entry(
                    flow.config_entry, options={CONF_UI_DEVICES: []}
                )

    async def test_window_closing_without_a_request_is_no_request(self):
        flow, dongle = self.new_flow()
        await self.arm(flow)
        get_learn_manager(self.hass).stop()  # the listening window expired
        result = await self.finish(flow)
        self.assertEqual(result["type"], FlowResultType.ABORT)
        self.assertEqual(result["reason"], "ute_discovery_no_request")
        self.assertEqual(dongle.sent, [])

    async def test_rejected_transport_result_is_reported_not_persisted(self):
        flow, dongle = self.new_flow()
        dongle.transport_accepted = False
        await self.arm(flow)
        self.module_sends(ute_request())
        result = await self.finish(flow)
        self.assertEqual(result["type"], FlowResultType.ABORT)
        self.assertEqual(result["reason"], "ute_discovery_transport_rejected")
        self.assertEqual(flow.config_entry.options[CONF_UI_DEVICES], [])

    async def test_missing_transport_confirmation_times_out_without_persisting(self):
        for deliver_write, reason in (
            (True, "ute_discovery_timeout"),
            (False, "ute_discovery_write_unconfirmed"),
        ):
            with self.subTest(written=deliver_write):
                flow, dongle = self.new_flow(manual=True)
                with patch.object(options_flow, "UTE_DISCOVERY_TIMEOUT", 0.01):
                    await self.arm(flow)
                    self.module_sends(ute_request())
                    self.assertEqual(len(dongle.sent), 1)
                    if deliver_write:
                        dongle.written_callbacks[0]()
                    result = await self.finish(flow)
                self.assertEqual(result["type"], FlowResultType.ABORT)
                self.assertEqual(result["reason"], reason)
                self.assertEqual(flow.config_entry.options[CONF_UI_DEVICES], [])

    async def test_manual_placeholder_is_promoted_without_duplicate(self):
        placeholder = UI_DEVICE_SCHEMA(
            {
                "id": TARGET_ID,
                "platform": "switch",
                "name": "Existing relay",
                "channel": 0,
                "switch_type": "default",
                "radio_metadata": {
                    "sender_id": TARGET_ID,
                    "eep": "D2-01-08",
                    "eep_source": "manual",
                    "evidence": "manual",
                    "manufacturer_id": 0x046,
                    "support": "manual",
                },
            }
        )
        flow, dongle = self.new_flow(devices=[placeholder])
        await self.arm(flow)
        self.module_sends(ute_request(eep_type=0x12))
        self.assertEqual(len(dongle.sent), 1)
        result = await self.finish(flow)
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        rows = result["data"][CONF_UI_DEVICES]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Existing relay")
        self.assertEqual(rows[0]["radio_metadata"]["eep"], "D2-01-12")
        self.assertEqual(rows[0]["radio_metadata"]["evidence"], "exact")

    async def test_unproven_rps_row_requires_consent_then_converts_in_place(self):
        existing = UI_DEVICE_SCHEMA(
            {
                "id": TARGET_ID,
                "platform": "switch",
                "name": "Existing relay",
                "channel": 0,
                "switch_type": "RPS",
                "actuator_profile": "ubiwizz_ubid1507c",
            }
        )
        flow, dongle = self.new_flow(devices=[existing])
        result = await flow.async_step_ute_discover(
            {"name": "Replacement name", "qr_code": TARGET_LABEL, "channel": 0}
        )
        self.assertEqual(result["step_id"], "ute_discover_convert_confirm")
        self.assertEqual(result["description_placeholders"], {"name": "Existing relay"})
        self.assertFalse(
            get_learn_manager(self.hass).is_active,
            "conversion consent precedes arming",
        )
        self.assertEqual(flow.config_entry.options[CONF_UI_DEVICES], [existing])
        result = await flow.async_step_ute_discover_convert_confirm({"ute_ready": True})
        self.assertEqual(result["type"], FlowResultType.SHOW_PROGRESS)
        self.module_sends(ute_request())
        result = await self.finish(flow)
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        rows = result["data"][CONF_UI_DEVICES]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Existing relay")
        self.assertEqual(rows[0]["switch_type"], "default")
        self.assertIsNone(rows[0]["actuator_profile"])
        self.assertEqual(rows[0]["radio_metadata"]["eep_source"], "radio_declared")
        self.assertEqual(rows[0]["radio_metadata"]["evidence"], "exact")
        self.assertEqual(
            options_flow._unique_id_for(rows[0]), options_flow._unique_id_for(existing)
        )
        self.assertEqual(dongle.sent[0].data[-5:-1], BASE_ID)
        from custom_components.enocean_custom import switch as switch_platform

        entity = switch_platform._switch_entities(rows)[0]
        entity.hass = self.hass
        with patch.object(switch_platform, "get_gateway", return_value=dongle):
            frames = entity._d2_frames(True)
        self.assertEqual(
            frames,
            (
                (
                    [RORG.VLD, 0x01, 0, 100, *BASE_ID, 0x00],
                    [3, *TARGET_ID, 0xFF, 0],
                ),
            ),
        )

    async def test_profile_unknown_is_convertible_but_radio_or_product_proof_is_not(
        self,
    ):
        for evidence, convertible in (
            ("profile_unknown", True),
            ("exact", False),
            ("assisted", False),
        ):
            with self.subTest(evidence=evidence):
                metadata = {
                    "sender_id": TARGET_ID,
                    "evidence": evidence,
                    "support": "unknown"
                    if evidence == "profile_unknown"
                    else "supported",
                }
                if evidence != "profile_unknown":
                    metadata.update({"eep": "D2-01-12", "eep_source": "radio_declared"})
                existing = UI_DEVICE_SCHEMA(
                    {
                        "id": TARGET_ID,
                        "platform": "switch",
                        "name": "Existing relay",
                        "channel": 0,
                        "switch_type": "RPS",
                        "radio_metadata": metadata,
                    }
                )
                flow, _dongle = self.new_flow(devices=[existing])
                result = await flow.async_step_ute_discover(
                    {"name": "Other", "qr_code": TARGET_LABEL, "channel": 0}
                )
                self.assertEqual(
                    result["type"],
                    FlowResultType.FORM if convertible else FlowResultType.ABORT,
                )
                if convertible:
                    self.assertEqual(result["step_id"], "ute_discover_convert_confirm")
                else:
                    self.assertEqual(result["reason"], "ute_discovery_collision")

    async def test_empty_metadata_is_also_unproven(self):
        existing = UI_DEVICE_SCHEMA(
            {
                "id": TARGET_ID,
                "platform": "switch",
                "name": "Existing relay",
                "channel": 0,
                "switch_type": "RPS",
                "radio_metadata": {},
            }
        )
        flow, _dongle = self.new_flow(devices=[existing])
        self.assertEqual(flow._ute_discovery_convertible_row(TARGET_ID, 0), existing)

    async def test_row_appearing_after_new_device_consent_is_not_converted(self):
        flow, dongle = self.new_flow()
        await self.arm(flow)
        existing = UI_DEVICE_SCHEMA(
            {
                "id": TARGET_ID,
                "platform": "switch",
                "name": "Appeared later",
                "channel": 0,
                "switch_type": "RPS",
            }
        )
        self.hass.config_entries.async_update_entry(
            flow.config_entry, options={CONF_UI_DEVICES: [existing]}
        )
        self.module_sends(ute_request())
        result = await self.finish(flow)
        self.assertEqual(result["type"], FlowResultType.ABORT)
        self.assertEqual(result["reason"], "ute_discovery_collision")
        self.assertEqual(dongle.sent, [])
        self.assertEqual(flow.config_entry.options[CONF_UI_DEVICES], [existing])

    async def test_multiple_identity_matches_and_other_platform_are_refused(self):
        base = {
            "id": TARGET_ID,
            "platform": "switch",
            "name": "Existing relay",
            "channel": 0,
            "switch_type": "RPS",
        }
        other_platform = UI_DEVICE_SCHEMA(
            {
                "id": TARGET_ID,
                "platform": "light",
                "name": "Other type",
                "channel": 0,
                "sender_id": BASE_ID,
            }
        )
        for devices in (
            [UI_DEVICE_SCHEMA(base), UI_DEVICE_SCHEMA(base)],
            [UI_DEVICE_SCHEMA(base), other_platform],
        ):
            with self.subTest(count=len(devices)):
                flow, _dongle = self.new_flow(devices=devices)
                result = await flow.async_step_ute_discover(
                    {"name": "Other", "qr_code": TARGET_LABEL, "channel": 0}
                )
                self.assertEqual(result["type"], FlowResultType.ABORT)
                self.assertEqual(result["reason"], "ute_discovery_collision")
                self.assertEqual(flow.config_entry.options[CONF_UI_DEVICES], devices)

    async def test_only_the_selected_output_of_a_two_output_module_is_converted(self):
        rows = [
            UI_DEVICE_SCHEMA(
                {
                    "id": TARGET_ID,
                    "platform": "switch",
                    "name": f"Existing output {channel + 1}",
                    "channel": channel,
                    "switch_type": "RPS",
                }
            )
            for channel in (0, 1)
        ]
        flow, _dongle = self.new_flow(devices=rows)
        result = await flow.async_step_ute_discover(
            {"name": "Other", "qr_code": TARGET_LABEL, "channel": 1}
        )
        self.assertEqual(result["step_id"], "ute_discover_convert_confirm")
        await flow.async_step_ute_discover_convert_confirm({"ute_ready": True})
        self.module_sends(ute_request(channels=1))
        result = await self.finish(flow)
        converted = result["data"][CONF_UI_DEVICES]
        self.assertEqual(converted[0], rows[0])
        self.assertEqual(converted[1]["name"], "Existing output 2")
        self.assertEqual(converted[1]["switch_type"], "default")
        self.assertEqual(converted[1]["radio_metadata"]["evidence"], "exact")

    async def test_sender_still_declared_in_yaml_is_refused(self):
        from custom_components.enocean_custom.learn import register_known_id

        flow, dongle = self.new_flow()
        # Known YAML IDs survive entry reloads, unlike the transient import list.
        register_known_id(self.hass, TARGET_ID)
        result = await flow.async_step_ute_discover(
            {"name": "Other", "qr_code": TARGET_LABEL, "channel": 0}
        )
        self.assertEqual(result["type"], FlowResultType.ABORT)
        self.assertEqual(result["reason"], "ute_discovery_collision")
        self.assertFalse(get_learn_manager(self.hass).is_active)
        self.assertEqual(dongle.sent, [])

    async def test_failed_conversion_leaves_options_and_entry_strictly_unchanged(self):
        existing = UI_DEVICE_SCHEMA(
            {
                "id": TARGET_ID,
                "platform": "switch",
                "name": "Existing relay",
                "channel": 0,
                "switch_type": "RPS",
            }
        )
        for reject_request in (False, True):
            with self.subTest(reject_request=reject_request):
                flow, dongle = self.new_flow(devices=[existing])
                await flow.async_step_ute_discover(
                    {"name": "Other", "qr_code": TARGET_LABEL, "channel": 0}
                )
                with patch.object(
                    self.hass.config_entries,
                    "async_update_entry",
                    wraps=self.hass.config_entries.async_update_entry,
                ) as update_entry:
                    await flow.async_step_ute_discover_convert_confirm(
                        {"ute_ready": True}
                    )
                    if reject_request:
                        dongle.transport_accepted = False
                        self.module_sends(ute_request())
                    else:
                        get_learn_manager(self.hass).stop()
                    result = await self.finish(flow)
                self.assertEqual(result["type"], FlowResultType.ABORT)
                self.assertEqual(flow.config_entry.options[CONF_UI_DEVICES], [existing])
                update_entry.assert_not_called()

    async def test_normal_confirmation_has_no_conversion_name(self):
        flow, _dongle = self.new_flow()
        result = await flow.async_step_ute_discover(
            {"name": "New relay", "qr_code": TARGET_LABEL, "channel": 0}
        )
        self.assertEqual(result["step_id"], "ute_discover_confirm")
        self.assertFalse(result.get("description_placeholders"))

    async def test_radio_declared_d2_01_08_is_echoed_not_replaced(self):
        flow, dongle = self.new_flow()
        await self.arm(flow)
        self.module_sends(ute_request(eep_type=0x08))
        self.assertEqual(dongle.sent[0].data[5], 0x08)

    async def test_selected_individual_channel_and_all_channel_request_are_answered(
        self,
    ):
        flow, dongle = self.new_flow()
        await self.arm(flow, channel=1)
        self.module_sends(ute_request(channels=1))
        self.assertEqual(dongle.sent[0].data[2], 1)

        flow, dongle = self.new_flow()
        await self.arm(flow, channel=1)
        self.module_sends(ute_request(channels=0xFF))
        self.assertEqual(dongle.sent[0].data[2], 0xFF)

    async def test_documented_channel_count_request_is_answered_for_each_output(
        self,
    ):
        """The field capture carries DB5 = 0x02 (channel count), not an output."""
        self.assertEqual(UBID1507C.ute_number_of_channels, 2)
        for channel in UBID1507C.output_channels:
            with self.subTest(channel=channel):
                flow, dongle = self.new_flow()
                await self.arm(flow, channel=channel)
                self.module_sends(ute_request(channels=0x02))
                self.assertEqual(len(dongle.sent), 1)
                # The response echoes the request's DB5 and keeps the exact EEP.
                self.assertEqual(
                    dongle.sent[0].data,
                    [RORG.UTE, 0x91, 0x02, 0x46, 0, 0x12, 1, 0xD2, *BASE_ID, 0],
                )
                result = await self.finish(flow)
                self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
                row = result["data"][CONF_UI_DEVICES][-1]
                self.assertEqual(row["channel"], channel, "DB5 never picks the row")
                self.assertEqual(row["radio_metadata"]["eep"], "D2-01-12")
                self.hass.config_entries.async_update_entry(
                    flow.config_entry, options={CONF_UI_DEVICES: []}
                )

    async def test_undocumented_channel_values_are_rejected(self):
        for channels in (0x03, 0x10, 0xFE):
            with self.subTest(channels=channels):
                flow, dongle = self.new_flow()
                await self.arm(flow)
                self.module_sends(ute_request(channels=channels))
                self.assertEqual(dongle.sent, [])
                self.assertIsNone(flow._ute_discovery_outcome)
                flow.async_remove()

    async def test_wrong_sender_flags_manufacturer_and_individual_channel_are_silent(
        self,
    ):
        for packet in (
            ute_request(sender=OTHER_ID),
            ute_request(request_type=UTETeachInPacket.DELETE),
            ute_request(request_type=3),
            ute_request(flags=0x00),
            ute_request(flags=0x40),
            ute_request(manufacturer=0x047),
            ute_request(channels=1),
        ):
            flow, dongle = self.new_flow()
            await self.arm(flow)
            self.module_sends(packet)
            self.assertEqual(dongle.sent, [])
            flow.async_remove()

    async def test_late_packet_is_not_answered(self):
        flow, dongle = self.new_flow()
        await self.arm(flow)
        self.module_sends(ute_request(age_ms=501))
        self.assertEqual(dongle.sent, [])
        result = await self.finish(flow)
        self.assertEqual(result["reason"], "ute_discovery_deadline_missed")

    async def test_radio_probe_is_passive_and_classifies_target_ute(self):
        flow, dongle = self.new_flow()
        result = await flow.async_step_radio_probe({"qr_code": TARGET_LABEL})
        self.assertEqual(result["step_id"], "radio_probe_confirm")
        result = await flow.async_step_radio_probe_confirm({"ute_ready": True})
        self.assertEqual(result["type"], FlowResultType.SHOW_PROGRESS)
        self.module_sends(ute_request())
        self.assertEqual(dongle.sent, [], "passive probe must never transmit")
        await self.hass.async_block_till_done()
        result = await flow.async_step_radio_probe_progress()
        self.assertEqual(result["type"], FlowResultType.SHOW_PROGRESS_DONE)
        result = await flow.async_step_radio_probe_result()
        self.assertEqual(result["reason"], "radio_probe_target_ute")

    async def test_radio_probe_ignores_another_sender(self):
        flow, dongle = self.new_flow()
        await flow.async_step_radio_probe({"qr_code": TARGET_LABEL})
        await flow.async_step_radio_probe_confirm({"ute_ready": True})
        self.module_sends(ute_request(sender=OTHER_ID))
        self.assertIsNone(flow._radio_probe_result)
        self.assertEqual(dongle.sent, [])

    async def test_transport_failure_and_stale_callback_never_persist(self):
        flow, dongle = self.new_flow(manual=True)
        await self.arm(flow)
        self.module_sends(ute_request())
        written, response = dongle.written_callbacks[0], dongle.response_callbacks[0]
        flow.async_remove()
        written()
        response(True)
        await self.hass.async_block_till_done()
        self.assertEqual(flow.config_entry.options[CONF_UI_DEVICES], [])


if __name__ == "__main__":
    unittest.main()
