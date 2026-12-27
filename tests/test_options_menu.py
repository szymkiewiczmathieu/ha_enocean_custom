"""The Configure menu: short, grouped, and nothing lost one level down."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
COMPONENT = ROOT / "custom_components/enocean_custom"
LANGUAGES = (
    "strings.json",
    "translations/fr.json",
    "translations/de.json",
    "translations/nl.json",
)
SUBMENUS = ("add_device", "troubleshoot", "preferences")
# Every entry of the flat 2.19.0 menu, which must all stay reachable.
ENTRIES_2_19 = {
    "learn",
    "qr_code",
    "pair_actuator",
    "commission_existing",
    "ute_discover",
    "radio_probe",
    "ubiwizz_repeater",
    "declare_profile",
    "manage",
    "settings",
    "actuators",
    "simulation",
}

try:
    from homeassistant.config_entries import ConfigEntries, ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.data_entry_flow import FlowResultType

    from custom_components.enocean_custom.const import DOMAIN
    from custom_components.enocean_custom.options_flow import EnOceanOptionsFlow

    HA_AVAILABLE = True
except ModuleNotFoundError:  # pragma: no cover - bare unit-test environments
    HA_AVAILABLE = False


def _documents() -> dict[str, dict]:
    return {
        name: json.loads((COMPONENT / name).read_text(encoding="utf-8"))
        for name in LANGUAGES
    }


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant not installed")
class OptionsMenuTests(unittest.IsolatedAsyncioTestCase):
    """Walk the real menu steps of the options flow."""

    async def asyncSetUp(self) -> None:
        self._config_dir = TemporaryDirectory()
        self.hass = HomeAssistant(self._config_dir.name)
        self.hass.config_entries = ConfigEntries(self.hass, {})
        self.entry = ConfigEntry(
            data={"device": "/dev/test"},
            discovery_keys=MappingProxyType({}),
            domain=DOMAIN,
            minor_version=1,
            options={},
            source="user",
            subentries_data=None,
            title="EnOcean",
            unique_id=None,
            version=1,
        )
        self.hass.config_entries._entries[self.entry.entry_id] = self.entry

    async def asyncTearDown(self) -> None:
        await self.hass.async_stop(force=True)
        self._config_dir.cleanup()

    def _flow(self) -> EnOceanOptionsFlow:
        flow = EnOceanOptionsFlow()
        flow.hass = self.hass
        flow.handler = self.entry.entry_id
        return flow

    async def _menu(self, step: str) -> list[str]:
        result = await getattr(self._flow(), f"async_step_{step}")()
        self.assertEqual(result["type"], FlowResultType.MENU)
        self.assertEqual(result["step_id"], step)
        return list(result["menu_options"])

    async def test_main_menu_is_short_and_starts_with_adding(self) -> None:
        options = await self._menu("init")
        self.assertEqual(
            options, ["add_device", "troubleshoot", "manage", "preferences"]
        )

    async def test_every_entry_is_reachable_exactly_once(self) -> None:
        reachable = [
            option for option in await self._menu("init") if option not in SUBMENUS
        ]
        for submenu in SUBMENUS:
            reachable += [
                option for option in await self._menu(submenu) if option != "init"
            ]
        self.assertEqual(sorted(reachable), sorted(ENTRIES_2_19 | {"plug_settings"}))

    async def test_each_submenu_ends_with_the_way_back(self) -> None:
        for submenu in SUBMENUS:
            options = await self._menu(submenu)
            self.assertEqual(options[-1], "init", submenu)
            self.assertNotIn(submenu, options)

    async def test_add_menu_lists_the_radio_silent_ways_first(self) -> None:
        options = await self._menu("add_device")
        self.assertEqual(options[:2], ["learn", "qr_code"])

    async def test_every_menu_option_is_a_real_step(self) -> None:
        flow = self._flow()
        for menu in ("init", *SUBMENUS):
            for option in await self._menu(menu):
                self.assertTrue(
                    callable(getattr(flow, f"async_step_{option}", None)),
                    f"{menu} -> {option}",
                )


class OptionsMenuTextTests(unittest.TestCase):
    """Every menu entry is labelled and explained in every language."""

    def test_labels_and_explanations_exist_in_every_language(self) -> None:
        expected = {
            "init": {
                "add_device",
                "troubleshoot",
                "manage",
                "preferences",
                "import_yaml",
            },
            "add_device": {
                "learn",
                "qr_code",
                "ute_discover",
                "pair_actuator",
                "commission_existing",
                "init",
            },
            "troubleshoot": {
                "declare_profile",
                "radio_probe",
                "ubiwizz_repeater",
                "init",
            },
            "preferences": {
                "settings",
                "actuators",
                "plug_settings",
                "simulation",
                "init",
            },
        }
        for name, document in _documents().items():
            steps = document["options"]["step"]
            for menu, options in expected.items():
                with self.subTest(language=name, menu=menu):
                    step = steps[menu]
                    self.assertTrue(step["title"].strip())
                    self.assertEqual(set(step["menu_options"]), options)
                    # "Back" needs no explanation; everything else has one.
                    self.assertEqual(
                        set(step["menu_option_descriptions"]),
                        options - {"init"} if menu != "init" else options,
                    )
                    for text in (
                        *step["menu_options"].values(),
                        *step["menu_option_descriptions"].values(),
                    ):
                        self.assertTrue(text.strip())

    def test_main_menu_labels_stay_short(self) -> None:
        for name, document in _documents().items():
            for key, label in document["options"]["step"]["init"][
                "menu_options"
            ].items():
                self.assertLessEqual(len(label), 40, f"{name}: {key}")

    def test_no_text_cites_a_menu_label_that_no_longer_exists(self) -> None:
        english = _documents()["strings.json"]
        removed = (
            "Declare the profile of an existing device",
            "Manage UI devices",
            'Add via QR code"',
            "Associate a module through its UTE request",
            "Configure → Availability",
            "Configure → Simulated",
            "Configure → D2-01",
        )
        text = json.dumps(
            {key: value for key, value in english.items() if key != "options"}
            | {
                "abort": english["options"]["abort"],
                "error": english["options"]["error"],
            },
            ensure_ascii=False,
        )
        for label in removed:
            self.assertNotIn(label, text)


if __name__ == "__main__":
    unittest.main()
