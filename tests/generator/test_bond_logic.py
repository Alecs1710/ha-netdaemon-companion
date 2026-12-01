import pathlib
import random
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "companion"))
import bond_logic as b  # noqa: E402

RGB = b.capabilities("light", {"supported_color_modes": ["hs", "color_temp"], "effect_list": ["Fire", "Rainbow"]})
WHITE = b.capabilities("light", {"supported_color_modes": ["color_temp"]})
ONOFF = b.capabilities("light", {"supported_color_modes": ["onoff"]})
SWITCH = b.capabilities("switch", {})


class BondLogicTests(unittest.TestCase):
    def test_look_of_reads_color_or_white(self):
        self.assertEqual({"on": True, "brightness": 128, "hs_color": [30.0, 80.0]},
                         b.look_of("on", {"brightness": 128, "color_mode": "hs", "hs_color": (30.04, 80.0), "color_temp_kelvin": 2700}))
        self.assertEqual({"on": True, "brightness": 50, "color_temp_kelvin": 3000},
                         b.look_of("on", {"brightness": 50, "color_mode": "color_temp", "color_temp_kelvin": 3000, "hs_color": [20, 50]}))
        self.assertEqual({"on": False}, b.look_of("off", {"brightness": 50}))

    def test_commands_fit_what_each_light_can_do(self):
        look = {"on": True, "brightness": 200, "hs_color": [20, 90], "effect": "Fire"}
        self.assertEqual(("light", "turn_on", {"brightness": 200, "hs_color": [20, 90], "effect": "Fire"}), b.command(look, RGB))
        self.assertEqual(("light", "turn_on", {"brightness": 200, "color_temp_kelvin": b.hs_to_kelvin([20, 90])}), b.command(look, WHITE))
        self.assertEqual(("light", "turn_on", {}), b.command(look, ONOFF))
        self.assertEqual(("homeassistant", "turn_on", {}), b.command(look, SWITCH))
        self.assertEqual(("light", "turn_off", {}), b.command({"on": False}, RGB))
        self.assertLess(b.hs_to_kelvin([25, 100]), 2500)  # deep orange becomes warm white
        self.assertGreater(b.hs_to_kelvin([220, 100]), 6000)  # deep blue becomes cool white

    def test_small_rounding_is_not_a_change_by_hand(self):
        asked = {"on": True, "brightness": 200, "hs_color": [20, 90]}
        self.assertFalse(b.differs({"on": True, "brightness": 197, "hs_color": [24, 88]}, asked))
        self.assertFalse(b.differs({"on": True, "brightness": 200, "hs_color": [358, 90]}, {"on": True, "hs_color": [5, 90]}))
        self.assertTrue(b.differs({"on": True, "brightness": 120, "hs_color": [20, 90]}, asked))
        self.assertTrue(b.differs({"on": False}, asked))
        self.assertTrue(b.differs({"on": True, "hs_color": [200, 90]}, asked))

    def test_merge_keeps_what_a_change_does_not_set(self):
        base = {"on": False, "brightness": 100, "hs_color": [10, 50]}
        self.assertEqual({"on": True, "brightness": 100, "hs_color": [10, 50]}, b.merge(base, {"on": True}))
        self.assertEqual({"on": True, "brightness": 100, "color_temp_kelvin": 3000}, b.merge(base, {"on": True, "color_temp_kelvin": 3000}))

    def test_delays_by_mode(self):
        self.assertEqual([0.0, 0.0, 0.0], b.delays("mirror", 3, 1))
        self.assertEqual([0, 0.5, 1.0], b.delays("wave", 3, 0.5))
        r = b.delays("random", 50, 2, random.Random(1))
        self.assertTrue(all(0 <= x <= 2 for x in r) and len(set(r)) == 50)

    def test_effects_stay_in_range_and_follow_the_bond_brightness(self):
        fire = b.Effect("fireplace", {"brightness": 128}, seed=3)
        for _ in range(200):
            look, interval = fire.next()
            self.assertTrue(1 <= look["brightness"] <= 128)
            self.assertTrue(16 <= look["hs_color"][0] <= 32)
            self.assertGreaterEqual(interval, b.MIN_INTERVAL)
        loop = b.Effect("colorloop", {"hs_color": [350, 100]})
        self.assertEqual(2.0, loop.next()[0]["hs_color"][0])
        self.assertEqual({"on": True, "brightness": 255, "color_temp_kelvin": 3000}, {**b.Effect("breathe", {"color_temp_kelvin": 3000}).next()[0], "brightness": 255})


class SimilarInputsTests(unittest.TestCase):
    def test_numbers_selects_covers_and_toggles_sync_like_with_like(self):
        num = b.capabilities("input_number", {})
        sel = b.capabilities("input_select", {"options": ["Home", "Away"]})
        cov = b.capabilities("cover", {"supported_features": 15})
        tog = b.capabilities("input_boolean", {})
        look = b.look_of("21.5", {}, "input_number")
        self.assertEqual({"on": True, "value": 21.5}, look)
        self.assertEqual(("input_number", "set_value", {"value": 21.5}), b.command(look, num))
        self.assertEqual(("input_select", "select_option", {"option": "Away"}), b.command(b.look_of("Away", {}, "input_select"), sel))
        self.assertEqual(("input_select", None, {}), b.command({"on": True, "value": "Gone"}, sel))  # not one of its options
        self.assertEqual(("cover", "set_cover_position", {"position": 40}), b.command(b.look_of("open", {"current_position": 40}, "cover"), cov))
        self.assertEqual(("homeassistant", "turn_off", {}), b.command({"on": False}, tog))
        self.assertEqual(("input_number", None, {}), b.command({"on": True}, num))  # a light's look says nothing to a number
        self.assertTrue(b.differs({"on": True, "value": 20.0}, {"on": True, "value": 21.5}))
        self.assertFalse(b.differs({"on": True, "position": 41}, {"on": True, "position": 40}))


if __name__ == "__main__":
    unittest.main()
