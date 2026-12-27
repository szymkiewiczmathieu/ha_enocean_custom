"""Eltako radio actuators and the three added sensor profiles.

Expected bytes come from Eltako's "Inhalte der Eltako-Funktelegramme" (main
catalogue, pp. T-15 to T-17) and from EEP 2.6.8, never from the encoder.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

import voluptuous as vol

try:
    from probatio.error import Invalid as ProbatioInvalid
except ModuleNotFoundError:  # HA 2026.7 uses voluptuous directly.
    ProbatioInvalid = vol.Invalid

from custom_components.enocean_custom import binary_sensor, eltako
from custom_components.enocean_custom.d2_01 import d2_01_targets
from custom_components.enocean_custom.device_form import (
    device_details_schema,
    validate_device_details,
)
from custom_components.enocean_custom.eltako import (
    DOWN,
    UP,
    CoverEstimate,
    CoverFeedback,
    CoverTimes,
)
from custom_components.enocean_custom.identity import (
    teach_in_button_identities,
    ui_device_entity_identities,
)
from custom_components.enocean_custom.schema import UI_DEVICE_SCHEMA, used_sender_ids

ACTUATOR = [0x01, 0x02, 0x03, 0x04]
SENDER = [0xFF, 0x80, 0x00, 0x05]
TIMES = CoverTimes(opens=20.0, closes=10.0)
BLIND = CoverTimes(opens=22.0, closes=22.0, tilt=2.0)


def relay_row(**changes):
    """Return an Eltako relay row."""
    return {
        "id": ACTUATOR,
        "platform": "switch",
        "name": "Relay",
        "switch_type": "eltako",
        "sender_id": SENDER,
        **changes,
    }


def cover_row(**changes):
    """Return an Eltako cover row."""
    return {
        "id": ACTUATOR,
        "platform": "cover",
        "name": "Shutter",
        "cover_type": "eltako",
        "sender_id": SENDER,
        "time_opens": 20,
        "time_closes": 10,
        **changes,
    }


def rps(value, status=0x30):
    """Return one RPS telegram as the entities receive it."""
    data = [0xF6, value, *ACTUATOR, status]
    return SimpleNamespace(rorg=0xF6, data=data, status=status)


def bs4(*payload):
    """Return one 4BS telegram as the entities receive it."""
    data = [0xA5, *payload, *ACTUATOR, 0x00]
    return SimpleNamespace(rorg=0xA5, data=data, status=0x00)


class CommandFrameTests(unittest.TestCase):
    """One wire test per command."""

    def test_relay_frames(self):
        tail = [*SENDER, 0x00]
        self.assertEqual(
            eltako.relay_command(SENDER, True), [0xA5, 0x01, 0x00, 0x00, 0x09, *tail]
        )
        self.assertEqual(
            eltako.relay_command(SENDER, False), [0xA5, 0x01, 0x00, 0x00, 0x08, *tail]
        )
        self.assertEqual(
            eltako.relay_teach_in(SENDER), [0xA5, 0xE0, 0x40, 0x0D, 0x80, *tail]
        )

    def test_cover_frames(self):
        tail = [*SENDER, 0x00]
        # 30.0 s = 300 x 100 ms = 0x012C.
        self.assertEqual(
            eltako.cover_command(SENDER, UP, 30), [0xA5, 0x01, 0x2C, 0x01, 0x0A, *tail]
        )
        self.assertEqual(
            eltako.cover_command(SENDER, DOWN, 1.5),
            [0xA5, 0x00, 0x0F, 0x02, 0x0A, *tail],
        )
        self.assertEqual(
            eltako.cover_stop(SENDER), [0xA5, 0x00, 0x00, 0x00, 0x0A, *tail]
        )
        self.assertEqual(
            eltako.cover_teach_in(SENDER), [0xA5, 0xFF, 0xF8, 0x0D, 0x80, *tail]
        )

    def test_a_run_time_that_does_not_fit_is_refused(self):
        for seconds in (0, 0.04, 6553.6, -1):
            with self.subTest(seconds=seconds), self.assertRaises(ValueError):
                eltako.cover_command(SENDER, UP, seconds)


class FeedbackFrameTests(unittest.TestCase):
    """One wire test per confirmation, and the frames that are not one."""

    def test_relay(self):
        self.assertIs(eltako.decode_relay(rps(0x70).data), True)
        self.assertIs(eltako.decode_relay(rps(0x50).data), False)
        for data in (rps(0x30).data, rps(0x00).data, bs4(0, 0, 0, 8).data, [], None):
            with self.subTest(data=data):
                self.assertIsNone(eltako.decode_relay(data))

    def test_cover(self):
        for value, expected in (
            (0x70, CoverFeedback("end", UP)),
            (0x50, CoverFeedback("end", DOWN)),
            (0x01, CoverFeedback("start", UP)),
            (0x02, CoverFeedback("start", DOWN)),
        ):
            with self.subTest(value=value):
                self.assertEqual(eltako.decode_cover(rps(value).data), expected)
        self.assertEqual(
            eltako.decode_cover(bs4(0x01, 0x2C, 0x01, 0x0A).data),
            CoverFeedback("travel", UP, 30.0),
        )
        self.assertEqual(
            eltako.decode_cover(bs4(0x00, 0x0F, 0x02, 0x0E).data),
            CoverFeedback("travel", DOWN, 1.5),
        )

    def test_cover_ignores_everything_else(self):
        for data in (
            rps(0x30).data,
            bs4(0xFF, 0xF8, 0x0D, 0x80).data,
            bs4(0x00, 0x0F, 0x03, 0x0A).data,
            bs4(0x00, 0x0F, 0x01, 0x08).data,
            [0xA5, 0x00],
            [],
            None,
        ):
            with self.subTest(data=data):
                self.assertIsNone(eltako.decode_cover(data))


class EstimateTests(unittest.TestCase):
    """The position follows the run times, and stays unknown when it is."""

    def test_each_direction_uses_its_own_time(self):
        half = CoverEstimate(50.0)
        self.assertEqual(eltako.travel(half, UP, 5, TIMES).position, 75)
        self.assertEqual(eltako.travel(half, DOWN, 2, TIMES).position, 30)

    def test_unknown_start(self):
        unknown = CoverEstimate()
        self.assertIsNone(eltako.travel(unknown, UP, 5, TIMES).position)
        self.assertEqual(eltako.travel(unknown, UP, 20, TIMES).position, 100)
        self.assertEqual(eltako.travel(unknown, DOWN, 10, TIMES).position, 0)
        with self.assertRaises(ValueError):
            eltako.run_to_position(unknown, 50, TIMES)
        with self.assertRaises(ValueError):
            eltako.run_to_tilt(unknown, 50, BLIND)

    def test_slats_turn_before_the_cover_moves(self):
        closed = CoverEstimate(0.0, 0.0)
        self.assertEqual(eltako.travel(closed, UP, 1, BLIND), CoverEstimate(0, 50))
        self.assertEqual(eltako.travel(closed, UP, 7, BLIND), CoverEstimate(25, 100))

    def test_a_planned_run_lands_on_its_target(self):
        for times, start in (
            (TIMES, CoverEstimate(20.0)),
            (BLIND, CoverEstimate(20.0, 50.0)),
            (BLIND, CoverEstimate(0.0, 0.0)),
        ):
            for target in (5, 60, 95):
                with self.subTest(times=times, target=target):
                    run = eltako.run_to_position(start, target, times)
                    reached = eltako.travel(start, *run, times)
                    self.assertAlmostEqual(reached.position, target)
        run = eltako.run_to_tilt(CoverEstimate(40.0, 0.0), 50, BLIND)
        self.assertEqual(run, (UP, 1.0))
        self.assertIsNone(eltako.run_to_position(CoverEstimate(50.0), 50, TIMES))


class RowTests(unittest.TestCase):
    """Stored rows: identities, refusals, and unchanged older rows."""

    def test_identities(self):
        relay = UI_DEVICE_SCHEMA(relay_row())
        cover = UI_DEVICE_SCHEMA(cover_row())
        self.assertEqual(
            ui_device_entity_identities(relay), (("switch", "16909060-0"),)
        )
        self.assertEqual(
            ui_device_entity_identities(cover), (("cover", "16909060-a5-3f-7f-cover"),)
        )
        self.assertEqual(
            teach_in_button_identities(cover),
            (("button", "16909060-a5-3f-7f-cover-teach-in"),),
        )
        self.assertEqual(used_sender_ids([relay_row()]), [SENDER])

    def test_an_eltako_relay_is_never_a_d2_01_target(self):
        # A D2-01 target can be queried when Home Assistant starts.
        self.assertEqual(list(d2_01_targets([UI_DEVICE_SCHEMA(relay_row())])), [])

    def test_older_rows_gain_no_field(self):
        row = UI_DEVICE_SCHEMA({"id": ACTUATOR, "platform": "cover", "name": "Old"})
        self.assertFalse({"cover_type", "time_opens", "time_closes"} & set(row))
        self.assertEqual(
            ui_device_entity_identities(row), (("cover", "16909060-0-d2-05-00-cover"),)
        )

    def test_invalid_rows_are_refused(self):
        for row in (
            relay_row(sender_id=None),
            relay_row(sender_id=ACTUATOR),
            relay_row(channel=1),
            relay_row(radio_metadata={"eep": "D2-01-12"}),
            cover_row(sender_id=None),
            cover_row(time_opens=0),
            cover_row(time_closes=256),
            cover_row(time_tilts=31),
            cover_row(time_tilts=10),
            cover_row(radio_metadata={"eep": "D2-05-00"}),
            {k: v for k, v in cover_row().items() if k != "time_opens"},
        ):
            with (
                self.subTest(row=row),
                self.assertRaises((vol.Invalid, ProbatioInvalid)),
            ):
                UI_DEVICE_SCHEMA(row)


class FormTests(unittest.TestCase):
    """The add-device form."""

    def _submit(self, platform, used=(), **values):
        return validate_device_details(
            platform,
            values,
            captured_id=ACTUATOR,
            name="Device",
            radio_metadata=None,
            used_sender_ids=list(used),
        )

    def test_valid_submissions(self):
        relay = self._submit("switch", switch_type="eltako", sender_id="FF:80:00:05")
        self.assertEqual(relay.row["sender_id"], SENDER)
        cover = self._submit(
            "cover",
            cover_type="eltako",
            sender_id="FF:80:00:05",
            time_opens=20,
            time_closes=10.5,
        )
        self.assertEqual(
            [cover.row[k] for k in ("time_opens", "time_closes", "time_tilts")],
            [20.0, 10.5, 0.0],
        )

    def test_refusals_name_the_field(self):
        base = {"cover_type": "eltako", "sender_id": "FF:80:00:05"}
        for used, values, errors in (
            ([], {**base, "sender_id": "nope"}, {"sender_id": "invalid_sender_id"}),
            ([SENDER], base, {"sender_id": "sender_id_collision"}),
            (
                [],
                {**base, "sender_id": "01:02:03:04"},
                {"sender_id": "sender_id_collision"},
            ),
            ([], base, {"time_opens": "invalid_number"}),
            ([], {**base, "time_opens": 20}, {"time_closes": "invalid_number"}),
            ([], {**base, "channel": 1}, {"channel": "invalid_channel"}),
        ):
            with self.subTest(values=values):
                outcome = self._submit("cover", used, **values)
                self.assertIsNone(outcome.row)
                self.assertEqual(outcome.errors, errors)

    def test_other_types_ignore_the_eltako_fields(self):
        form = device_details_schema(
            "switch", suggested_sender_id="FF:80:00:05", declared_eep=None
        )
        relay = self._submit("switch", **form({"switch_type": "default"}))
        self.assertIsNone(relay.row["sender_id"])
        form = device_details_schema(
            "cover", suggested_sender_id="", declared_eep="D2-05-00"
        )
        cover = self._submit("cover", **form({}))
        self.assertIsNone(cover.row["sender_id"])
        self.assertNotIn("cover_type", cover.row)


class SensorProfileTests(unittest.TestCase):
    """F6-01-01, F6-05-01 and A5-30-01."""

    def _entities(self, eep, device_class=None):
        row = {
            "id": ACTUATOR,
            "name": "Sensor",
            "device_class": device_class,
            "radio_metadata": {"eep": eep},
        }
        entities = binary_sensor._entities_for_row(row)
        for entity in entities:
            entity.hass = Mock()
            entity.schedule_update_ha_state = Mock()
        return entities

    def test_water_leak(self):
        (leak,) = self._entities("F6-05-01")
        self.assertEqual(leak.device_class, "moisture")
        leak.value_changed(rps(0x11, 0x30))
        self.assertIs(leak.is_on, True)
        leak.value_changed(rps(0x70, 0x20))  # not a documented value
        self.assertIs(leak.is_on, True)
        leak.value_changed(rps(0x11, 0x21))  # dry, repeated once
        self.assertIs(leak.is_on, False)

    def test_push_button_reads_the_data_byte_not_the_status(self):
        (button,) = self._entities("F6-01-01")
        button.value_changed(rps(0x10, 0x20))
        self.assertIs(button.is_on, True)
        self.assertEqual(button.hass.bus.fire.call_args.args[1]["pushed"], 1)
        button.value_changed(rps(0x00, 0x20))
        self.assertIs(button.is_on, False)
        # An undeclared row keeps the status-based rocker decoding.
        (rocker,) = self._entities(None)
        rocker.value_changed(rps(0x10, 0x20))
        self.assertIs(rocker.is_on, False)

    def test_single_input_thresholds(self):
        contact, battery = self._entities("A5-30-01", "window")
        self.assertEqual(contact.unique_id, "16909060-window")
        self.assertEqual(battery.unique_id, "16909060-a5-30-01-battery-low")
        for supply, state, is_open, low in (
            (120, 195, False, True),
            (121, 196, True, False),
        ):
            for entity in (contact, battery):
                entity.value_changed(bs4(0, supply, state, 0x08))
            self.assertIs(contact.is_on, is_open)
            self.assertIs(battery.is_on, low)
        contact.value_changed(bs4(0, 0, 0, 0x00))  # teach-in telegram
        self.assertIs(contact.is_on, True)


if __name__ == "__main__":
    unittest.main()
