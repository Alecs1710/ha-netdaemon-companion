import pathlib
import sys
import unittest

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "companion"))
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


class ModelTests(unittest.TestCase):
    def test_on_return_reaches_the_runtime(self):
        def trigger(**extra):
            d = generator.normalize({"name": "T", "triggers": [{"type": "state", "target": {"entity_id": ["sensor.laptop"]}, "to": "Offline", **extra}],
                                     "actions": [{"type": "delay", "seconds": 1}]})
            self.assertEqual(generator.validate(d, set()), [])
            return generator.model_automation(d)["triggers"][0]
        self.assertTrue(trigger(on_return=True)["on_return"])
        self.assertNotIn("on_return", trigger(on_return=False))
        self.assertNotIn("on_return", trigger())  # what is already saved does not show up as changed

    def test_trigger_names_reach_the_runtime(self):
        a = {"name": "Named", "triggers": [{"type": "interval", "every": 60, "id": " tick "}, {"type": "interval", "every": 90}],
             "actions": [{"type": "delay", "seconds": 1}]}
        triggers = generator.model_automation(a)["triggers"]
        self.assertEqual("tick", triggers[0]["id"])
        self.assertNotIn("id", triggers[1])

    def test_model_is_plain_data_with_reads_and_writes(self):
        m = generator.model_automation(automation(name='He said "hi"', dry_run=True, mode="restart"), switch="switch.companion_x")
        self.assertEqual({"id": "he_said_hi", "name": 'He said "hi"', "dry_run": True, "mode": "restart", "switch": "switch.companion_x"},
                         {k: m[k] for k in ("id", "name", "dry_run", "mode", "switch")})
        self.assertEqual(["binary_sensor.door"], m["reads"])
        self.assertEqual(["light.porch"], m["writes"])
        self.assertEqual({"type": "state", "target": {"entity_id": ["binary_sensor.door"]}, "from": None, "to": "on", "for": None}, m["triggers"][0])

    def test_data_values_keep_their_types(self):
        data = {"brightness_pct": 40, "transition": 2.5, "flash": False, "rgb_color": [1, 2, 3], "effect": None}
        m = generator.model_automation(automation(actions=[{"type": "service", "service": "light.turn_on", "target": {"entity_id": ["light.porch"]}, "data": data}]))
        self.assertEqual(data, m["actions"][0]["data"])

    def test_code_blocks_get_stable_keys_and_one_compiled_file(self):
        a = automation(conditions=[{"type": "code", "code": "run.Number(\"sensor.x\") > 3"}],
                       actions=[{"type": "repeat", "repeat": "forever", "actions": [{"type": "code", "label": "Tick", "code": "await run.Wait(TimeSpan.FromSeconds(1));"}]}])
        self.assertEqual([], generator.validate(a))
        m = generator.model_automation(a)
        key = m["actions"][0]["actions"][0]["key"]
        self.assertEqual(generator.code_key("action", "await run.Wait(TimeSpan.FromSeconds(1));"), key)
        src = generator.generate_code([a])
        self.assertIn(f'actions["{key}"] = async (run, Ha) =>', src)
        self.assertIn(f'conditions["{m["conditions"][0]["key"]}"] = (run, Ha) => (', src)
        # Moving or editing other steps keeps the key, so only changed C# needs a restart.
        self.assertEqual(key, generator.model_automation({**a, "name": "Other"})["actions"][0]["actions"][0]["key"])

    def test_loops_need_a_wait_and_if_needs_conditions(self):
        busy = automation(actions=[{"type": "repeat", "repeat": "forever", "actions": [{"type": "service", "service": "light.toggle", "target": {"entity_id": ["light.a"]}}]}])
        self.assertIn("Action 1: a loop needs a Wait inside (or C# that waits), or it would run as fast as it can.", generator.validate(busy))
        ok = automation(actions=[{"type": "repeat", "repeat": "until", "conditions": [{"type": "state", "target": {"entity_id": ["light.a"]}, "states": ["on"]}],
                                  "actions": [{"type": "delay", "seconds": 1}]}])
        self.assertEqual([], generator.validate(ok))
        self.assertIn("Action 1: add the conditions to check.", generator.validate(automation(actions=[{"type": "if", "actions": [{"type": "delay", "seconds": 1}]}])))
        nested = automation(actions=[{"type": "if", "conditions": [{"type": "time", "after": "22:00", "before": "07:00"}], "actions": [{"type": "service", "service": "bad"}]}])
        self.assertIn("Action 1 › yes › Action 1: choose an action (like light.turn_on).", generator.validate(nested))


class TargetAndPoolTests(unittest.TestCase):
    def test_legacy_entity_fields_become_targets(self):
        d = generator.normalize({"triggers": [{"type": "state", "entity": "light.a"}],
                                 "actions": [{"type": "service", "service": "light.turn_on", "targets": ["light.b"]}]})
        self.assertEqual({"entity_id": ["light.a"]}, d["triggers"][0]["target"])
        self.assertEqual({"entity_id": ["light.b"]}, d["actions"][0]["target"])

    def test_targets_with_areas_pools_and_exclusions(self):
        m = generator.model_automation(automation(actions=[{"type": "service", "service": "light.turn_off",
                                                            "target": {"area_id": ["salon"], "pool_id": ["night"], "exclude": {"entity_id": ["light.tv"]}}}]))
        self.assertEqual({"area_id": ["salon"], "pool_id": ["night"], "exclude": {"entity_id": ["light.tv"]}}, m["actions"][0]["target"])
        self.assertEqual(["area:salon", "pool:night"], m["writes"])

    def test_duration_selector_values_are_seconds(self):
        m = generator.model_automation(automation(triggers=[{"type": "state", "target": {"entity_id": ["light.a"]},
                                                             "for": {"hours": 1, "minutes": 2, "seconds": 3}}]))
        self.assertEqual(3723.0, m["triggers"][0]["for"])

    def test_pools_validate_and_generate(self):
        self.assertEqual([], generator.validate_pool({"name": "Lights", "target": {"area_id": ["salon"]}, "domains": ["light"]}))
        self.assertIn("Give the pool a name.", generator.validate_pool({"target": {"area_id": ["x"]}}))
        self.assertIn("Contains 1: there is no pool 'ghost'.", generator.validate_pool({"name": "A", "target": {"pool_id": ["ghost"]}}, pools={"a"}))
        self.assertIn("Add what the pool contains.", generator.validate_pool({"name": "A", "include": []}))
        self.assertIn("Leave out 1: a pool cannot contain itself.",
                      generator.validate_pool({"id": "a", "name": "A", "include": [{"target": {"area_id": ["x"]}}], "exclude": [{"target": {"pool_id": ["a"]}}]}, pools={"a"}))
        # An older pool (one target + domains) becomes one include row.
        m = generator.model_pool({"id": "lights", "name": "Lights", "target": {"area_id": ["salon"]}, "domains": ["light"]})
        self.assertEqual({"id": "lights", "name": "Lights", "include": [{"area_id": ["salon"], "only": ["light"]}], "exclude": []}, m)

    def test_pools_have_several_rows_and_exclusions(self):
        pool = generator.normalize_pool({"name": "Mix", "include": [
            {"target": {"area_id": ["salon"]}, "only": ["light"]},
            {"target": {"area_id": ["kitchen"], "pool_id": ["other"]}},
        ], "exclude": [{"target": {"entity_id": ["light.salon_lamp"]}}]})
        self.assertEqual(["other"], generator.pool_references(pool))
        self.assertEqual([], generator.validate_pool(pool, pools={"other", "mix"}))
        m = generator.model_pool(pool)
        self.assertEqual([{"area_id": ["salon"], "only": ["light"]}, {"area_id": ["kitchen"], "pool_id": ["other"]}], m["include"])
        self.assertEqual([{"entity_id": ["light.salon_lamp"]}], m["exclude"])
        renamed = generator.rename_pool_references(pool, {"other": "other_2"})
        self.assertEqual(["other_2"], generator.pool_references(renamed))


if __name__ == "__main__":
    unittest.main()
