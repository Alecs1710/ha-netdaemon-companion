import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "companion"))
import generator  # noqa: E402


def automation(**overrides):
    d = {
        "name": "Porch light",
        "triggers": [{"type": "state", "target": {"entity_id": ["binary_sensor.door"]}, "to": "on"}],
        "actions": [{"type": "service", "service": "light.turn_on", "target": {"entity_id": ["light.porch"]}}],
    }
    d.update(overrides)
    return d


class ValidateTests(unittest.TestCase):
    def test_valid_automation_has_no_problems(self):
        self.assertEqual([], generator.validate(automation()))

    def test_missing_parts_are_explained(self):
        problems = generator.validate({"name": "", "triggers": [], "actions": []})
        self.assertIn("Give the automation a name.", problems)
        self.assertIn("Add at least one trigger under When.", problems)
        self.assertIn("Add at least one action under Then.", problems)

    def test_bad_values_are_reported_per_step(self):
        problems = generator.validate(automation(
            triggers=[{"type": "number", "target": {"entity_id": ["sensor.x"]}, "above": 5, "below": 1},
                      {"type": "time", "at": "25:00"},
                      {"type": "state", "target": {}}],
            actions=[{"type": "service", "service": "turn on", "target": {"entity_id": ["light.ok", "bad"], "pool_id": ["nope"]}},
                     {"type": "delay", "seconds": 0}]), pools={"real_pool"})
        self.assertIn("Trigger 1: 'above' must be smaller than 'below'.", problems)
        self.assertIn("Trigger 2: enter a time like 07:30.", problems)
        self.assertIn("Trigger 3: choose what it applies to (entities, areas, devices, labels or pools).", problems)
        self.assertIn("Action 1: choose an action (like light.turn_on).", problems)
        self.assertIn("Action 1: 'bad' is not an entity id (like light.porch).", problems)
        self.assertIn("Action 1: there is no pool 'nope'.", problems)
        self.assertIn("Action 2: enter a duration longer than zero.", problems)

    def test_id_comes_from_the_name(self):
        self.assertEqual("washer_done_2", generator.normalize({"name": "Washer done #2!"})["id"])


class GenerateTests(unittest.TestCase):
    def test_strings_are_escaped(self):
        src = generator.generate(automation(name='He said "hi" \\ bye\nnow'))
        self.assertIn(r'"He said \"hi\" \\ bye\nnow"', src)

    def test_declares_reads_and_writes_for_the_map(self):
        src = generator.generate(automation())
        self.assertIn('reads: new string[] { "binary_sensor.door" }', src)
        self.assertIn('writes: new string[] { "light.porch" }', src)

    def test_conditions_are_all_evaluated(self):
        src = generator.generate(automation(conditions=[
            {"type": "state", "target": {"entity_id": ["input_boolean.a"]}, "states": ["on"]},
            {"type": "number", "target": {"area_id": ["salon"]}, "match": "all", "below": 3}]))
        self.assertIn("run.All(", src)
        self.assertIn('run.StateIs(Target.Of(entities: new string[] { "input_boolean.a" }), all: false, "on")', src)
        self.assertIn('run.NumberIn(Target.Of(areas: new string[] { "salon" }), all: true, above: null, below: 3.0)', src)

    def test_data_values_keep_their_types(self):
        src = generator.generate(automation(actions=[{
            "type": "service", "service": "light.turn_on", "target": {"entity_id": ["light.porch"]},
            "data": {"brightness_pct": 40, "transition": 2.5, "flash": False, "rgb_color": [1, 2, 3], "effect": None}}]))
        self.assertIn('["brightness_pct"] = 40', src)
        self.assertIn('["transition"] = 2.5', src)
        self.assertIn('["flash"] = false', src)
        self.assertIn('["rgb_color"] = new object?[] { 1, 2, 3 }', src)
        self.assertIn('["effect"] = null', src)

    def test_dry_run_and_app_id(self):
        src = generator.generate(automation(dry_run=True))
        self.assertIn("dryRun: true", src)
        self.assertIn('[NetDaemonApp(Id = "companion.porch_light")]', src)


class TargetAndPoolTests(unittest.TestCase):
    def test_legacy_entity_fields_become_targets(self):
        d = generator.normalize({"triggers": [{"type": "state", "entity": "light.a"}],
                                 "actions": [{"type": "service", "service": "light.turn_on", "targets": ["light.b"]}]})
        self.assertEqual({"entity_id": ["light.a"]}, d["triggers"][0]["target"])
        self.assertEqual({"entity_id": ["light.b"]}, d["actions"][0]["target"])

    def test_targets_with_areas_and_pools_are_generated_and_declared(self):
        src = generator.generate(automation(actions=[{"type": "service", "service": "light.turn_off",
                                                      "target": {"area_id": ["salon"], "pool_id": ["night"]}}]))
        self.assertIn('Target.Of(areas: new string[] { "salon" }, pools: new string[] { "night" })', src)
        self.assertIn('writes: new string[] { "area:salon", "pool:night" }', src)

    def test_duration_selector_values_are_seconds(self):
        src = generator.generate(automation(triggers=[{"type": "state", "target": {"entity_id": ["light.a"]},
                                                       "for": {"hours": 1, "minutes": 2, "seconds": 3}}]))
        self.assertIn("TimeSpan.FromSeconds(3723.0)", src)

    def test_pools_validate_and_generate(self):
        self.assertEqual([], generator.validate_pool({"name": "Lights", "target": {"area_id": ["salon"]}, "domains": ["light"]}))
        self.assertIn("Give the pool a name.", generator.validate_pool({"target": {"area_id": ["x"]}}))
        self.assertIn("Contains 1: there is no pool 'ghost'.", generator.validate_pool({"name": "A", "target": {"pool_id": ["ghost"]}}, pools={"a"}))
        self.assertIn("Add what the pool contains.", generator.validate_pool({"name": "A", "include": []}))
        self.assertIn("Leave out 1: a pool cannot contain itself.",
                      generator.validate_pool({"id": "a", "name": "A", "include": [{"target": {"area_id": ["x"]}}], "exclude": [{"target": {"pool_id": ["a"]}}]}, pools={"a"}))
        # An older pool (one target + domains) becomes one include row.
        src = generator.generate_pools([{"id": "lights", "name": "Lights", "target": {"area_id": ["salon"]}, "domains": ["light"]}])
        self.assertIn('pools["lights"] = new PoolDefinition("Lights", new Target[] { Target.Of(areas: new string[] { "salon" }, domains: new string[] { "light" }) }, Array.Empty<Target>());', src)

    def test_pools_have_several_rows_and_exclusions(self):
        pool = generator.normalize_pool({"name": "Mix", "include": [
            {"target": {"area_id": ["salon"]}, "only": ["light"]},
            {"target": {"area_id": ["kitchen"], "pool_id": ["other"]}},
        ], "exclude": [{"target": {"entity_id": ["light.salon_lamp"]}}]})
        self.assertEqual(["other"], generator.pool_references(pool))
        self.assertEqual([], generator.validate_pool(pool, pools={"other", "mix"}))
        src = generator.generate_pools([pool])
        self.assertIn('new PoolDefinition("Mix", new Target[] { Target.Of(areas: new string[] { "salon" }, domains: new string[] { "light" }), '
                      'Target.Of(areas: new string[] { "kitchen" }, pools: new string[] { "other" }) }, '
                      'new Target[] { Target.Of(entities: new string[] { "light.salon_lamp" }) });', src)
        renamed = generator.rename_pool_references(pool, {"other": "other_2"})
        self.assertEqual(["other_2"], generator.pool_references(renamed))


if __name__ == "__main__":
    unittest.main()
