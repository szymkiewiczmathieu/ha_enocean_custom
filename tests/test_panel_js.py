"""Syntax and pure-logic checks for the dependency-free admin panel."""

from __future__ import annotations

import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
PANEL_JS = (
    ROOT / "custom_components" / "enocean_custom" / "www" / "enocean-custom-panel.js"
)
LOGIC_TEST = ROOT / "tests" / "panel_logic_test.cjs"
NODE = shutil.which("node")


class PanelSourceTests(unittest.TestCase):
    def test_panel_has_no_remote_assets_or_unsafe_data_html(self):
        source = PANEL_JS.read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", source)
        self.assertNotIn("outerHTML", source)
        self.assertNotIn("fetch(", source)
        self.assertNotIn("@import", source)
        # The W3C SVG namespace is an identifier, not a fetched asset.
        asset_source = source.replace("http://www.w3.org/2000/svg", "")
        self.assertNotIn("http://", asset_source)
        self.assertNotIn("https://", asset_source)
        self.assertIn("attachShadow", source)

    def test_panel_never_builds_markup_or_code_from_strings(self):
        source = PANEL_JS.read_text(encoding="utf-8")
        for sink in (
            "insertAdjacentHTML",
            "document.write",
            "DOMParser",
            "createContextualFragment",
            "srcdoc",
            "eval(",
            "new Function",
            'setAttribute("on',
            "javascript:",
        ):
            with self.subTest(sink=sink):
                self.assertNotIn(sink, source)

    def test_panel_never_starts_radio_learning(self):
        # Issue #14: navigation and Adopt opened a hidden 60-second learn
        # window through the learn action. The panel has no service call left.
        source = PANEL_JS.read_text(encoding="utf-8")
        self.assertNotIn("callService", source)
        self.assertNotIn('"learn"', source)

    def test_panel_words_backend_refusals_exactly_as_the_backend_does(self):
        # The panel shows a refusal in the user's language from its code. Its
        # English table must stay the backend's own text, so reading the code
        # or the message gives the same sentence.
        import ast

        source = PANEL_JS.read_text(encoding="utf-8")
        backend = (PANEL_JS.parents[1] / "panel.py").read_text(encoding="utf-8")
        tree = ast.parse(backend)
        refusals = next(
            ast.literal_eval(node.value)
            for node in ast.walk(tree)
            if isinstance(node, ast.AnnAssign)
            and getattr(node.target, "id", "") == "_ADOPT_REFUSALS"
        )
        self.assertEqual(
            set(refusals),
            {"invalid_sender", "sender_not_observed", "sender_already_configured"},
        )
        refusals["gateway_not_loaded"] = "The EnOcean gateway is not loaded"
        self.assertEqual(backend.count('"The EnOcean gateway is not loaded"'), 3)
        english = source[source.index("  en: {") : source.index("  fr: {")]
        for code, message in refusals.items():
            with self.subTest(code=code):
                self.assertIn(f'"refused.{code}": "{message}",', english)
                self.assertIn(f'"{code}"', source[: source.index("const STRINGS")])

    def test_panel_only_talks_to_its_three_admin_commands(self):
        source = PANEL_JS.read_text(encoding="utf-8")
        commands = set(re.findall(r'"(enocean_custom/[a-z_/]+)"', source))
        self.assertEqual(
            commands,
            {
                "enocean_custom/panel",
                "enocean_custom/telegram_stream/subscribe",
                "enocean_custom/adopt",
            },
        )
        # Reading and subscribing are the only calls besides Adopt.
        self.assertEqual(source.count("callWS("), 2)
        self.assertEqual(source.count("subscribeMessage("), 1)
        self.assertNotIn("callApi", source)
        self.assertNotIn("sendMessage", source)


@unittest.skipUnless(NODE, "Node.js not installed")
class PanelJavaScriptTests(unittest.TestCase):
    def test_javascript_syntax(self):
        self.assertIsNotNone(NODE)
        assert NODE is not None
        result = subprocess.run(
            [NODE, "--check", str(PANEL_JS)],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_pure_panel_helpers(self):
        self.assertIsNotNone(NODE)
        assert NODE is not None
        result = subprocess.run(
            [NODE, str(LOGIC_TEST)],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PANEL_LOGIC_OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
