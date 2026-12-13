"""Companion's copy of ha-panel-kit is a release, unchanged: change the kit in its own repo, then sync it here."""

import hashlib
import json
import pathlib
import re
import unittest

PACKAGE = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "companion"
KIT = PACKAGE / "frontend" / "kit"


def digest(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()  # line endings ignored


def where(rel: str) -> pathlib.Path:
    return PACKAGE / rel[3:] if rel.startswith("py/") else KIT / rel


class KitTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((KIT / "MANIFEST.json").read_text(encoding="utf-8"))

    def test_the_kit_copy_is_unchanged(self):
        for rel, expected in self.manifest["files"].items():
            with self.subTest(rel):
                self.assertTrue(where(rel).is_file(), f"missing {rel}")
                self.assertEqual(expected, digest(where(rel)), f"{rel} was changed here: change ha-panel-kit and sync instead")
        listed = {where(rel) for rel in self.manifest["files"]}
        extra = [p for p in (KIT / "js").glob("*") if p not in listed]
        self.assertEqual([], extra, "files in frontend/kit/js that are not in the kit release")

    def test_the_panel_imports_this_kit_version(self):
        panel = (PACKAGE / "frontend" / "companion-panel.js").read_text(encoding="utf-8")
        self.assertEqual({self.manifest["version"]}, set(re.findall(r"kit/js/index\.js\?v=([0-9.]+)", panel)))


if __name__ == "__main__":
    unittest.main()
