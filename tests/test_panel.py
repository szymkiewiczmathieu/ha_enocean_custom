"""Admin panel snapshot, bounded stream and registration tests."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType, SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from homeassistant import loader
from homeassistant.components import panel_custom, websocket_api
from homeassistant.config_entries import ConfigEntries, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send

from custom_components.enocean_custom import inbox as inbox_module
from custom_components.enocean_custom import options_flow, panel, subentry_flow
from custom_components.enocean_custom.const import DOMAIN, SIGNAL_RECEIVE_MESSAGE
from custom_components.enocean_custom.dongle import GatewayInfo, RepeaterState
from custom_components.enocean_custom.eep_catalog import generic_profile
from custom_components.enocean_custom.enocean_library.protocol.constants import RORG
from custom_components.enocean_custom.enocean_library.protocol.d2 import (
    parse_d2_01_actuator_status,
)
from custom_components.enocean_custom.identity import (
    cover_unique_id,
    switch_unique_id,
)
from custom_components.enocean_custom.inbox import (
    ADOPTION_TTL_SECONDS,
    DeviceInbox,
    PacketObservation,
    parse_reference_text,
    parse_sender_text,
    pending_adoption_code,
)
from custom_components.enocean_custom.learn import get_learn_manager
from custom_components.enocean_custom.schema import CONF_UI_DEVICES, UI_DEVICE_SCHEMA

SENDER = 0x058F2233
SENDER_BYTES = [0x05, 0x8F, 0x22, 0x33]
BASE_ID = [0xFF, 0x87, 0xCA, 0x00]


def _packet(simulated=False):
    return SimpleNamespace(
        data=[RORG.RPS, 0x10, *SENDER_BYTES, 0x30],
        sender_int=SENDER,
        rorg=RORG.RPS,
        dBm=-64,
        status=0x30,
        simulated=simulated,
    )


MALFORMED_SENDERS = (
    "",
    "01:02:03",
    "01:02:03:04:05",
    "00:00:01:02:03:04",
    "01020304",
    "01-02-03-04",
    "0x01:02:03:04",
    "01:02:03:0G",
    " 01:02:03:04",
    "01:02:03:04 ",
    "01:02:03:04\n",
    "01:02:03:04\x00",
    "１:02:03:04",
    "••:••:••:••",
    "<script>alert(1)</script>",
    "../../config/secrets.yaml",
    None,
    0x01020304,
    [1, 2, 3, 4],
    {"sender": "01:02:03:04"},
)


class SenderTextTests(unittest.TestCase):
    def test_only_an_exact_four_byte_colon_hex_id_is_accepted(self):
        self.assertEqual(parse_sender_text("01:02:03:04"), 0x01020304)
        self.assertEqual(parse_sender_text("ff:8F:ca:00"), 0xFF8FCA00)
        for value in MALFORMED_SENDERS:
            with self.subTest(value=value):
                self.assertIsNone(parse_sender_text(value))

    def test_adoption_is_bounded_to_observed_unconfigured_senders_and_expires(self):
        configured = {SENDER}
        inbox = DeviceInbox(lambda: configured)
        self.assertEqual(inbox.request_adoption(0x01020304), "sender_not_observed")
        inbox.observe(PacketObservation(SENDER, RORG.RPS, -61, 0, None))
        inbox.observe(PacketObservation(0x01020304, RORG.RPS, -70, 0, None))
        self.assertEqual(inbox.request_adoption(SENDER), "sender_already_configured")
        self.assertIsNone(inbox.pending_adoption())

        with patch.object(inbox_module.time, "monotonic", return_value=1000.0):
            self.assertIsNone(inbox.request_adoption(0x01020304))
            self.assertEqual(inbox.pending_adoption(), 0x01020304)
        with patch.object(
            inbox_module.time,
            "monotonic",
            return_value=1000.0 + ADOPTION_TTL_SECONDS - 1,
        ):
            self.assertEqual(inbox.pending_adoption(), 0x01020304)
        with patch.object(
            inbox_module.time, "monotonic", return_value=1000.0 + ADOPTION_TTL_SECONDS
        ):
            self.assertIsNone(inbox.pending_adoption())
        # Expiry is final, not a clock comparison repeated on every read.
        self.assertIsNone(inbox.pending_adoption())

        self.assertIsNone(inbox.request_adoption(0x01020304))
        configured.add(0x01020304)  # The device was added meanwhile.
        self.assertIsNone(inbox.pending_adoption())

        configured.discard(0x01020304)
        self.assertIsNone(inbox.request_adoption(0x01020304))
        inbox.clear()
        self.assertIsNone(inbox.pending_adoption())


MALFORMED_REFERENCES = (
    "",
    "0123456789abcde",
    "0123456789abcdef0",
    "0123456789ABCDEF",
    "0123456789abcdeg",
    " 0123456789abcdef",
    "0123456789abcdef\n",
    "01:02:03:04",
    "••:••:••:••",
    "<script>alert(1)</script>",
    None,
    0x0123456789ABCDEF,
    ["0123456789abcdef"],
)


class ReferenceTests(unittest.TestCase):
    """The handle the panel holds for a transmitter whose ID is masked."""

    def test_only_an_exact_sixteen_digit_lowercase_hex_reference_is_accepted(self):
        self.assertEqual(parse_reference_text("0123456789abcdef"), "0123456789abcdef")
        for value in MALFORMED_REFERENCES:
            with self.subTest(value=value):
                self.assertIsNone(parse_reference_text(value))

    def test_reference_names_one_heard_sender_without_revealing_it(self):
        inbox = DeviceInbox(set)
        inbox.observe(PacketObservation(SENDER, RORG.RPS, -61, 0, None))
        inbox.observe(PacketObservation(0x01020304, RORG.RPS, -70, 0, None))
        first = inbox.reference(SENDER)
        second = inbox.reference(0x01020304)
        self.assertRegex(first, r"\A[0-9a-f]{16}\Z")
        self.assertNotEqual(first, second)
        self.assertEqual(inbox.reference(SENDER), first)
        self.assertEqual(inbox.sender_for_reference(first), SENDER)
        self.assertEqual(inbox.sender_for_reference(second), 0x01020304)
        # Nothing of the ID is readable in the reference.
        for fragment in ("058f2233", "058F2233", "05:8f", "8f22"):
            self.assertNotIn(fragment, first)

    def test_reference_only_resolves_to_a_sender_this_inbox_heard(self):
        inbox = DeviceInbox(set)
        inbox.observe(PacketObservation(SENDER, RORG.RPS, -61, 0, None))
        # Well formed, but never handed out: a sender that was not heard.
        self.assertIsNone(inbox.sender_for_reference(inbox.reference(0x0A0B0C0D)))
        for value in MALFORMED_REFERENCES:
            with self.subTest(value=value):
                self.assertIsNone(inbox.sender_for_reference(value))
        inbox.clear()
        self.assertIsNone(inbox.sender_for_reference(inbox.reference(SENDER)))

    def test_reference_key_is_drawn_for_each_inbox_and_never_shared(self):
        first, second = DeviceInbox(set), DeviceInbox(set)
        for inbox in (first, second):
            inbox.observe(PacketObservation(SENDER, RORG.RPS, -61, 0, None))
        self.assertNotEqual(first.reference(SENDER), second.reference(SENDER))
        # A reference handed out before a reload names nothing afterwards.
        self.assertIsNone(second.sender_for_reference(first.reference(SENDER)))


class MonitorTests(unittest.TestCase):
    def test_disabled_by_default_bounded_masked_and_cleared_on_unsubscribe(self):
        monitor = panel.TelegramMonitor()
        monitor.record(_packet())
        self.assertEqual(monitor.snapshot(), [])
        self.assertFalse(monitor.enabled)

        events = []
        unsubscribe = monitor.subscribe(events.append, anonymize=True)
        self.assertTrue(monitor.enabled)
        monitor.record(_packet(simulated=True))
        self.assertEqual(len(events), 1)
        record = events[0]
        self.assertIs(record["simulated"], True)
        self.assertEqual(record["sender"], "••:••:••:••")
        self.assertEqual(record["data"][-5:-1], [0, 0, 0, 0])
        self.assertEqual(record["rssi_dbm"], -64)

        for _ in range(105):
            monitor.record(_packet())
        self.assertEqual(len(monitor.snapshot()), 100)
        unsubscribe()
        self.assertFalse(monitor.enabled)
        self.assertEqual(monitor.snapshot(), [])

    def test_malformed_rps_payload_is_bounded_and_never_breaks_the_dispatcher(self):
        monitor = panel.TelegramMonitor()
        events = []
        monitor.subscribe(events.append, anonymize=True)
        packet = _packet()
        packet.data = [RORG.RPS]
        monitor.record(packet)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["summary"], "RPS telegram")
        self.assertIsNone(events[0]["data"])

        packet = _packet()
        packet.status = 0x80
        monitor.record(packet)
        self.assertEqual(events[1]["summary"], "RPS unknown (0x10)")

    def test_explicit_unmask_is_per_subscription_not_persistent(self):
        monitor = panel.TelegramMonitor()
        unsubscribe = monitor.subscribe(lambda event: None, anonymize=False)
        events = []
        monitor.subscribe(events.append, anonymize=True)
        monitor.record(_packet())
        self.assertEqual(events[0]["sender"], "••:••:••:••")
        views = monitor.snapshot(anonymize=False)
        self.assertEqual(views[0]["sender"], "05:8F:22:33")
        unsubscribe()


class PreviewTelegramTests(unittest.TestCase):
    def _record(self, eep):
        source = (ROOT / "scripts" / "panel_preview.html").read_text(encoding="utf-8")
        line = next(line for line in source.splitlines() if f'eep: "{eep}"' in line)
        summary_match = re.search(r'summary: "([^"]+)"', line)
        data_match = re.search(r"data: \[([^]]+)\]", line)
        assert summary_match is not None
        assert data_match is not None
        summary = summary_match.group(1)
        data = [int(value.strip(), 0) for value in data_match.group(1).split(",")]
        return summary, data

    def test_temperature_demo_bytes_decode_to_the_displayed_value(self):
        summary, data = self._record("A5-02-05")
        self.assertEqual(data[3], 0x76)  # DB1: inverted 0..40 °C scale.
        profile = generic_profile("A5-02-05")
        assert profile is not None
        self.assertEqual(profile.decode(data), {"tmp": 21.49})
        self.assertEqual(summary, "tmp=21.49")

    def test_dimmer_demo_bytes_decode_to_the_displayed_output(self):
        summary, data = self._record("D2-01-01")
        status = parse_d2_01_actuator_status(data)
        assert status is not None
        self.assertEqual((status.channel, status.output_value), (0, 100))
        self.assertEqual(data[3], 0x64)
        self.assertEqual(summary, "Channel 0 output 100 %")


class PanelFixture(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._config_dir = TemporaryDirectory()
        custom_components = Path(self._config_dir.name) / "custom_components"
        custom_components.mkdir()
        (custom_components / DOMAIN).symlink_to(
            ROOT / "custom_components" / DOMAIN, target_is_directory=True
        )
        self.hass = HomeAssistant(self._config_dir.name)
        loader.async_setup(self.hass)
        await ar.async_load(self.hass, load_empty=True)
        dr.async_setup(self.hass)
        await dr.async_load(self.hass, load_empty=True)
        await er.async_load(self.hass, load_empty=True)
        row = UI_DEVICE_SCHEMA(
            {
                "id": SENDER_BYTES,
                "platform": "cover",
                "name": "Bedroom shutter",
                "channel": 0,
                "radio_metadata": {"eep": "D2-05-00"},
            }
        )
        self.entry = ConfigEntry(
            data={"device": "/dev/test-panel"},
            discovery_keys=MappingProxyType({}),
            domain=DOMAIN,
            minor_version=3,
            options={CONF_UI_DEVICES: [row]},
            source="user",
            subentries_data=None,
            title="EnOcean",
            unique_id=None,
            version=1,
        )
        self.gateway = SimpleNamespace(
            entry_id=self.entry.entry_id,
            available=True,
            base_id=BASE_ID,
            gateway_info=GatewayInfo(
                "2.15.0.0", "2.6.3.0", "0F0E0D0C", "2.15.0.0", "FAKE ESP3"
            ),
            repeater=RepeaterState(False, 1, 0),
            received_radio_packets=3,
            last_packet_at=None,
            inbox=DeviceInbox(lambda: {SENDER}),
            telegram_monitor=None,
        )
        self.gateway.diagnostics = lambda: {
            "available": True,
            "thread_alive": True,
            "last_error": None,
            "received_radio_packets": 3,
        }
        self.entry.runtime_data = self.gateway
        self.hass.config_entries = ConfigEntries(self.hass, {})
        self.hass.config_entries._entries[self.entry.entry_id] = self.entry
        self.gateway.inbox.observe(
            PacketObservation(SENDER, RORG.RPS, -61, 1, (RORG.RPS, 0, 0, 0, 0, 0))
        )
        self.gateway.inbox.observe(
            PacketObservation(0x01020304, RORG.BS1, -75, 0, None)
        )
        er.async_get(self.hass).async_get_or_create(
            "cover",
            DOMAIN,
            cover_unique_id(SENDER_BYTES, 0),
            suggested_object_id="bedroom_shutter",
        )
        self.hass.states.async_set("cover.bedroom_shutter", "open")
        panel.async_setup_entry_panel(self.hass, self.entry, self.gateway)

    async def asyncTearDown(self):
        await self.hass.async_stop(force=True)
        self._config_dir.cleanup()

    async def test_snapshot_masks_ids_and_includes_devices_nearby_gateway(self):
        payload = panel.build_panel_snapshot(
            self.hass, self.entry, self.gateway, anonymize=True
        )
        self.assertEqual(len(payload["devices"]), 1)
        device = payload["devices"][0]
        self.assertEqual(device["sender"], "••:••:••:••")
        self.assertEqual(device["state"], "open")
        self.assertEqual(device["last_rssi_dbm"], -61)
        self.assertEqual(device["last_repeater_count"], 1)
        self.assertEqual(device["eep"], "D2-05-00")
        self.assertEqual(len(payload["nearby"]), 2)
        self.assertTrue(
            all(row["sender"] == "••:••:••:••" for row in payload["nearby"])
        )
        self.assertEqual(payload["gateway"]["base_id"], "••:••:••:••")
        self.assertEqual(payload["gateway"]["app_version"], "2.15.0.0")
        self.assertTrue(payload["gateway"]["worker_alive"])

        revealed = panel.build_panel_snapshot(
            self.hass, self.entry, self.gateway, anonymize=False
        )
        self.assertEqual(revealed["gateway"]["base_id"], "FF:87:CA:00")
        self.assertEqual(revealed["devices"][0]["sender"], "05:8F:22:33")

    async def test_nearby_rows_carry_a_reference_and_the_name_already_given(self):
        masked = panel.build_panel_snapshot(
            self.hass, self.entry, self.gateway, anonymize=True
        )
        revealed = panel.build_panel_snapshot(
            self.hass, self.entry, self.gateway, anonymize=False
        )
        by_sender = {row["sender"]: row for row in revealed["nearby"]}
        mine, unknown = by_sender["05:8F:22:33"], by_sender["01:02:03:04"]
        # A transmitter that is already the user's is shown under its name.
        self.assertIs(mine["configured"], True)
        self.assertEqual(mine["name"], "Bedroom shutter")
        self.assertIs(unknown["configured"], False)
        self.assertIsNone(unknown["name"])
        # The reference is the same whether IDs are masked or not, and it is
        # all the masked view gives to tell two transmitters apart.
        self.assertEqual(mine["ref"], self.gateway.inbox.reference(SENDER))
        self.assertEqual(unknown["ref"], self.gateway.inbox.reference(0x01020304))
        self.assertNotEqual(mine["ref"], unknown["ref"])
        self.assertEqual(
            sorted(row["ref"] for row in masked["nearby"]),
            sorted(row["ref"] for row in revealed["nearby"]),
        )
        for row in masked["nearby"]:
            self.assertEqual(row["sender"], "••:••:••:••")
            self.assertRegex(row["ref"], r"\A[0-9a-f]{16}\Z")

    async def test_snapshot_says_since_when_the_inbox_has_been_listening(self):
        before = self.gateway.inbox.since
        payload = panel.build_panel_snapshot(
            self.hass, self.entry, self.gateway, anonymize=True
        )
        self.assertEqual(payload["gateway"]["listening_since"], before.isoformat())
        self.gateway.inbox.clear()
        self.assertGreaterEqual(self.gateway.inbox.since, before)
        self.gateway.inbox = None
        payload = panel.build_panel_snapshot(
            self.hass, self.entry, self.gateway, anonymize=True
        )
        self.assertIsNone(payload["gateway"]["listening_since"])
        self.assertEqual(payload["nearby"], [])

    async def test_snapshot_unit_is_additive_and_not_an_identifier(self):
        self.hass.states.async_set(
            "cover.bedroom_shutter", "21.4", {"unit_of_measurement": "°C"}
        )
        for anonymize in (True, False):
            with self.subTest(anonymize=anonymize):
                payload = panel.build_panel_snapshot(
                    self.hass, self.entry, self.gateway, anonymize=anonymize
                )
                self.assertEqual(payload["devices"][0]["unit"], "°C")
        self.hass.states.async_set("cover.bedroom_shutter", "21.4")
        payload = panel.build_panel_snapshot(
            self.hass, self.entry, self.gateway, anonymize=True
        )
        self.assertIsNone(payload["devices"][0]["unit"])
        self.assertEqual(payload["devices"][0]["state"], "21.4")

    async def test_websocket_commands_require_admin_and_stream_live_packets(self):
        connection = SimpleNamespace(
            user=SimpleNamespace(is_admin=True),
            send_message=Mock(),
            subscriptions={},
        )
        panel.ws_panel_snapshot(
            self.hass,
            connection,
            {"id": 7, "type": "enocean_custom/panel", "anonymize": True},
        )
        result = connection.send_message.call_args.args[0]
        self.assertEqual(result["id"], 7)
        self.assertTrue(result["success"])
        self.assertEqual(result["result"]["gateway"]["base_id"], "••:••:••:••")

        panel.ws_telegram_subscribe(
            self.hass,
            connection,
            {
                "id": 8,
                "type": "enocean_custom/telegram_stream/subscribe",
                "anonymize": True,
            },
        )
        self.assertIn(8, connection.subscriptions)
        self.assertTrue(self.gateway.telegram_monitor.enabled)
        async_dispatcher_send(
            self.hass, SIGNAL_RECEIVE_MESSAGE, _packet(simulated=True)
        )
        event = connection.send_message.call_args.args[0]
        self.assertEqual(event["type"], "event")
        self.assertIs(event["event"]["simulated"], True)
        self.assertEqual(event["event"]["sender"], "••:••:••:••")

        connection.user.is_admin = False
        with self.assertRaises(Unauthorized):
            panel.ws_panel_snapshot(
                self.hass,
                connection,
                {"id": 9, "type": "enocean_custom/panel"},
            )

    def _connection(self, *, admin=True):
        return SimpleNamespace(
            user=SimpleNamespace(is_admin=admin),
            send_message=Mock(),
            subscriptions={},
        )

    def _adopt(self, connection, sender, message_id=21):
        panel.ws_adopt(
            self.hass,
            connection,
            {"id": message_id, "type": "enocean_custom/adopt", "sender": sender},
        )
        return connection.send_message.call_args.args[0]

    def _adopt_reference(self, connection, reference, message_id=22):
        panel.ws_adopt(
            self.hass,
            connection,
            {"id": message_id, "type": "enocean_custom/adopt", "ref": reference},
        )
        return connection.send_message.call_args.args[0]

    async def test_adopt_command_schema_names_the_transmitter_exactly_once(self):
        schema = panel.ws_adopt._ws_schema
        base = {"id": 1, "type": "enocean_custom/adopt"}
        reference = self.gateway.inbox.reference(0x01020304)
        self.assertEqual(schema({**base, "ref": reference})["ref"], reference)
        self.assertNotIn("sender", schema({**base, "ref": reference}))
        with self.assertRaises(panel.vol.Invalid):
            schema({**base, "ref": reference, "sender": "01:02:03:04"})
        with self.assertRaises(panel.vol.Invalid):
            schema({**base, "ref": reference, "extra": 1})
        for value in MALFORMED_REFERENCES:
            with self.subTest(value=value), self.assertRaises(panel.vol.Invalid):
                schema({**base, "ref": value})

    async def test_adopt_by_reference_prefills_the_form_while_ids_stay_masked(self):
        masked = panel.build_panel_snapshot(
            self.hass, self.entry, self.gateway, anonymize=True
        )
        (row,) = [row for row in masked["nearby"] if not row["configured"]]
        self.assertEqual(row["sender"], "••:••:••:••")
        result = self._adopt_reference(self._connection(), row["ref"])
        self.assertTrue(result["success"])
        self.assertEqual(
            result["result"],
            {
                "adoption_url": "/config/integrations/integration/enocean_custom",
                "prefilled": True,
            },
        )
        # The answer does not carry the ID either: only the form shows it.
        self.assertNotIn("01:02:03:04", repr(result))
        self.assertEqual(pending_adoption_code(self.hass), "01:02:03:04")
        manager = get_learn_manager(self.hass)
        self.assertFalse(manager.is_active)
        self.assertIsNone(manager.owner)

    async def test_adopt_by_reference_refuses_configured_unknown_and_forged(self):
        inbox = self.gateway.inbox
        other = DeviceInbox(set)
        other.observe(PacketObservation(0x01020304, RORG.RPS, -70, 0, None))
        for reference, code in (
            (inbox.reference(SENDER), "sender_already_configured"),
            (inbox.reference(0x0A0B0C0D), "sender_not_observed"),
            (other.reference(0x01020304), "sender_not_observed"),
            ("0123456789abcdef", "sender_not_observed"),
            ("<img src=x onerror=alert(1)>", "invalid_sender"),
            ("01:02:03:04", "invalid_sender"),
            (None, "invalid_sender"),
        ):
            with self.subTest(reference=reference):
                result = self._adopt_reference(self._connection(), reference)
                self.assertFalse(result["success"])
                self.assertEqual(result["error"]["code"], code)
                self.assertNotIn("<", result["error"]["message"])
                self.assertNotIn(str(reference), result["error"]["message"])
                self.assertIsNone(pending_adoption_code(self.hass))

    async def test_adopt_by_reference_requires_admin_and_a_loaded_gateway(self):
        reference = self.gateway.inbox.reference(0x01020304)
        with self.assertRaises(Unauthorized):
            self._adopt_reference(self._connection(admin=False), reference)
        self.assertIsNone(pending_adoption_code(self.hass))
        self.entry.runtime_data = None
        result = self._adopt_reference(self._connection(), reference)
        self.assertFalse(result["success"])
        self.assertEqual(result["error"]["code"], "gateway_not_loaded")

    async def test_adopt_command_schema_rejects_every_malformed_sender(self):
        schema = panel.ws_adopt._ws_schema
        valid = schema(
            {"id": 1, "type": "enocean_custom/adopt", "sender": "01:02:03:04"}
        )
        self.assertEqual(valid["sender"], "01:02:03:04")
        with self.assertRaises(panel.vol.Invalid):
            schema({"id": 1, "type": "enocean_custom/adopt"})
        for value in MALFORMED_SENDERS:
            with self.subTest(value=value), self.assertRaises(panel.vol.Invalid):
                schema({"id": 1, "type": "enocean_custom/adopt", "sender": value})

    async def test_adopt_prefills_the_manual_form_without_a_learn_window(self):
        # Issue #14: Adopt must not open (or depend on) a teach-in window.
        connection = self._connection()
        result = self._adopt(connection, "01:02:03:04")
        self.assertTrue(result["success"])
        self.assertEqual(
            result["result"],
            {
                "adoption_url": "/config/integrations/integration/enocean_custom",
                "prefilled": True,
            },
        )
        self.assertEqual(pending_adoption_code(self.hass), "01:02:03:04")
        manager = get_learn_manager(self.hass)
        self.assertFalse(manager.is_active)
        self.assertIsNone(manager.owner)

        flow = subentry_flow.EnOceanDeviceSubentryFlow()
        flow.hass = self.hass
        form = await flow.async_step_user()
        defaults = {
            str(key): key.default()
            for key in form["data_schema"].schema
            if callable(key.default)
        }
        self.assertEqual(defaults["qr_code"], "01:02:03:04")
        self.assertNotIn("name", defaults)

        options = options_flow.EnOceanOptionsFlow()
        options.hass = self.hass
        options.handler = self.entry.entry_id
        form = await options.async_step_qr_code()
        (key,) = form["data_schema"].schema
        self.assertEqual(key.default(), "01:02:03:04")
        self.assertFalse(manager.is_active)
        options.async_remove()

    async def test_manual_forms_have_no_default_without_an_adoption(self):
        self.assertIsNone(pending_adoption_code(self.hass))
        flow = subentry_flow.EnOceanDeviceSubentryFlow()
        flow.hass = self.hass
        form = await flow.async_step_user()
        for key in form["data_schema"].schema:
            if str(key) == "qr_code":
                self.assertFalse(callable(key.default))
        self.assertIsNone(pending_adoption_code(SimpleNamespace()))

    async def test_adopt_refuses_unobserved_configured_and_forged_senders(self):
        connection = self._connection()
        for sender, code in (
            ("0A:0B:0C:0D", "sender_not_observed"),
            ("05:8F:22:33", "sender_already_configured"),
            ("<img src=x onerror=alert(1)>", "invalid_sender"),
            ("01:02:03:04\n", "invalid_sender"),
            (None, "invalid_sender"),
        ):
            with self.subTest(sender=sender):
                result = self._adopt(connection, sender)
                self.assertFalse(result["success"])
                self.assertEqual(result["error"]["code"], code)
                # A refusal is a fixed text: the submitted value is not echoed.
                self.assertNotIn("<", result["error"]["message"])
                self.assertNotIn(str(sender), result["error"]["message"])
                self.assertIsNone(pending_adoption_code(self.hass))

    async def test_adopt_requires_admin_and_a_loaded_gateway(self):
        with self.assertRaises(Unauthorized):
            self._adopt(self._connection(admin=False), "01:02:03:04")
        self.assertIsNone(pending_adoption_code(self.hass))

        self.entry.runtime_data = None
        result = self._adopt(self._connection(), "01:02:03:04")
        self.assertFalse(result["success"])
        self.assertEqual(result["error"]["code"], "gateway_not_loaded")

    async def test_snapshot_never_exposes_paths_or_unmasked_ids_by_default(self):
        self.gateway.diagnostics = lambda: {
            "thread_alive": False,
            "last_error": "could not open port [REDACTED]",
        }
        payload = panel.build_panel_snapshot(
            self.hass, self.entry, self.gateway, anonymize=True
        )
        text = repr(payload)
        for secret in ("/dev/test-panel", "05:8F:22:33", "01:02:03:04", "FF:87:CA:00"):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, text)
        self.assertNotIn("0F0E0D0C", text.replace("chip_version", ""))

    async def test_two_channel_module_lists_each_channel_with_its_own_state(self):
        """One card per module, one line per relay output (2.18.0).

        The rows are stored channel 1 first, exactly like the live
        ``Miroir SDB2`` module: the snapshot sorts them by channel, gives
        each its own entity and state, and keeps the top-level first-row
        fields unchanged for older panels.
        """
        module = [0x05, 0x8F, 0x17, 0x5A]
        rows = [
            UI_DEVICE_SCHEMA(
                {
                    "id": module,
                    "platform": "switch",
                    "name": "Plafonnier Dégagement Canal 2",
                    "channel": 1,
                    "radio_metadata": {"eep": "D2-01-12"},
                }
            ),
            UI_DEVICE_SCHEMA(
                {
                    "id": module,
                    "platform": "switch",
                    "name": "Plafonnier Dégagement",
                    "channel": 0,
                    "radio_metadata": {"eep": "D2-01-12"},
                }
            ),
        ]
        self.hass.config_entries.async_update_entry(
            self.entry,
            options={CONF_UI_DEVICES: [*self.entry.options[CONF_UI_DEVICES], *rows]},
        )
        registry = er.async_get(self.hass)
        for channel, object_id, state in (
            (0, "plafonnier_degagement", "on"),
            (1, "plafonnier_degagement_canal_2", "off"),
        ):
            registry.async_get_or_create(
                "switch",
                DOMAIN,
                switch_unique_id(module, channel),
                suggested_object_id=object_id,
            )
            self.hass.states.async_set(f"switch.{object_id}", state)

        payload = panel.build_panel_snapshot(
            self.hass, self.entry, self.gateway, anonymize=False
        )
        by_sender = {device["sender"]: device for device in payload["devices"]}
        self.assertEqual(len(payload["devices"]), 2)
        device = by_sender["05:8F:17:5A"]
        # Compatibility: the first stored row still drives the old fields.
        self.assertEqual(device["name"], "Plafonnier Dégagement Canal 2")
        self.assertEqual(device["entity_id"], "switch.plafonnier_degagement_canal_2")
        self.assertEqual(device["state"], "off")
        self.assertEqual(
            device["channels"],
            [
                {
                    "name": "Plafonnier Dégagement",
                    "platform": "switch",
                    "channel": 0,
                    "device_class": None,
                    "eep": "D2-01-12",
                    "entity_id": "switch.plafonnier_degagement",
                    "state": "on",
                    "unit": None,
                },
                {
                    "name": "Plafonnier Dégagement Canal 2",
                    "platform": "switch",
                    "channel": 1,
                    "device_class": None,
                    "eep": "D2-01-12",
                    "entity_id": "switch.plafonnier_degagement_canal_2",
                    "state": "off",
                    "unit": None,
                },
            ],
        )
        # Radio facts stay per module: one sender, one observation.
        self.assertEqual(device["packet_count"], 0)
        self.assertIsNone(device["last_seen"])
        # A single-row module exposes exactly one channel line.
        shutter = by_sender["05:8F:22:33"]
        self.assertEqual(len(shutter["channels"]), 1)
        self.assertEqual(shutter["channels"][0]["entity_id"], "cover.bedroom_shutter")
        self.assertEqual(shutter["channels"][0]["state"], "open")

    async def test_registration_and_loader_accept_dependencies(self):
        manifest = await loader.async_get_integration(self.hass, DOMAIN)
        dependencies = set(manifest.manifest["dependencies"])
        self.assertEqual(
            dependencies,
            {"usb", "frontend", "http", "panel_custom", "websocket_api"},
        )
        for dependency in dependencies - {"usb"}:
            await loader.async_get_integration(self.hass, dependency)

        with (
            unittest.mock.patch.object(
                panel_custom, "async_register_panel", new=AsyncMock()
            ) as register,
            unittest.mock.patch.object(
                websocket_api, "async_register_command", new=Mock()
            ) as register_ws,
            unittest.mock.patch.object(
                self.hass,
                "http",
                SimpleNamespace(async_register_static_paths=AsyncMock()),
            ) as http,
        ):
            await panel.async_setup_panel(self.hass)
        self.assertIs(register.call_args.kwargs["require_admin"], True)
        self.assertEqual(
            register.call_args.kwargs["webcomponent_name"],
            "enocean-custom-panel",
        )
        registered = {call.args[1] for call in register_ws.call_args_list}
        self.assertEqual(
            registered,
            {panel.ws_panel_snapshot, panel.ws_telegram_subscribe, panel.ws_adopt},
        )
        http.async_register_static_paths.assert_awaited_once()
        # A versioned module URL makes browsers and the mobile app reload the
        # panel after an update instead of serving a stale cached script.
        manifest_version = manifest.manifest["version"]
        self.assertEqual(
            register.call_args.kwargs["module_url"],
            f"{panel.PANEL_JS_URL}?v={manifest_version}",
        )
        static_config = http.async_register_static_paths.call_args.args[0][0]
        self.assertEqual(static_config.url_path, panel.PANEL_JS_URL)


if __name__ == "__main__":
    unittest.main()
