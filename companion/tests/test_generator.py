import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "app"))
import generator  # noqa: E402


def automation(**overrides):
    d = {
        "name": "Porch light",
        "triggers": [{"type": "state", "entity": "binary_sensor.door", "to": "on"}],
        "actions": [{"type": "service", "service": "light.turn_on", "targets": ["light.porch"]}],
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
            triggers=[{"type": "number", "entity": "sensor.x", "above": 5, "below": 1},
                      {"type": "time", "at": "25:00"},
                      {"type": "state", "entity": "not an entity"}],
            actions=[{"type": "service", "service": "turn on", "targets": ["light.ok", "bad"]},
                     {"type": "delay", "seconds": 0}]))
        self.assertIn("Trigger 1: 'above' must be smaller than 'below'.", problems)
        self.assertIn("Trigger 2: enter a time like 07:30.", problems)
        self.assertIn("Trigger 3: choose an entity (like light.porch).", problems)
        self.assertIn("Action 1: choose a service (like light.turn_on).", problems)
        self.assertIn("Action 1: choose an entity (like light.porch).", problems)
        self.assertIn("Action 2: enter a duration of zero or more seconds.", problems)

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
            {"type": "state", "entity": "input_boolean.a", "states": ["on"]},
            {"type": "number", "entity": "sensor.b", "below": 3}]))
        self.assertIn("run.All(", src)
        self.assertIn('run.StateIs("input_boolean.a", "on")', src)
        self.assertIn('run.NumberIn("sensor.b", above: null, below: 3.0)', src)

    def test_data_values_keep_their_types(self):
        src = generator.generate(automation(actions=[{
            "type": "service", "service": "light.turn_on", "targets": ["light.porch"],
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


if __name__ == "__main__":
    unittest.main()
