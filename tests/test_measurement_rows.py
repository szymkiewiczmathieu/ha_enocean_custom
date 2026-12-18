"""Automatic power/energy sensor rows for metering D2-01 actuators (2.19.0).

A D2-01 TYPE that reports energy or power *on query* (EEP 2.6.7 capability
table, pp. 131-132) only ever answers a CMD 0x6 this integration sends, and the
answer only reaches a ``powersensor`` sensor row on the same sender. 2.19.0
creates that row automatically next to the switch row an association proves,
and offers it in the device reconfigure flow for devices associated earlier.
The row has exactly the shape of the one the maintainer's installation held
for its metering plug before 2.19.0, so its two sensors keep their unique_ids.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

try:  # The bare unit-test environment has no Home Assistant installed.
    from custom_components.enocean_custom.d2_01 import (
        d2_01_targets,
        is_measurement_row,
        measurement_companion_rows,
        measurement_row_collides,
    )
    from custom_components.enocean_custom.identity import (
        additive_ui_device_entity_identities,
        ui_device_entity_identities,
    )
    from custom_components.enocean_custom.schema import UI_DEVICE_SCHEMA
    from custom_components.enocean_custom.subentry_flow import (
        CONF_ENABLE_METERING,
        _reconfigure_schema,
    )

    HA_AVAILABLE = True
except ModuleNotFoundError:  # pragma: no cover - exercised by bare CI env
    HA_AVAILABLE = False

SENDER = [0x05, 0x8F, 0x22, 0x33]
OTHER = [0x05, 0x8F, 0x22, 0x34]
SENDER_INT = 0x058F2233
ENTRY_ID = "entry-under-test"


def _metadata(eep, **extra):
    metadata = {
        "sender_id": SENDER,
        "eep_source": "radio_declared",
        "evidence": "exact",
        "manufacturer_id": 0x046,
        "support": "supported",
        **extra,
    }
    if eep is not None:
        metadata["eep"] = eep
    return metadata


def _switch(eep="D2-01-0B", *, channel=0, sender=SENDER, switch_type="default"):
    return UI_DEVICE_SCHEMA(
        {
            "id": sender,
            "platform": "switch",
            "name": "Bedside lamp",
            "channel": channel,
            "switch_type": switch_type,
            "radio_metadata": _metadata(eep, sender_id=sender),
        }
    )


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant not installed")
class CompanionRowTests(unittest.TestCase):
    def test_metering_type_gets_one_powersensor_row_shaped_like_the_live_one(self):
        switch = _switch("D2-01-0B")
        companions = measurement_companion_rows(switch, [switch])
        self.assertEqual(len(companions), 1)
        row = companions[0]
        # The shape of the row the maintainer's ASP-2-1-01 already had: id,
        # platform sensor, device_class powersensor, same name/channel/metadata
        # as the switch, every other field at its schema default.
        self.assertEqual(row["id"], SENDER)
        self.assertEqual(row["platform"], "sensor")
        self.assertEqual(row["device_class"], "powersensor")
        self.assertEqual(row["name"], switch["name"])
        self.assertEqual(row["channel"], switch["channel"])
        self.assertEqual(row["radio_metadata"], switch["radio_metadata"])
        self.assertIsNot(row["radio_metadata"], switch["radio_metadata"])
        self.assertEqual(row, UI_DEVICE_SCHEMA(dict(row)), "already validated")
        self.assertEqual(
            ui_device_entity_identities(row),
            (
                ("sensor", f"{SENDER_INT}-powersensor"),
                ("sensor", f"{SENDER_INT}-energy"),
            ),
        )
        self.assertEqual(
            additive_ui_device_entity_identities(row),
            (("sensor", f"{SENDER_INT}-a5_12_01_energy"),),
        )

    def test_the_row_enables_the_measurement_queries_of_its_switch(self):
        switch = _switch("D2-01-0B")
        before = d2_01_targets([switch])[0]
        self.assertEqual((before.query_energy, before.query_power), (False, False))
        after = d2_01_targets([switch, *measurement_companion_rows(switch, [switch])])
        self.assertEqual(len(after), 1)
        self.assertEqual((after[0].query_energy, after[0].query_power), (True, True))

    def test_types_without_measurement_on_query_get_nothing(self):
        for eep in ("D2-01-0A", "D2-01-12", "D2-01-01", "D2-01-15", "F6-02-01", None):
            with self.subTest(eep=eep):
                switch = _switch(eep)
                self.assertEqual(measurement_companion_rows(switch, [switch]), [])

    def test_d2_01_08_energy_and_power_also_qualifies(self):
        switch = _switch("D2-01-08")
        self.assertEqual(len(measurement_companion_rows(switch, [switch])), 1)

    def test_rps_rows_and_other_platforms_get_nothing(self):
        rps = _switch("D2-01-0B", switch_type="RPS")
        self.assertEqual(measurement_companion_rows(rps, [rps]), [])
        sensor = UI_DEVICE_SCHEMA(
            {
                "id": SENDER,
                "platform": "sensor",
                "name": "Meter",
                "device_class": "powersensor",
                "radio_metadata": _metadata("D2-01-0B"),
            }
        )
        self.assertEqual(measurement_companion_rows(sensor, [sensor]), [])
        cover = UI_DEVICE_SCHEMA(
            {"id": SENDER, "platform": "cover", "name": "Blind", "channel": 0}
        )
        self.assertEqual(measurement_companion_rows(cover, [cover]), [])

    def test_an_existing_powersensor_row_of_the_sender_blocks_a_duplicate(self):
        switch = _switch("D2-01-0B")
        existing = measurement_companion_rows(switch, [switch])[0]
        self.assertEqual(measurement_companion_rows(switch, [switch, existing]), [])
        # Another sender's meter changes nothing for this one.
        other = dict(existing, id=OTHER)
        self.assertEqual(len(measurement_companion_rows(switch, [switch, other])), 1)
        # A non-metering sensor row on the sender does not count as the meter.
        temperature = UI_DEVICE_SCHEMA(
            {
                "id": SENDER,
                "platform": "sensor",
                "name": "Room",
                "device_class": "temperature",
            }
        )
        self.assertEqual(
            len(measurement_companion_rows(switch, [switch, temperature])), 1
        )

    def test_companion_follows_the_switch_channel(self):
        switch = _switch("D2-01-0B", channel=1)
        self.assertEqual(measurement_companion_rows(switch, [switch])[0]["channel"], 1)

    def test_malformed_rows_are_tolerated(self):
        self.assertEqual(measurement_companion_rows({}, []), [])
        self.assertEqual(
            measurement_companion_rows(
                {"platform": "switch", "id": "not-a-list", "name": "x"}, []
            ),
            [],
        )
        switch = _switch("D2-01-0B")
        self.assertEqual(
            len(measurement_companion_rows(switch, [{"platform": "sensor"}, {}])), 1
        )


class _Registry:
    """The two entity-registry lookups the collision check uses."""

    def __init__(self, owners: dict[tuple[str, str], str | None]) -> None:
        self._owners = owners

    def async_get_entity_id(self, platform, domain, unique_id):
        assert domain == "enocean_custom"
        return (
            f"{platform}.{unique_id}" if (platform, unique_id) in self._owners else None
        )

    def async_get(self, entity_id):
        platform, unique_id = entity_id.split(".", 1)
        return SimpleNamespace(config_entry_id=self._owners[(platform, unique_id)])


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant not installed")
class MeasurementRowCollisionTests(unittest.TestCase):
    """When the sensor row may join its switch, and when it may not."""

    def setUp(self):
        self.switch = _switch("D2-01-0B")
        self.meter = measurement_companion_rows(self.switch, [self.switch])[0]

    def collides(self, other_rows, owners=None):
        return measurement_row_collides(
            self.meter, other_rows, _Registry(owners or {}), ENTRY_ID
        )

    def test_free_identities_do_not_collide(self):
        self.assertTrue(is_measurement_row(self.meter))
        self.assertFalse(self.collides([self.switch]))

    def test_an_entity_another_row_creates_collides(self):
        self.assertTrue(self.collides([self.switch, dict(self.meter)]))
        # The additive A5-12-01 counter of a power sensor row counts too.
        self.assertEqual(
            additive_ui_device_entity_identities(self.meter),
            (("sensor", f"{SENDER_INT}-a5_12_01_energy"),),
        )

    def test_entities_this_entry_left_behind_are_reattached_not_refused(self):
        for key in ("powersensor", "energy", "a5_12_01_energy"):
            with self.subTest(key=key):
                owners = {("sensor", f"{SENDER_INT}-{key}"): ENTRY_ID}
                self.assertFalse(self.collides([self.switch], owners))
        everything = {
            ("sensor", f"{SENDER_INT}-{key}"): ENTRY_ID
            for key in ("powersensor", "energy", "a5_12_01_energy")
        }
        self.assertFalse(self.collides([self.switch], everything))

    def test_an_entity_of_another_owner_collides(self):
        for owner in (None, "another-entry"):
            with self.subTest(owner=owner):
                owners = {("sensor", f"{SENDER_INT}-energy"): owner}
                self.assertTrue(self.collides([self.switch], owners))

    def test_other_senders_never_interfere(self):
        other_switch = _switch("D2-01-0B", sender=OTHER)
        other_meter = measurement_companion_rows(other_switch, [other_switch])[0]
        owners = {("sensor", f"{0x058F2234}-powersensor"): None}
        self.assertFalse(
            self.collides([self.switch, other_switch, other_meter], owners)
        )


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant not installed")
class ReconfigureSchemaTests(unittest.TestCase):
    def test_metering_checkbox_is_optional_off_and_only_offered_on_request(self):
        plain = _reconfigure_schema("Lamp", {}, ())
        self.assertNotIn(CONF_ENABLE_METERING, {str(key) for key in plain.schema})
        offered = _reconfigure_schema("Lamp", {}, (), offer_metering=True)
        marker = next(key for key in offered.schema if key == CONF_ENABLE_METERING)
        self.assertIs(marker.default(), False)
        # Submitting the form without touching the box keeps the device as is.
        self.assertIs(offered({"name": "Lamp"})[CONF_ENABLE_METERING], False)
        self.assertIs(
            offered({"name": "Lamp", CONF_ENABLE_METERING: True})[CONF_ENABLE_METERING],
            True,
        )


if __name__ == "__main__":
    unittest.main()
