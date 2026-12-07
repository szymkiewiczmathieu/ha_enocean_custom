"""Ubiwizz manufacturer-specific repeater command and explicit HA action."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.enocean_custom import d2_01, select, switch
from custom_components.enocean_custom.const import (
    DOMAIN,
    SERVICE_UBIWIZZ_SET_REPEATER,
)
from custom_components.enocean_custom.enocean_library.protocol.constants import PACKET

SENDER = [0x05, 0x8F, 0x22, 0x33]
BASE_ID = [0xFF, 0x87, 0xCA, 0x00]


class UbiwizzRepeaterFrameTests(unittest.TestCase):
    """Byte-exact reference vectors from openenocean's repeater() function."""

    def test_levels_zero_one_two_match_the_reference_byte_for_byte(self) -> None:
        for level, mode in ((0, 0), (1, 1), (2, 1)):
            with self.subTest(level=level):
                packet = d2_01.build_ubiwizz_repeater_command(BASE_ID, SENDER, level)
                self.assertEqual(packet.packet_type, PACKET.RADIO_ERP1)
                self.assertEqual(
                    packet.data,
                    [0xD1, 0x00, 0x46, 0x08, mode, level, *BASE_ID, 0x00],
                )
                self.assertEqual(packet.optional, [0x03, *SENDER, 0xFF, 0x00])
                packet.build()  # A complete, CRC-valid ESP3 serialization.

    def test_other_levels_and_types_are_refused_before_queueing(self) -> None:
        for level in (-1, 3, 255, 1.0, "1", True, None):
            with (
                self.subTest(level=level),
                self.assertRaises((TypeError, ValueError)),
            ):
                d2_01.build_ubiwizz_repeater_command(BASE_ID, SENDER, level)


class FakeDongle:
    def __init__(self, hass, *, accept=True, base_id=BASE_ID):
        self.hass = hass
        self.available = True
        self.base_id = base_id
        self.entry_id = "entry-ubiwizz-repeater"
        self.accept = accept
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
        return True


class UbiwizzRepeaterServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._config_dir = TemporaryDirectory()
        self.hass = HomeAssistant(self._config_dir.name)
        self.dongle = FakeDongle(self.hass)
        entry = SimpleNamespace(runtime_data=self.dongle)
        self.hass.config_entries = SimpleNamespace(
            async_entries=lambda domain: [entry] if domain == DOMAIN else []
        )

    async def asyncTearDown(self) -> None:
        await self.hass.async_stop(force=True)
        self._config_dir.cleanup()

    def _entity(self, *, profile=True, ute=False):
        entity = switch.EnOceanSwitch(
            SENDER,
            "Dégagement étage",
            0,
            "default" if ute else "RPS",
            "D2-01-08" if ute else "D2-01-12",
            None if ute else "ubiwizz_ubid1507c",
        )
        if ute:
            entity.set_radio_metadata({"eep": "D2-01-08", "manufacturer_id": 0x046})
        if not profile:
            entity._actuator_profile = None
        entity.hass = self.hass
        return entity

    async def test_explicit_profile_sends_one_addressed_command_and_no_state(
        self,
    ) -> None:
        entity = self._entity()
        before = entity.is_on

        await entity.async_set_ubiwizz_repeater(1)

        self.assertEqual(len(self.dongle.sent), 1)
        packet = self.dongle.sent[0]
        self.assertEqual(
            packet.data,
            [0xD1, 0x00, 0x46, 0x08, 0x01, 0x01, *BASE_ID, 0x00],
        )
        self.assertEqual(packet.optional, [0x03, *SENDER, 0xFF, 0x00])
        self.assertIs(entity.is_on, before)
        self.assertNotIn("repeater_level", entity.extra_state_attributes)

    async def test_exact_ute_manufacturer_is_accepted_and_calls_are_serialized(
        self,
    ) -> None:
        entity = self._entity(ute=True)

        await asyncio.gather(
            entity.async_set_ubiwizz_repeater(1),
            entity.async_set_ubiwizz_repeater(2),
        )

        self.assertEqual(len(self.dongle.sent), 2)
        self.assertEqual([packet.data[5] for packet in self.dongle.sent], [1, 2])
        self.assertTrue(
            all(packet.optional[1:5] == SENDER for packet in self.dongle.sent)
        )

    async def test_production_ute_d2_01_12_is_accepted(self) -> None:
        entity = self._entity(ute=True)
        entity.set_radio_metadata({"eep": "D2-01-12", "manufacturer_id": 0x046})

        await entity.async_set_ubiwizz_repeater(1)

        self.assertEqual(len(self.dongle.sent), 1)
        self.assertEqual(self.dongle.sent[0].data[5], 1)

    async def test_wrong_manufacturer_or_non_d2_01_eep_is_rejected(self) -> None:
        for metadata in (
            {"eep": "D2-01-12", "manufacturer_id": 0x001},
            {"eep": "A5-02-05", "manufacturer_id": 0x046},
        ):
            with self.subTest(metadata=metadata):
                entity = self._entity(ute=True)
                entity.set_radio_metadata(metadata)
                with self.assertRaises(HomeAssistantError) as raised:
                    await entity.async_set_ubiwizz_repeater(1)
                self.assertEqual(
                    raised.exception.translation_key,
                    "ubiwizz_repeater_target_unsupported",
                )
        self.assertEqual(self.dongle.sent, [])

    async def test_non_ubiwizz_eep_alone_is_refused_without_radio(self) -> None:
        entity = self._entity(profile=False)
        with self.assertRaises(HomeAssistantError) as raised:
            await entity.async_set_ubiwizz_repeater(1)
        self.assertEqual(
            raised.exception.translation_key, "ubiwizz_repeater_target_unsupported"
        )
        self.assertEqual(self.dongle.sent, [])

    async def test_missing_base_id_and_queue_refusal_are_explicit_failures(
        self,
    ) -> None:
        entity = self._entity()
        self.dongle.base_id = None
        with self.assertRaises(HomeAssistantError) as missing:
            await entity.async_set_ubiwizz_repeater(1)
        self.assertEqual(missing.exception.translation_key, "base_id_unavailable")
        self.assertEqual(self.dongle.sent, [])

        self.dongle.base_id = list(BASE_ID)
        self.dongle.accept = False
        with self.assertRaises(HomeAssistantError) as refused:
            await entity.async_set_ubiwizz_repeater(1)
        self.assertEqual(refused.exception.translation_key, "command_rejected")
        self.assertEqual(len(self.dongle.sent), 1)  # One attempt, never a retry.

    async def test_direct_invalid_level_never_reaches_the_dongle(self) -> None:
        entity = self._entity()
        with self.assertRaises(ValueError):
            await entity.async_set_ubiwizz_repeater(3)
        self.assertEqual(self.dongle.sent, [])

    def test_entity_service_schema_translates_ui_select_values(self) -> None:
        platform = Mock()
        with patch.object(
            switch.entity_platform, "async_get_current_platform", return_value=platform
        ):
            switch._async_register_ubiwizz_repeater_service()
        name, schema, method = platform.async_register_entity_service.call_args.args
        self.assertEqual(name, SERVICE_UBIWIZZ_SET_REPEATER)
        self.assertEqual(method, "async_set_ubiwizz_repeater")
        validator = switch.vol.Schema(schema)
        for level in (0, 1, 2, "0", "1", "2"):
            self.assertEqual(validator({"level": level})["level"], int(level))
        for level in (-1, 3, "invalid"):
            with self.assertRaises(switch.vol.Invalid):
                validator({"level": level})


class UbiwizzRepeaterSelectTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._config_dir = TemporaryDirectory()
        self.hass = HomeAssistant(self._config_dir.name)
        self.dongle = FakeDongle(self.hass)
        entry = SimpleNamespace(runtime_data=self.dongle)
        self.hass.config_entries = SimpleNamespace(
            async_entries=lambda domain: [entry] if domain == DOMAIN else []
        )

    async def asyncTearDown(self) -> None:
        await self.hass.async_stop(force=True)
        self._config_dir.cleanup()

    @staticmethod
    def _row(*, profile=None, eep="D2-01-12", manufacturer=0x046, channel=0):
        return {
            "id": list(SENDER),
            "platform": "switch",
            "name": "Dégagement étage",
            "channel": channel,
            "switch_type": "default",
            "actuator_profile": profile,
            "radio_metadata": {"eep": eep, "manufacturer_id": manufacturer},
        }

    def _entity(self, **kwargs):
        entity = select._ubiwizz_repeater_selects([self._row(**kwargs)])[0]
        entity.hass = self.hass
        entity.async_write_ha_state = lambda: None
        return entity

    def test_select_is_created_only_for_eligible_switch_rows(self) -> None:
        rows = [
            self._row(),
            self._row(eep="D2-01-08", channel=1),
            self._row(profile="ubiwizz_ubid1507c", manufacturer=None, eep=None),
            self._row(eep="D2-01-01"),
            self._row(manufacturer=0x001),
            self._row(eep="A5-02-05"),
            {**self._row(), "platform": "sensor"},
        ]

        entities = select._ubiwizz_repeater_selects(rows)

        self.assertEqual(len(entities), 4)
        self.assertEqual(
            [entity.unique_id for entity in entities],
            [
                "93266483-0-ubiwizz-repeater",
                "93266483-1-ubiwizz-repeater",
                "93266483-0-ubiwizz-repeater",
                "93266483-0-ubiwizz-repeater",
            ],
        )
        self.assertEqual(self.dongle.sent, [])

    def test_select_starts_unknown_and_is_not_restored(self) -> None:
        from homeassistant.helpers.restore_state import RestoreEntity

        entity = self._entity()
        self.assertIsNone(entity.current_option)
        self.assertEqual(entity.options, ["off", "level_1", "level_2"])
        self.assertIsNone(entity.device_class)
        self.assertNotIsInstance(entity, RestoreEntity)

    async def test_options_map_to_levels_and_only_success_updates_session(self) -> None:
        entity = self._entity()
        for option, level in (("off", 0), ("level_1", 1), ("level_2", 2)):
            with self.subTest(option=option):
                await entity.async_select_option(option)
                self.assertEqual(entity.current_option, option)
                self.assertEqual(self.dongle.sent[-1].data[5], level)
        self.assertEqual(len(self.dongle.sent), 3)

        # A fresh entity after reload/restart is unknown, not the old request.
        self.assertIsNone(self._entity().current_option)
        with self.assertRaises(ValueError):
            await entity.async_select_option("level_3")
        self.assertEqual(len(self.dongle.sent), 3)

    async def test_transport_errors_are_translated_and_keep_unknown(self) -> None:
        entity = self._entity()
        self.dongle.base_id = None
        with self.assertRaises(HomeAssistantError) as missing:
            await entity.async_select_option("level_1")
        self.assertEqual(missing.exception.translation_key, "base_id_unavailable")
        self.assertIsNone(entity.current_option)
        self.assertEqual(self.dongle.sent, [])

        self.dongle.base_id = list(BASE_ID)
        self.dongle.accept = False
        with self.assertRaises(HomeAssistantError) as refused:
            await entity.async_select_option("level_2")
        self.assertEqual(refused.exception.translation_key, "command_rejected")
        self.assertIsNone(entity.current_option)
        self.assertEqual(len(self.dongle.sent), 1)


if __name__ == "__main__":
    unittest.main()
