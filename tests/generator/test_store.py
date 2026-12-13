import json
import pathlib
import sys
import tempfile
import unittest

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "companion"))
import generator  # noqa: E402
import store as store_module  # noqa: E402

RUNTIME = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "companion" / "runtime"

POOL = {"id": "living_lights", "name": "Living lights", "include": [{"target": {"area_id": ["living_room"]}, "only": ["light"]}], "exclude": []}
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

    def test_a_pool_left_out_by_another_pool_is_in_use_and_exported_with_it(self):
        self.store.save("pool", POOL)
        outer = {"id": "house", "name": "House", "include": [{"target": {"floor_id": ["ground"]}}],
                 "exclude": [{"target": {"pool_id": ["living_lights"]}}]}
        self.assertEqual([], self.store.save("pool", outer)[0])
        self.assertIn("pool House", self.store.delete("pool", "living_lights")[0])
        self.store.save("automation", {**AUTOMATION, "conditions": [], "actions": [
            {"type": "service", "service": "light.turn_off", "target": {"pool_id": ["house"]}}]})
        text = self.store.export_text("automation", "lights_off_at_night")
        self.assertIn("id: living_lights", text)
        self.assertIn("id: house", text)

    def test_member_of_adds_and_removes_the_pool_in_other_pools(self):
        self.store.save("pool", POOL)
        self.store.save("pool", {"id": "house", "name": "House", "include": [{"target": {"floor_id": ["ground"]}}]})
        self.store.save("pool", {"id": "plugs", "name": "Plugs", "include": [{"target": {"label_id": ["plug"]}}]})
        self.assertEqual([], self.store.save("pool", {**POOL, "member_of": ["house", "plugs"]}, original_id="living_lights")[0])
        self.assertIn("living_lights", self.store.get("pool", "house")["include"][0]["target"]["pool_id"])
        self.assertEqual(["house", "plugs"], next(p for p in self.store.list_pools() if p["id"] == "living_lights")["member_of"])
        self.store.save("pool", {**POOL, "member_of": ["plugs"]}, original_id="living_lights")
        self.assertNotIn("pool_id", self.store.get("pool", "house")["include"][0]["target"])

    def test_a_pool_cannot_end_up_inside_itself(self):
        self.store.save("pool", POOL)
        self.store.save("pool", {"id": "house", "name": "House", "include": [{"target": {"pool_id": ["living_lights"]}}]})
        problems = self.store.save("pool", {**POOL, "include": [{"target": {"pool_id": ["house"]}}]}, original_id="living_lights")[0]
        self.assertIn("inside itself", problems[0])
        problems = self.store.save("pool", {"id": "house", "name": "House", "include": [{"target": {"area_id": ["x"]}}], "member_of": ["house"]}, original_id="house")[0]
        self.assertIn("member of itself", problems[0])

    def test_renaming_a_pool_updates_everything_that_uses_it(self):
        self.store.save("pool", POOL)
        self.store.save("pool", {"id": "house", "name": "House", "include": [{"target": {"pool_id": ["living_lights"]}}]})
        self.store.save("automation", AUTOMATION)
        self.assertEqual([], self.store.save("pool", {**POOL, "id": "living"}, original_id="living_lights")[0])
        self.assertEqual(["living"], self.store.get("pool", "house")["include"][0]["target"]["pool_id"])
        self.assertEqual(["living"], self.store.get("automation", "lights_off_at_night")["actions"][0]["target"]["pool_id"])

    def test_older_pools_are_read_as_one_row(self):
        self.store.pools.mkdir(parents=True, exist_ok=True)
        (self.store.pools / "old.yaml").write_text("id: old\nname: Old\ntarget: {area_id: [salon]}\ndomains: [light]\n")
        self.assertEqual([{"target": {"area_id": ["salon"]}, "only": ["light"]}], self.store.get("pool", "old")["include"])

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

    def test_deploy_copies_the_runtime_and_writes_the_model(self):
        self.store.save("pool", POOL)
        self.store.save("automation", AUTOMATION)
        self.store.save("automation", {**AUTOMATION, "name": "Disabled one", "enabled": False})
        result = self.store.deploy("test")
        self.assertIsNone(result.error)
        self.assertTrue((self.store.runtime / "Companion" / "Runtime" / "CompanionAutomation.cs").exists())
        self.assertEqual(["Code.cs"], sorted(p.name for p in self.store.generated.iterdir()))
        model = json.loads(self.store.model_file.read_text(encoding="utf-8"))
        # Both are there: whether one runs is up to its kill switch.
        self.assertEqual(["disabled_one", "lights_off_at_night"], [a["id"] for a in model["automations"]])
        self.assertEqual(["living_lights"], [p["id"] for p in model["pools"]])
        self.assertEqual([], self.store.deploy("again").changed)  # nothing changed the second time

    def test_saving_only_makes_changes_pending_until_applied(self):
        self.store.save("pool", POOL)
        self.store.save("automation", AUTOMATION)
        pending = self.store.pending()
        self.assertEqual({"what": "Companion update", "change": "new runtime", "restart": True}, pending[0])
        self.assertIn({"what": "Lights off at night", "change": "added", "restart": False}, pending)
        self.assertFalse(self.store.model_file.exists())  # nothing written
        self.store.deploy("apply")
        self.assertEqual([], self.store.pending())
        # Changing steps applies live; only new C# needs a restart. The kill switch is not a pending change.
        self.store.set_enabled("lights_off_at_night", False)
        self.assertEqual([], self.store.pending())
        self.store.save("automation", {**AUTOMATION, "dry_run": True}, original_id="lights_off_at_night")
        self.assertEqual([{"what": "Lights off at night", "change": "changed", "restart": False}], self.store.pending())
        self.store.save("automation", {**AUTOMATION, "actions": [{"type": "code", "code": "run.Trace.Note(null, \"hi\");"}]}, original_id="lights_off_at_night")
        self.assertEqual([{"what": "Lights off at night", "change": "changed (new C#)", "restart": True}], self.store.pending())
        self.assertTrue(self.store.needs_restart(self.store.deploy("apply").changed))
        # Renaming an automation with C# changes no compiled code.
        self.store.save("automation", {**AUTOMATION, "name": "Renamed", "id": "lights_off_at_night", "actions": [{"type": "code", "code": "run.Trace.Note(null, \"hi\");"}]}, original_id="lights_off_at_night")
        self.assertEqual([{"what": "Renamed", "change": "changed", "restart": False}], self.store.pending())
        self.assertFalse(self.store.needs_restart(self.store.deploy("apply").changed))

    def test_shapes_collections_and_automations_for_each(self):
        shape = {"id": "smart_switch", "name": "Smart switch", "slots": [
            {"name": "switch", "domain": ["switch"]}, {"name": "power", "domain": ["sensor"], "device_class": ["power"]},
            {"name": "energy", "domain": ["sensor"], "required": False}]}
        self.assertEqual([], self.store.save("shape", shape)[0])
        laptop = {"id": "laptop", "name": "Laptop plug", "shape": "smart_switch", "slots": {"switch": "switch.plug_a", "power": "sensor.meter_b_power"}}
        phone = {"id": "phone", "name": "Phone plug", "shape": "smart_switch", "slots": {"switch": "switch.plug_c", "power": "sensor.plug_c_power"}}
        self.assertEqual([], self.store.save("pool", laptop)[0])
        self.assertEqual([], self.store.save("pool", phone)[0])
        self.assertIn("Fill the slot 'power'.", self.store.save("pool", {**phone, "id": "x", "slots": {"switch": "switch.y"}})[0])
        self.assertIn("Slot 'switch': light.y is not a switch.", self.store.save("pool", {**phone, "id": "x", "slots": {"switch": "light.y", "power": "sensor.p"}})[0])
        chargers = {"id": "chargers", "name": "Chargers", "same_type": True, "include": [{"target": {"pool_id": ["laptop", "phone"]}}]}
        self.assertEqual([], self.store.save("pool", chargers)[0])
        self.assertIn("Same type is required: living_lights is not a pool made from the blueprint Smart switch like the first element.",
                      self.store.save("pool", POOL)[0] or self.store.save("pool", {**chargers, "include": [{"target": {"pool_id": ["laptop", "living_lights"]}}]}, original_id="chargers")[0])
        old = generator.normalize_pool({"id": "c", "name": "C", "members_shape": "smart_switch", "include": []})
        self.assertTrue(old["same_type"])  # 2.4 collections become pools that require the same type
        self.assertNotIn("members_shape", old)
        lamps = {"id": "lamps", "name": "Lamps", "same_type": True, "include": [{"target": {"entity_id": ["light.a"]}}, {"target": {"area_id": ["kitchen"]}}]}
        self.assertEqual([], self.store.save("pool", lamps)[0])
        self.assertEqual(["light"], generator.effective_rows(generator.normalize_pool(lamps))[1]["only"])  # areas add only lights
        self.assertIn("Same type is required: switch.b is not a light like the first element.",
                      self.store.save("pool", {**lamps, "include": [{"target": {"entity_id": ["light.a", "switch.b"]}}]}, original_id="lamps")[0])
        auto = {"id": "charge", "name": "Charge until full", "for_each": "chargers",
                "triggers": [{"type": "number", "target": {"slot_id": ["power"]}, "below": 5, "for": 600}],
                "actions": [{"type": "service", "service": "switch.turn_off", "target": {"slot_id": ["switch"]}},
                            {"type": "code", "code": "run.Trace.Note(null, run.Slot(\"power\"));"}]}
        self.assertEqual([], self.store.save("automation", auto)[0])
        self.assertIn("Trigger 1: there is no slot 'volts' in the shape it runs for.",
                      self.store.save("automation", {**auto, "id": "bad", "triggers": [{"type": "number", "target": {"slot_id": ["volts"]}, "below": 5}]})[0])
        self.assertIn("Action 1: slots (like 'switch') only work in an automation that runs For each.",
                      self.store.save("automation", {**auto, "id": "bad", "for_each": None})[0])
        self.assertIn("Charge until full", self.store.pool_users("chargers"))
        self.store.deploy("apply")
        model = json.loads(self.store.model_file.read_text(encoding="utf-8"))
        runs = {a["id"]: a for a in model["automations"]}
        self.assertEqual({"charge__laptop", "charge__phone"}, set(runs))
        self.assertEqual("Charge until full · Laptop plug", runs["charge__laptop"]["name"])
        self.assertEqual({"entity_id": ["sensor.meter_b_power"]}, runs["charge__laptop"]["triggers"][0]["target"])
        self.assertEqual({"entity_id": ["switch.plug_c"]}, runs["charge__phone"]["actions"][0]["target"])
        self.assertEqual("sensor.plug_c_power", runs["charge__phone"]["slots"]["power"])
        self.assertEqual({"entity_id": ["switch.plug_a", "sensor.meter_b_power"]}, next(p for p in model["pools"] if p["id"] == "laptop")["include"][0])
        # A new member is one more automation on the next apply (no restart: no new C#).
        self.store.save("pool", {**phone, "id": "tablet", "name": "Tablet plug"})
        self.store.save("pool", {**chargers, "include": [{"target": {"pool_id": ["laptop", "phone", "tablet"]}}]}, original_id="chargers")
        self.assertIn({"what": "Charge until full · Tablet plug", "change": "added", "restart": False}, self.store.pending())
        # Exports carry the shape and the pools, and import elsewhere.
        text = self.store.export_text("automation", "charge")
        other = store_module.Store(pathlib.Path(self.tmp.name) / "other", RUNTIME)
        other.ensure_folders()
        imported, problems = other.import_text(text)
        self.assertEqual([], problems)
        self.assertEqual("shape Smart switch", imported[0])
        self.assertIn("automation Charge until full", imported)
        self.assertIn("'smart_switch' is used by", self.store.delete("shape", "smart_switch")[0])

    def test_slots_companion_fills_itself(self):
        shape = {"id": "charger", "name": "Charger", "slots": [
            {"name": "switch", "label": "Plug", "domain": ["switch"]},
            {"name": "mode", "label": "Mode", "make": "select", "options": ["Smart", "Manual"]},
            {"name": "limit", "make": "number", "min": 50, "max": "100", "step": 5.0, "unit": "%", "default": 80, "on": "switch"},
            {"name": "device", "label": "Device", "make": "sensor", "on": "switch"}]}
        self.assertEqual([], self.store.save("shape", shape)[0])
        saved = {s["name"]: s for s in self.store.get("shape", "charger")["slots"]}
        self.assertEqual("switch", saved["mode"]["on"])  # the first entity slot when not said
        self.assertFalse(saved["mode"]["required"])
        self.assertEqual({"min": 50, "max": 100, "step": 5, "default": 80}, {k: saved["limit"][k] for k in ("min", "max", "step", "default")})

        desk = {"id": "desk", "name": "Desk", "shape": "charger", "slots": {"switch": "switch.desk"}}
        bed = {"id": "bed", "name": "Bed", "shape": "charger", "slots": {"switch": "switch.bed", "mode": "input_select.mine"}}
        self.assertEqual([], self.store.save("pool", desk)[0])
        self.assertEqual([], self.store.save("pool", bed)[0])
        self.assertIn("Slot 'Mode': light.x is not a select or input_select.",
                      self.store.save("pool", {**bed, "id": "x", "slots": {"switch": "switch.x", "mode": "light.x"}})[0])
        wanted, unsure = self.store.linked_entities()
        self.assertEqual({("desk", "mode", "switch.desk"), ("desk", "limit", "switch.desk"), ("desk", "device", "switch.desk"),
                          ("bed", "limit", "switch.bed"), ("bed", "device", "switch.bed")}, {(w["pool"], w["slot"]["name"], w["on"]) for w in wanted})
        self.assertEqual(set(), unsure)

        # They run as ordinary slots, under the id they have in Home Assistant, but are never written in the pool's file.
        self.store.linked_ids = {("desk", "mode"): "select.renamed_by_hand"}
        self.assertEqual({"mode": "select.renamed_by_hand", "limit": "number.desk_limit", "device": "sensor.desk_device"},
                         next(p for p in self.store.add_linked(self.store.list_pools()) if p["id"] == "desk")["linked"])
        self.store.save("pool", {"id": "all", "name": "All", "same_type": True, "include": [{"target": {"pool_id": ["desk", "bed"]}}]})
        self.assertEqual([], self.store.save("automation", {"id": "a", "name": "A", "for_each": "all", "triggers": [{"type": "state", "target": {"slot_id": ["mode"]}}],
                                                             "actions": [{"type": "service", "service": "companion.set_value", "target": {"slot_id": ["device"]}, "data": {"value": "?"}}]})[0])
        self.store.deploy("apply")
        model = json.loads(self.store.model_file.read_text(encoding="utf-8"))
        runs = {a["id"]: a for a in model["automations"]}
        self.assertEqual({"entity_id": ["select.renamed_by_hand"]}, runs["a__desk"]["triggers"][0]["target"])
        self.assertEqual({"entity_id": ["input_select.mine"]}, runs["a__bed"]["triggers"][0]["target"])
        self.assertEqual("sensor.desk_device", runs["a__desk"]["slots"]["device"])
        self.assertEqual("number.desk_limit", next(p for p in model["pools"] if p["id"] == "desk")["slots"]["limit"])
        text = (self.store.pools / "desk.yaml").read_text(encoding="utf-8")
        self.assertNotIn("number.desk_limit", text)
        self.store.save("pool", {**desk, "linked": {"limit": "number.desk_limit"}}, original_id="desk")  # as the panel gets it
        self.assertEqual(text, (self.store.pools / "desk.yaml").read_text(encoding="utf-8"))

        # A blueprint edited by hand into something that cannot be made: nothing is made or lost until it is right.
        good = (self.store.shapes / "charger.yaml").read_text(encoding="utf-8")
        (self.store.shapes / "charger.yaml").write_text(good.replace("  options:\n  - Smart\n  - Manual\n", ""), encoding="utf-8")
        self.assertNotIn("Smart", (self.store.shapes / "charger.yaml").read_text(encoding="utf-8"))
        self.assertEqual(({"desk", "bed"}, []), self.store.linked_entities()[::-1])
        (self.store.shapes / "charger.yaml").write_text(good, encoding="utf-8")
        # A file that cannot be read now must not cost its entities.
        (self.store.pools / "desk.yaml").write_text(": [", encoding="utf-8")
        self.assertEqual({"desk"}, self.store.linked_entities()[1])
        (self.store.shapes / "charger.yaml").write_text(": [", encoding="utf-8")
        self.assertEqual(({"desk", "bed"}, []), self.store.linked_entities()[::-1])

    def test_a_slot_companion_cannot_make_says_why(self):
        def problems(**slot):
            return generator.validate_shape({"name": "S", "slots": [{"name": "plug"}, {"name": "x", **slot}]})
        self.assertEqual([], problems(make="switch", default="off"))
        self.assertIn("cannot make a 'light'", problems(make="light")[0])
        self.assertIn("is not a slot with an entity", problems(make="switch", on="nope")[0])
        self.assertIn("add the options", problems(make="select")[0])
        self.assertIn("not one of the options", problems(make="select", options=["a"], default="b")[0])
        self.assertIn("below the highest", problems(make="number", min=5, max=5)[0])
        self.assertIn("must be numbers", problems(make="number", max="lots")[0])
        self.assertIn("between the lowest and the highest", problems(make="number", default=101)[0])

    def test_versions_are_kept_and_pending_changes_can_be_discarded(self):
        self.store.save("pool", POOL)
        self.store.save("automation", AUTOMATION)
        self.store.deploy("apply")
        self.store.save("automation", {**AUTOMATION, "id": "lights_off_at_night", "name": "Renamed"}, original_id="lights_off_at_night")
        self.store.save("automation", {**AUTOMATION, "id": "new_one", "name": "New one"})
        versions = self.store.versions("automation", "lights_off_at_night")
        self.assertEqual(["Lights off at night"], [v["name"] for v in versions])
        self.assertEqual("Lights off at night", self.store.version("automation", "lights_off_at_night", versions[0]["version"])["name"])
        self.assertEqual(2, len(self.store.pending()), self.store.pending())
        changed = self.store.discard()
        self.assertEqual({"automation new_one removed", "automation lights_off_at_night restored"}, set(changed))
        self.assertEqual([], self.store.pending())
        self.assertEqual("Lights off at night", self.store.get("automation", "lights_off_at_night")["name"])
        self.assertEqual("Renamed", self.store.versions("automation", "lights_off_at_night")[0]["name"])  # the discarded one is kept too

    def test_deploy_reports_problems_instead_of_generating(self):
        (self.store.automations / "broken.yaml").write_text("name: Broken\ntriggers: []\nactions: []\n")
        result = self.store.deploy("test")
        self.assertIn("broken", result.problems)
        self.assertFalse((self.store.generated / "broken.cs").exists())


if __name__ == "__main__":
    unittest.main()
