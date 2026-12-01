import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "companion"))
import store as store_module  # noqa: E402

RUNTIME = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "companion" / "runtime"

POOL = {"id": "living_lights", "name": "Living lights", "target": {"area_id": ["living_room"]}, "domains": ["light"]}
AUTOMATION = {
    "name": "Lights off at night",
    "triggers": [{"type": "time", "at": "23:30"}],
    "conditions": [{"type": "state", "target": {"pool_id": ["living_lights"]}, "states": ["on"]}],
    "actions": [{"type": "service", "service": "light.turn_off", "target": {"pool_id": ["living_lights"]}}],
}


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = store_module.Store(pathlib.Path(self.tmp.name) / "companion", RUNTIME)
        self.store.ensure_folders()

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_validates_and_refuses_unknown_pools(self):
        problems, _ = self.store.save("automation", AUTOMATION)
        self.assertIn("Condition 1: there is no pool 'living_lights'.", problems)
        self.assertEqual([], self.store.save("pool", POOL)[0])
        self.assertEqual([], self.store.save("automation", AUTOMATION)[0])

    def test_duplicate_ids_are_refused_unless_editing(self):
        self.store.save("pool", POOL)
        self.assertIn("already exists", self.store.save("pool", POOL)[0][0])
        self.assertEqual([], self.store.save("pool", POOL, original_id="living_lights")[0])

    def test_a_pool_in_use_cannot_be_deleted(self):
        self.store.save("pool", POOL)
        self.store.save("automation", AUTOMATION)
        self.assertIn("Lights off at night", self.store.delete("pool", "living_lights")[0])
        self.store.delete("automation", "lights_off_at_night")
        self.assertEqual([], self.store.delete("pool", "living_lights"))

    def test_export_includes_pools_and_imports_cleanly_elsewhere(self):
        self.store.save("pool", POOL)
        self.store.save("automation", AUTOMATION)
        text = self.store.export_text("automation", "lights_off_at_night")
        other = store_module.Store(pathlib.Path(self.tmp.name) / "other", RUNTIME)
        other.ensure_folders()
        imported, problems = other.import_text(text)
        self.assertEqual([], problems)
        self.assertEqual(["pool Living lights", "automation Lights off at night"], imported)

    def test_importing_an_identical_pool_reuses_it(self):
        self.store.save("pool", POOL)
        self.store.save("automation", AUTOMATION)
        imported, problems = self.store.import_text(self.store.export_text("automation", "lights_off_at_night"))
        self.assertEqual([], problems)
        self.assertEqual(["automation Lights off at night"], imported)
        self.assertEqual(["living_lights"], [p["id"] for p in self.store.list_pools()])
        self.assertEqual(2, len(self.store.list_automations()))

    def test_importing_a_different_pool_with_the_same_id_renames_it_for_the_automation(self):
        self.store.save("pool", POOL)
        self.store.save("automation", AUTOMATION)
        text = self.store.export_text("automation", "lights_off_at_night").replace("living_room", "kitchen")
        imported, problems = self.store.import_text(text)
        self.assertEqual([], problems)
        self.assertEqual({"living_lights", "living_lights_2"}, {p["id"] for p in self.store.list_pools()})
        copy = self.store.get("automation", "lights_off_at_night_2")
        self.assertEqual(["living_lights_2"], copy["actions"][0]["target"]["pool_id"])
        self.assertEqual(["living_lights_2"], copy["conditions"][0]["target"]["pool_id"])

    def test_deploy_copies_the_runtime_and_generates_enabled_automations(self):
        self.store.save("pool", POOL)
        self.store.save("automation", AUTOMATION)
        self.store.save("automation", {**AUTOMATION, "name": "Disabled one", "enabled": False})
        result = self.store.deploy("test")
        self.assertIsNone(result.error)
        self.assertTrue((self.store.runtime / "Companion" / "Runtime" / "CompanionAutomation.cs").exists())
        generated = sorted(p.name for p in self.store.generated.iterdir())
        self.assertEqual(["Pools.cs", "lights_off_at_night.cs"], generated)
        self.assertIn('pools["living_lights"]', (self.store.generated / "Pools.cs").read_text())
        self.assertEqual([], self.store.deploy("again").changed)  # nothing changed the second time

    def test_deploy_reports_problems_instead_of_generating(self):
        (self.store.automations / "broken.yaml").write_text("name: Broken\ntriggers: []\nactions: []\n")
        result = self.store.deploy("test")
        self.assertIn("broken", result.problems)
        self.assertFalse((self.store.generated / "broken.cs").exists())


if __name__ == "__main__":
    unittest.main()
