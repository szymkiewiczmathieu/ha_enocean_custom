"""The add-device forms: every choice is worded, and nothing is promised."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
COMPONENT = ROOT / "custom_components/enocean_custom"
LANGUAGES = (
    "strings.json",
    "translations/fr.json",
    "translations/de.json",
    "translations/nl.json",
)
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
# Selector option keys are validated by hassfest: lowercase, no doubled or
# leading/trailing separator.
_OPTION_KEY = re.compile(r"^(?!.+[_-]{2})(?![_-])[a-z0-9-_]+(?<![_-])$")
# Binary sensor classes of the oldest supported Home Assistant (2026.7).
BINARY_CLASSES_2026_7 = {
    "battery",
    "battery_charging",
    "carbon_monoxide",
    "cold",
    "connectivity",
    "door",
    "garage_door",
    "gas",
    "heat",
    "light",
    "lock",
    "moisture",
    "motion",
    "moving",
    "occupancy",
    "opening",
    "plug",
    "power",
    "presence",
    "problem",
    "running",
    "safety",
    "smoke",
    "sound",
    "tamper",
    "update",
    "vibration",
    "window",
}

try:
    from homeassistant.const import CONF_DEVICE_CLASS, CONF_PLATFORM

    from custom_components.enocean_custom.const import UI_DEVICE_PLATFORMS
    from custom_components.enocean_custom.device_form import (
        BINARY_SENSOR_CLASS_TRANSLATION_KEY,
        PLATFORM_TRANSLATION_KEY,
        SENSOR_CLASS_TRANSLATION_KEY,
        device_details_schema,
        device_form_schema,
    )
    from custom_components.enocean_custom.device_intelligence import flow_placeholders
    from custom_components.enocean_custom.identity import GENERIC_SENSOR_DEVICE_CLASS
    from custom_components.enocean_custom.sensor import SENSOR_TYPES
    from custom_components.enocean_custom.subentry_flow import _user_schema

    HA_AVAILABLE = True
except ModuleNotFoundError:  # pragma: no cover - bare unit-test environments
    HA_AVAILABLE = False


def _documents() -> dict[str, dict]:
    return {
        name: json.loads((COMPONENT / name).read_text(encoding="utf-8"))
        for name in LANGUAGES
    }


def _field(schema, name):
    """Return the selector config stored under one field of a form schema."""
    for key, value in schema.schema.items():
        if str(key) == name:
            return value.config
    raise AssertionError(f"field {name} is not in the form")


class FormTextTests(unittest.TestCase):
    """What the forms say, in the four shipped languages."""

    def test_every_language_words_the_same_choices(self):
        documents = _documents()
        reference = documents["strings.json"]["selector"]
        for name in (
            "device_platform",
            "binary_sensor_device_class",
            "sensor_device_class",
        ):
            expected = set(reference[name]["options"])
            for language, document in documents.items():
                options = document["selector"][name]["options"]
                self.assertEqual(set(options), expected, f"{language}:{name}")
                for key, label in options.items():
                    self.assertRegex(key, _OPTION_KEY, f"{language}:{name}")
                    self.assertTrue(label.strip(), f"{language}:{name}:{key}")

    def test_a_platform_label_says_what_the_device_is_and_keeps_the_platform(self):
        """Beginners read the words, experts still find the entity domain."""
        for language, document in _documents().items():
            options = document["selector"]["device_platform"]["options"]
            for platform, label in options.items():
                self.assertTrue(label.endswith(f"({platform})"), f"{language}: {label}")
                self.assertGreater(
                    len(label), len(platform) + 8, f"{language}: {label}"
                )

    def test_translated_platform_labels_differ_from_english(self):
        documents = _documents()
        english = documents["strings.json"]["selector"]["device_platform"]["options"]
        for language in LANGUAGES[1:]:
            options = documents[language]["selector"]["device_platform"]["options"]
            for platform, label in options.items():
                self.assertNotEqual(label, english[platform], f"{language}:{platform}")

    def test_binary_sensor_classes_cover_the_oldest_supported_release(self):
        for language, document in _documents().items():
            options = document["selector"]["binary_sensor_device_class"]["options"]
            self.assertLessEqual(BINARY_CLASSES_2026_7, set(options), language)

    def test_forms_keep_the_placeholders_of_the_english_text(self):
        documents = _documents()
        english = documents["strings.json"]
        for section, step in (
            ("options", "device_form"),
            ("options", "device_details"),
            ("options", "qr_code"),
            ("config_subentries", "user"),
            ("config_subentries", "details"),
        ):
            for language, document in documents.items():
                if section == "options":
                    reference = english["options"]["step"][step]
                    text = document["options"]["step"][step]
                else:
                    reference = english["config_subentries"]["device"]["step"][step]
                    text = document["config_subentries"]["device"]["step"][step]
                self.assertEqual(
                    set(_PLACEHOLDER.findall(text["description"])),
                    set(_PLACEHOLDER.findall(reference["description"])),
                    f"{language}:{step}",
                )
                self.assertEqual(
                    set(text.get("data_description", {})),
                    set(reference.get("data_description", {})),
                    f"{language}:{step}",
                )

    def test_the_form_that_follows_a_capture_leads_with_the_signal(self):
        """The signal is what tells a neighbour's device from one's own."""
        for language, document in _documents().items():
            text = document["options"]["step"]["device_form"]["description"]
            lead = text.split("\n\n")[0]
            self.assertIn("{captured_id}", lead, language)
            self.assertIn("{radio_rssi}", lead, language)
            self.assertIn("-85", text, language)
            # Technical facts stay, after the part meant for everyone.
            self.assertGreater(text.index("{radio_eep}"), text.index("-85"), language)

    def test_a_configuration_only_form_never_claims_a_pairing(self):
        """Adding by ID configures Home Assistant; it pairs nothing."""
        documents = _documents()
        claims = {
            "strings.json": ("Nothing is paired here", "does not pair"),
            "translations/fr.json": ("Rien n'est appairé ici", "elle n'appaire pas"),
            "translations/de.json": ("Hier wird nichts gekoppelt", "Er koppelt kein"),
            "translations/nl.json": ("Hier wordt niets gekoppeld", "hij koppelt geen"),
        }
        for language, (in_add_form, in_id_form) in claims.items():
            document = documents[language]
            add_form = document["config_subentries"]["device"]["step"]["user"]
            self.assertIn(in_add_form, add_form["description"], language)
            id_form = document["options"]["step"]["qr_code"]
            self.assertIn(in_id_form, id_form["description"], language)

    def test_an_identity_collision_says_nothing_was_changed(self):
        documents = _documents()
        for language, document in documents.items():
            in_options = document["options"]["error"]["unique_id_exists"]
            in_add_form = document["config_subentries"]["device"]["error"][
                "unique_id_exists"
            ]
            self.assertEqual(in_options, in_add_form, language)
        self.assertIn(
            "Nothing was changed",
            documents["strings.json"]["options"]["error"]["unique_id_exists"],
        )
        self.assertIn(
            "Rien n'a été modifié",
            documents["translations/fr.json"]["options"]["error"]["unique_id_exists"],
        )


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant not installed")
class FormSelectorTests(unittest.TestCase):
    """The forms ask Home Assistant to translate their choices."""

    def setUp(self) -> None:
        self.strings = _documents()["strings.json"]

    def test_every_form_that_asks_for_the_type_uses_the_translated_chooser(self):
        schemas = {
            "captured": device_form_schema(None),
            "captured, after a refused submit": device_form_schema(
                None, pending_platform="switch", pending_name="Relay"
            ),
            "add device": _user_schema(None),
        }
        labels = self.strings["selector"][PLATFORM_TRANSLATION_KEY]["options"]
        for name, schema in schemas.items():
            config = _field(schema, CONF_PLATFORM)
            self.assertEqual(config["translation_key"], PLATFORM_TRANSLATION_KEY, name)
            # The stored values are still the platforms, in the same order.
            self.assertEqual(config["options"], list(UI_DEVICE_PLATFORMS), name)
            self.assertEqual(set(config["options"]), set(labels), name)

    def test_binary_sensor_classes_are_translated_and_stay_optional(self):
        schema = device_details_schema(
            "binary_sensor", suggested_sender_id="", declared_eep=None
        )
        config = _field(schema, CONF_DEVICE_CLASS)
        self.assertEqual(config["translation_key"], BINARY_SENSOR_CLASS_TRANSLATION_KEY)
        labels = self.strings["selector"][BINARY_SENSOR_CLASS_TRANSLATION_KEY][
            "options"
        ]
        # A class without a label would be shown as its identifier. If this
        # fails after a Home Assistant upgrade, a new class needs its four
        # labels in strings.json and translations/.
        self.assertLessEqual(set(config["options"]), set(labels))
        # A wall switch has no class: the field must accept being left empty.
        self.assertEqual(schema({}), {})

    def test_sensor_classes_are_all_worded(self):
        schema = device_details_schema(
            "sensor", suggested_sender_id="", declared_eep=None
        )
        config = _field(schema, CONF_DEVICE_CLASS)
        self.assertEqual(config["translation_key"], SENSOR_CLASS_TRANSLATION_KEY)
        self.assertEqual(
            config["options"], [*SENSOR_TYPES, GENERIC_SENSOR_DEVICE_CLASS]
        )
        labels = self.strings["selector"][SENSOR_CLASS_TRANSLATION_KEY]["options"]
        self.assertEqual(set(config["options"]), set(labels))

    def test_the_add_device_details_only_use_placeholders_the_flow_supplies(self):
        supplied = {"captured_id", "name", "platform", *flow_placeholders(None)}
        text = self.strings["config_subentries"]["device"]["step"]["details"]
        self.assertLessEqual(set(_PLACEHOLDER.findall(text["description"])), supplied)
        options_text = self.strings["options"]["step"]["device_details"]
        self.assertLessEqual(
            set(_PLACEHOLDER.findall(options_text["description"])),
            {"captured_id", "name"},
        )


if __name__ == "__main__":
    unittest.main()
