"""NodOn plug settings (CMD 0x2), plug repeater, Soft Button and recipes.

Frame sources: EnOcean Equipment Profiles 2.6.7, D2-01 CMD 0x2 (pages 133-134)
and the capability matrix (pages 131-132); D2-03-0A from the EnOcean Alliance
EEPViewer. Every sender and Base ID here is made up.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType, SimpleNamespace

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

try:  # The bare unit-test environment has no Home Assistant installed.
    from homeassistant.config_entries import ConfigEntries, ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.data_entry_flow import FlowResultType
    from homeassistant.helpers.dispatcher import async_dispatcher_send

    from custom_components.enocean_custom import d2_01, event, select, switch
    from custom_components.enocean_custom.binary_sensor import EnOceanBinarySensor
    from custom_components.enocean_custom.const import DOMAIN, SIGNAL_RECEIVE_MESSAGE
    from custom_components.enocean_custom.device_catalog import PRODUCT_RECIPES
    from custom_components.enocean_custom.eep_catalog import (
        generic_profile,
        is_generic_supported,
    )
    from custom_components.enocean_custom.enocean_library.protocol.constants import (
        PACKET,
        RORG,
    )
    from custom_components.enocean_custom.enocean_library.protocol.packet import (
        Packet,
    )
    from custom_components.enocean_custom.identity import (
        additive_ui_device_entity_identities,
        ui_device_entity_identities,
    )
    from custom_components.enocean_custom.options_flow import EnOceanOptionsFlow
    from custom_components.enocean_custom.schema import (
        CONF_UI_DEVICES,
        UI_DEVICE_SCHEMA,
    )

    HA_AVAILABLE = True
except ModuleNotFoundError:  # pragma: no cover - exercised by bare CI env
    HA_AVAILABLE = False

SENDER = [0x05, 0x8F, 0x22, 0x33]
SENDER_INT = "93266483"
BASE_ID = [0xFF, 0x87, 0xCA, 0x00]
CHOICES = {
    "status_led": "night",
    "default_state": "previous",
    "local_control": "enabled",
    "power_failure_detection": "enabled",
    "taught_in_devices": "enabled",
    "confirm_overwrite": True,
}


def _settings(**changes):
    values = {
        "taught_in_devices": False,
        "local_control": False,
        "night_indication": False,
        "power_failure_detection": False,
        "default_state": "off",
        **changes,
    }
    return d2_01.D201LocalSettings(**values)


def _plug_row(eep="D2-01-0B", channel=0, manufacturer=0x046):
    metadata = {"eep": eep}
    if manufacturer is not None:
        metadata["manufacturer_id"] = manufacturer
    return UI_DEVICE_SCHEMA(
        {
            "id": list(SENDER),
            "platform": "switch",
            "name": "Plug",
            "channel": channel,
            "switch_type": "default",
            "radio_metadata": metadata,
        }
    )


def _parse(data):
    wire = Packet(
        PACKET.RADIO_ERP1,
        data=data,
        optional=[0x03, 0xFF, 0xFF, 0xFF, 0xFF, 0x40, 0x00],
    ).build()
    return Packet.parse_msg(bytearray(wire))[2]


class FakeDongle:
    """Accept frames and answer CMD 0x3 the way a plug would."""

    def __init__(self, hass, *, accept=True, base_id=BASE_ID, reply=(True, True)):
        self.hass = hass
        self.available = True
        self.base_id = base_id
        self.entry_id = "entry"
        self.accept = accept
        self.reply = reply  # (local control, power failure detection) or None
        self.sent = []

    def send(self, packet, response_callback=None, written_callback=None):
        self.sent.append(packet)
        if not self.accept:
            return False
        loop = self.hass.loop
        if written_callback is not None:
            loop.call_soon(written_callback)
        if response_callback is not None:
            loop.call_soon(response_callback, True)
        if packet.data[1] == 0x03 and self.reply is not None:
            local, detection = self.reply
            status = _parse(
                [
                    RORG.VLD,
                    0x04 | (0x80 if detection else 0),
                    packet.data[2],
                    0x80 if local else 0x00,
                    *packet.optional[1:5],
                    0x00,
                ]
            )
            loop.call_soon(
                async_dispatcher_send, self.hass, SIGNAL_RECEIVE_MESSAGE, status
            )
        return True


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant not installed")
class SetLocalFrameTests(unittest.TestCase):
    """CMD 0x2, byte for byte against EEP 2.6.7 pages 133-134."""

    def test_every_field_lands_on_its_own_bits(self):
        for changes, payload in (
            ({}, [0x02, 0x00, 0x00, 0x00]),
            ({"taught_in_devices": True}, [0x82, 0x00, 0x00, 0x00]),
            ({"local_control": True}, [0x02, 0x20, 0x00, 0x00]),
            ({"night_indication": True}, [0x02, 0x00, 0x00, 0x80]),
            ({"power_failure_detection": True}, [0x02, 0x00, 0x00, 0x40]),
            ({"default_state": "on"}, [0x02, 0x00, 0x00, 0x10]),
            ({"default_state": "previous"}, [0x02, 0x00, 0x00, 0x20]),
        ):
            with self.subTest(changes=changes):
                packet = d2_01.build_set_local(BASE_ID, SENDER, 0, _settings(**changes))
                self.assertEqual(packet.packet_type, PACKET.RADIO_ERP1)
                self.assertEqual(packet.data, [0xD2, *payload, *BASE_ID, 0x00])
                self.assertEqual(packet.optional, [0x03, *SENDER, 0xFF, 0x00])
                packet.build()

    def test_channel_is_carried_next_to_local_control(self):
        packet = d2_01.build_set_local(
            BASE_ID, SENDER, 1, _settings(local_control=True)
        )
        self.assertEqual(packet.data[2], 0x21)

    def test_bad_values_are_refused(self):
        for changes in ({"local_control": 1}, {"night_indication": None}):
            with self.subTest(changes=changes), self.assertRaises(TypeError):
                d2_01.build_set_local(BASE_ID, SENDER, 0, _settings(**changes))
        for state in ("keep", "", None, 3):
            with self.subTest(state=state), self.assertRaises(ValueError):
                d2_01.build_set_local(
                    BASE_ID, SENDER, 0, _settings(default_state=state)
                )
        # 0x1E is "all output channels": never written to by accident.
        for channel in (-1, 0x1E, 0x1F, True, "0"):
            with self.subTest(channel=channel), self.assertRaises(ValueError):
                d2_01.build_set_local(BASE_ID, SENDER, channel, _settings())

    def test_only_nodon_plugs_are_targets(self):
        def channels(*rows):
            return [t.channel for t in d2_01.local_settings_targets(rows)]

        self.assertEqual(channels(_plug_row("D2-01-0A", 1)), [1])
        self.assertEqual(channels(_plug_row("D2-01-0B", 0, None)), [0])
        self.assertEqual(channels(_plug_row(manufacturer=0x001)), [])
        for eep in ("D2-01-12", "D2-01-0C", "D2-01-0E", "D2-01-0F"):
            with self.subTest(eep=eep):
                self.assertEqual(channels(_plug_row(eep)), [])

    def test_auto_off_command_is_not_built_anywhere(self):
        # CMD 0xB: the capability table does not give auto-off to 0x0A/0x0B.
        self.assertFalse([name for name in dir(d2_01) if "external" in name.lower()])


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant not installed")
class HassCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._config_dir = TemporaryDirectory()
        self.hass = HomeAssistant(self._config_dir.name)
        self.hass.config_entries = ConfigEntries(self.hass, {})
        self.dongle = FakeDongle(self.hass)

    async def asyncTearDown(self):
        await self.hass.async_stop(force=True)
        self._config_dir.cleanup()


class SetLocalRunnerTests(HassCase):
    async def _run(self, eep="D2-01-0B", **changes):
        runner = d2_01.D201QueryRunner(self.hass, self.dongle)
        target = d2_01.D201Target(tuple(SENDER), 0, "Plug", eep)
        return await runner.async_set_local(
            target,
            _settings(local_control=True, power_failure_detection=True, **changes),
        )

    async def test_one_write_then_one_status_query(self):
        self.assertEqual(await self._run(), "reported")
        self.assertEqual([p.data[1] & 0x0F for p in self.dongle.sent], [0x02, 0x03])

    async def test_each_failure_is_named_and_nothing_is_retried(self):
        self.dongle.reply = (False, True)
        self.assertEqual(await self._run(), "mismatch")
        self.dongle.reply = None
        self.assertEqual(await self._run(), "unanswered")
        self.assertEqual(len(self.dongle.sent), 4)

        self.dongle.sent.clear()
        self.dongle.accept = False
        self.assertEqual(await self._run(), "rejected")
        self.assertEqual(len(self.dongle.sent), 1)

        self.dongle.sent.clear()
        self.dongle.base_id = None
        self.assertEqual(await self._run(), "no_base_id")
        self.assertEqual(self.dongle.sent, [])

    async def test_other_profiles_are_refused_before_any_radio(self):
        for eep in ("D2-01-12", "D2-01-0E", "D2-01-0F", None):
            with self.subTest(eep=eep), self.assertRaises(ValueError):
                await self._run(eep)
        self.assertEqual(self.dongle.sent, [])


class PlugSettingsFlowTests(HassCase):
    def _flow(self, *rows):
        entry = ConfigEntry(
            data={"device": "/dev/test"},
            discovery_keys=MappingProxyType({}),
            domain=DOMAIN,
            minor_version=2,
            options={CONF_UI_DEVICES: list(rows)},
            source="user",
            subentries_data=None,
            title="EnOcean",
            unique_id=None,
            version=1,
        )
        entry.runtime_data = self.dongle
        self.hass.config_entries._entries[entry.entry_id] = entry
        flow = EnOceanOptionsFlow()
        flow.hass, flow.handler = self.hass, entry.entry_id
        return flow

    async def _open_form(self):
        flow = self._flow(_plug_row())
        picker = await flow.async_step_plug_settings()
        self.assertEqual(picker["step_id"], "plug_settings")
        form = await flow.async_step_plug_settings({"device": "058F2233-0"})
        self.assertEqual(form["step_id"], "plug_settings_form")
        return flow, form

    async def test_form_shows_no_value_and_sends_nothing(self):
        _flow, form = await self._open_form()
        for key in form["data_schema"].schema:
            with self.subTest(field=str(key)):
                if str(key) == "confirm_overwrite":
                    self.assertIs(key.default(), False)
                else:
                    # An undefined default is not callable; a real one is.
                    self.assertFalse(callable(key.default))
        self.assertEqual(self.dongle.sent, [])

    async def test_missing_value_or_confirmation_sends_nothing(self):
        flow, _form = await self._open_form()
        for key, error in (
            ("status_led", "plug_setting_required"),
            ("default_state", "plug_setting_required"),
            ("local_control", "plug_setting_required"),
            ("power_failure_detection", "plug_setting_required"),
            ("taught_in_devices", "plug_setting_required"),
            ("confirm_overwrite", "plug_overwrite_unconfirmed"),
        ):
            with self.subTest(missing=key):
                values = {k: v for k, v in CHOICES.items() if k != key}
                result = await flow.async_step_plug_settings_form(values)
                self.assertEqual(result["type"], FlowResultType.FORM)
                self.assertEqual(result["errors"], {key: error})
        self.assertEqual(self.dongle.sent, [])

    async def test_confirmed_form_sends_all_settings_and_saves_no_option(self):
        flow, _form = await self._open_form()
        result = await flow.async_step_plug_settings_form(dict(CHOICES))
        self.assertEqual(result["type"], FlowResultType.ABORT)
        self.assertEqual(result["reason"], "plug_settings_reported")
        self.assertEqual(
            self.dongle.sent[0].data, [0xD2, 0x82, 0x20, 0x00, 0xE0, *BASE_ID, 0x00]
        )
        self.assertEqual(len(self.dongle.sent), 2)
        # Submitting the finished form again must not transmit a second time.
        again = await flow.async_step_plug_settings_form(dict(CHOICES))
        self.assertEqual(again["reason"], "device_form_missing")
        self.assertEqual(len(self.dongle.sent), 2)

    async def test_no_eligible_plug_or_no_dongle(self):
        flow = self._flow(_plug_row("D2-01-12"))
        result = await flow.async_step_plug_settings()
        self.assertEqual(result["reason"], "no_plug_settings_devices")

        flow, _form = await self._open_form()
        self.dongle.available = False
        result = await flow.async_step_plug_settings_form(dict(CHOICES))
        self.assertEqual(result["reason"], "plug_settings_rejected")
        self.assertEqual(self.dongle.sent, [])


class NodOnRepeaterTests(HassCase):
    def _switch(self, eep, channel, manufacturer=0x046):
        entity = switch.EnOceanSwitch(SENDER, "Plug", channel, "default", eep, None)
        entity.set_radio_metadata({"eep": eep, "manufacturer_id": manufacturer})
        entity.hass = self.hass
        return entity

    async def test_action_reaches_both_plugs_with_the_shared_frame(self):
        self.hass.config_entries = SimpleNamespace(
            async_entries=lambda _domain: [SimpleNamespace(runtime_data=self.dongle)]
        )
        for eep, channel in (("D2-01-0A", 1), ("D2-01-0B", 0)):
            with self.subTest(eep=eep):
                self.dongle.sent.clear()
                await self._switch(eep, channel).async_set_ubiwizz_repeater(2)
                self.assertEqual(
                    [p.data for p in self.dongle.sent],
                    [[0xD1, 0x00, 0x46, 0x08, 0x01, 0x02, *BASE_ID, 0x00]],
                )

    def test_select_exists_for_plugs_and_claims_no_level(self):
        for eep, channel in (("D2-01-0A", 1), ("D2-01-0B", 0)):
            (entity,) = select._ubiwizz_repeater_selects([_plug_row(eep, channel)])
            self.assertIsNone(entity.current_option)


class NoStartupRadioTests(HassCase):
    async def test_building_every_new_entity_transmits_nothing(self):
        rows = [_plug_row("D2-01-0A", 1), _plug_row(), _soft_button_row()]
        self.assertTrue(select._row_selects(rows))
        self.assertTrue(event._event_entities(rows))
        self.assertTrue(d2_01.local_settings_targets(rows))
        await self.hass.async_block_till_done()
        self.assertEqual(self.dongle.sent, [])


def _soft_button_row():
    return UI_DEVICE_SCHEMA(
        {
            "id": list(SENDER),
            "platform": "sensor",
            "name": "Soft Button",
            "device_class": "eep",
            "radio_metadata": {"eep": "D2-03-0A", "manufacturer_id": 0x046},
        }
    )


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant not installed")
class SoftButtonTests(unittest.TestCase):
    def setUp(self):
        (self.entity,) = event._event_entities([_soft_button_row()])
        self.fired = []
        self.entity._trigger_event = lambda name, *_: self.fired.append(name)
        self.entity.schedule_update_ha_state = lambda *_: None

    def _receive(self, battery, action, status=0x00):
        self.entity.value_changed(_parse([RORG.VLD, battery, action, *SENDER, status]))

    def test_each_documented_action_fires_once(self):
        for action in (0x01, 0x02, 0x03, 0x04):
            self._receive(0x64, action)
        self.assertEqual(
            self.fired,
            ["simple_press", "double_press", "long_press", "long_press_released"],
        )

    def test_reserved_codes_and_other_lengths_are_ignored(self):
        for action in (0x00, 0x05, 0xFF):
            self._receive(0x64, action)
        self.entity.value_changed(_parse([RORG.VLD, 0x64, 0x01, 0x00, *SENDER, 0x00]))
        self.assertEqual(self.fired, [])

    def test_repeated_copy_is_dropped_but_a_second_press_is_kept(self):
        self._receive(0x64, 0x01)
        self._receive(0x64, 0x01, status=0x01)
        self.assertEqual(self.fired, ["simple_press"])
        self._receive(0x64, 0x01)
        self.assertEqual(self.fired, ["simple_press", "simple_press"])

    def test_identities_are_additive_and_battery_is_decoded(self):
        self.assertTrue(is_generic_supported("D2-03-0A"))
        self.assertIsNotNone(generic_profile("D2-03-0A"))
        self.assertEqual(
            ui_device_entity_identities(_soft_button_row()),
            (("sensor", f"{SENDER_INT}-eep_batt"),),
        )
        self.assertEqual(
            additive_ui_device_entity_identities(_soft_button_row()),
            (("event", f"{SENDER_INT}-d2-03-0a-button-event"),),
        )


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant not installed")
class NodOnRecipeTests(unittest.TestCase):
    def test_recipes_name_the_documented_profile_and_claim_no_validation(self):
        for recipe_id, eep, platform in (
            ("nodon_sin_2_1_01", "D2-01-0F", "switch"),
            ("nodon_msp_2", "D2-01-0E", "switch"),
            ("nodon_ccs_2", "F6-04-01", "binary_sensor"),
            ("nodon_tsb_2", "D2-03-0A", "sensor"),
            ("nodon_sdo_2", "D5-00-01", "sensor"),
            ("nodon_swo_2", "D5-00-01", "sensor"),
            ("nodon_pir_2", "A5-07-03", "sensor"),
            ("nodon_stp_2", "A5-02-05", "sensor"),
            ("nodon_stph_2", "A5-04-01", "sensor"),
        ):
            with self.subTest(recipe=recipe_id):
                recipe = PRODUCT_RECIPES[recipe_id]
                self.assertEqual((recipe.eep, recipe.platforms), (eep, (platform,)))
                self.assertEqual(recipe.support, "manual")
                self.assertIn("Pairing:", recipe.notes)

    def test_a5_recipes_are_covered_by_the_generic_decoder(self):
        for eep in ("A5-07-03", "A5-02-05", "A5-04-01"):
            self.assertTrue(is_generic_supported(eep), eep)

    def test_card_switch_reads_inserted_as_on_and_removed_as_off(self):
        entity = EnOceanBinarySensor(SENDER, "Card", None)
        entity.hass = None
        entity.schedule_update_ha_state = lambda *_: None
        entity.async_write_ha_state = lambda: None
        entity.hass = SimpleNamespace(
            bus=SimpleNamespace(fire=lambda *_a, **_k: None),
            loop=SimpleNamespace(call_soon_threadsafe=lambda *_a: None),
        )
        # EEP 2.6.7 F6-04-01: N-message 0x70 inserted, U-message 0x00 removed.
        entity.value_changed(_parse([RORG.RPS, 0x70, *SENDER, 0x30]))
        self.assertTrue(entity.is_on)
        entity.value_changed(_parse([RORG.RPS, 0x00, *SENDER, 0x20]))
        self.assertFalse(entity.is_on)


if __name__ == "__main__":
    unittest.main()
