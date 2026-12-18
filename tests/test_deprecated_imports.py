"""Guard against Home Assistant constants that are deprecated or removed.

Home Assistant keeps a deprecated constant importable for a year behind a
``_DEPRECATED_<NAME>`` alias and logs a warning on every use; once removed,
the import fails and the integration no longer loads. This test parses every
``from homeassistant... import`` in the integration and fails when the
installed Home Assistant marks one of the imported names as deprecated, plus
a static list of names known to be deprecated in versions newer than the ones
the CI installs.
"""

from __future__ import annotations

import ast
import importlib
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "custom_components" / "enocean_custom"

# Deprecated in Home Assistant 2026.12, removed in 2027.12.
KNOWN_DEPRECATED = {("homeassistant.const", "ATTR_MANUFACTURER")}


def _ha_imports():
    for path in sorted(PACKAGE.rglob("*.py")):
        if "enocean_library" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.startswith("homeassistant")
            ):
                for alias in node.names:
                    yield path.name, node.module, alias.name


class DeprecatedImportsTest(unittest.TestCase):
    def test_no_known_deprecated_import(self) -> None:
        found = [
            (file, module, name)
            for file, module, name in _ha_imports()
            if (module, name) in KNOWN_DEPRECATED
        ]
        self.assertEqual(found, [])

    def test_no_import_flagged_deprecated_by_installed_ha(self) -> None:
        try:
            importlib.import_module("homeassistant.const")
        except ImportError:
            self.skipTest("Home Assistant is not installed")
        found = []
        for file, module, name in _ha_imports():
            try:
                mod = importlib.import_module(module)
            except ImportError:
                continue
            if hasattr(mod, f"_DEPRECATED_{name}"):
                found.append((file, module, name))
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
