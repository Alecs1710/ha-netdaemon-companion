import pathlib
import sys
import unittest

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "companion"))
import calibration as cal  # noqa: E402
import effects as fx  # noqa: E402


class EffectTests(unittest.TestCase):
    def built_in(self, eid):
        return fx.normalize_effect(next(e for e in fx.BUILT_IN if e["id"] == eid))

    def test_built_ins_are_valid(self):
        for e in fx.BUILT_IN:
            self.assertEqual([], fx.validate_effect(fx.normalize_effect(e)), e["id"])

    def test_fireplace_never_goes_pale_or_white(self):
        p = fx.Player(self.built_in("fireplace"), {"brightness": 200}, seed=1)
        for _ in range(300):
            look, t, tr = p.next()
            self.assertEqual(100.0, look["hs_color"][1])
            self.assertTrue(12 <= look["hs_color"][0] <= 30)
            self.assertTrue(1 <= look["brightness"] <= 200)
            self.assertNotIn("color_temp_kelvin", look)
            self.assertEqual(t, tr)

    def test_color_loop_steps_round_the_circle_and_speed_scales_time(self):
        loop = {**self.built_in("colorloop"), "speed": 2.0}
        p = fx.Player(loop, {"hs_color": [350, 80]})
        hues = [p.next()[0]["hs_color"][0] for _ in range(3)]
        self.assertEqual([35.0, 80.0, 125.0], hues)
        self.assertEqual(2.25, p.next()[1])

    def test_player_supports_reverse_direction_hue_offset_frame_offset_and_speed(self):
        loop = self.built_in("colorloop")
        p_rev = fx.Player(loop, {"hs_color": [10, 80]}, direction=-1, speed=2.0, hue_offset=180)
        hues = [p_rev.next()[0]["hs_color"][0] for _ in range(3)]
        self.assertEqual([145.0, 100.0, 55.0], hues)
        self.assertEqual(2.25, p_rev.next()[1])

        breathe = self.built_in("breathe")
        p_off = fx.Player(breathe, {"brightness": 100}, frame_offset=1)
        self.assertEqual((100, 15), (p_off.next()[0]["brightness"], p_off.next()[0]["brightness"]))

    def test_player_remembers_the_frame_it_played_last(self):
        p = fx.Player(self.built_in("colorloop"), {"hs_color": [0, 100], "brightness": 255})
        self.assertEqual({}, p.last)
        look = p.next()[0]
        self.assertEqual(look, p.last)
        self.assertEqual({"hs_color": look["hs_color"]}, fx.color_of(p.last))

    def test_breathe_keeps_the_lights_colour_and_alternates(self):
        p = fx.Player(self.built_in("breathe"), {"brightness": 100, "color_temp_kelvin": 3000})
        a, b = p.next()[0], p.next()[0]
        self.assertEqual((15, 100), (a["brightness"], b["brightness"]))
        self.assertEqual(3000, a["color_temp_kelvin"])

    def test_mode_change_fades_and_loops_remember_their_hue(self):
        p = fx.Player(self.built_in("colorloop"), {"hs_color": [100, 90], "brightness": 255}, fade=fx.FADE)
        look, t, tr = p.next()
        self.assertEqual((4.5, 4.5), (t, tr))  # already at least the fade
        p2 = fx.Player({**self.built_in("breathe"), "speed": 10}, {"hs_color": [10, 50]}, fade=fx.FADE)
        _, t, tr = p2.next()
        self.assertEqual((fx.FADE, fx.FADE), (t, tr))  # a fast effect still fades in from the mode before
        self.assertEqual({"hs_color": [145.0, 90]}, p.color_now())
        self.assertTrue(fx.uses_base_color(self.built_in("breathe")))
        self.assertFalse(fx.uses_base_color(self.built_in("fireplace")))
        self.assertEqual({"on": True, "brightness": 9, "color_temp_kelvin": 3000}, fx.with_color({"on": True, "brightness": 9, "hs_color": [1, 2]}, {"color_temp_kelvin": 3000}))

    def test_effects_are_for_the_lights_that_can_play_them(self):
        color, white = {"dim": True, "color": True, "temp": False}, {"dim": True, "color": False, "temp": True}
        plain, switch = {"dim": True, "color": False, "temp": False}, {"dim": False, "color": False, "temp": False}
        who = {eid: [fx.fits(self.built_in(eid), c) for c in (color, white, plain, switch)] for eid in ("fireplace", "colorloop", "candle", "breathe")}
        self.assertEqual({"fireplace": [True, False, False, False], "colorloop": [True, False, False, False],
                          "candle": [True, True, False, False], "breathe": [True, True, True, False]}, who)

    def test_which_lights_get_an_effect_can_be_set_and_is_kept(self):
        e = fx.normalize_effect({**self.built_in("breathe"), "lights": "color"})
        self.assertEqual("color", e["lights"])
        self.assertFalse(fx.fits(e, {"dim": True, "temp": True}))
        self.assertTrue(fx.fits({**self.built_in("fireplace"), "lights": "any"}, {"dim": True}))
        self.assertEqual("auto", fx.normalize_effect({"name": "X", "lights": "nonsense"})["lights"])

    def test_validation(self):
        bad = fx.normalize_effect({"name": "X", "frames": [{"hue": 10, "kelvin": 3000}]})
        self.assertIn("Frame 1: a frame is a colour (hue) or a white (kelvin), not both.", fx.validate_effect(bad))
        self.assertIn("Add at least one frame.", fx.validate_effect(fx.normalize_effect({"name": "Y"})))


# A at full saturation looks like B at 80 % (B is more vivid), B is 20 degrees further round, and B is 1.5x bright.
AB = {"a": "light.a", "b": "light.b", "color": [{"a": [h, 100], "b": [(h + 20) % 360, 80]} for h in cal.HUES],
      "bright": [{"a": 100, "b": 66}, {"a": 255, "b": 170}], "white": [{"a": 3000, "b": 3200}]}
# C is half as vivid as B (B at 50 % looks like C at 100 %).
BC = {"a": "light.b", "b": "light.c", "color": [{"a": [h, 50], "b": [h, 100]} for h in cal.HUES]}


class CalibrationTests(unittest.TestCase):
    def test_a_pair_maps_both_ways(self):
        c = cal.Calibration([AB])
        ab, ba = c.chain("light.a", "light.b"), c.chain("light.b", "light.a")
        h, s = ab.color(100, 100)
        self.assertAlmostEqual(120, h)
        self.assertAlmostEqual(80, s)
        self.assertAlmostEqual(100, ba.color(120, 80)[1])
        self.assertAlmostEqual(66, ab.bri(100))
        self.assertAlmostEqual(3200, ab.kelvin(3000))
        self.assertAlmostEqual(3200, ba.kelvin(3400))  # a constant 200 K offset

    def test_saturation_curve_is_learned(self):
        # B only turns colourful near the top: A at 50 % needs B at 80 %.
        pair = {"a": "light.a", "b": "light.b", "color": [{"a": [0, 100], "b": [0, 100]}, {"a": [0, 50], "b": [0, 80]}]}
        m = cal.Map(pair)
        self.assertLess(m.gamma, 1)
        self.assertAlmostEqual(80, m.sat(0, 50), places=3)
        self.assertAlmostEqual(100, m.sat(0, 100), places=3)

    def test_points_keep_the_step_they_were_saved_in(self):
        # Both lights lowered below 95 % in the Colours step: still a full-colour point, not a pale one.
        pair = {"color": [{"a": [0, 90], "b": [0, 72], "slot": 0, "kind": "full"}, {"a": [0, 50], "b": [0, 50], "slot": 0, "kind": "pale"}]}
        m = cal.Map(pair)
        self.assertAlmostEqual(80, m.sat(0, 100), places=3)
        self.assertEqual(1, len(m.ratio_pts))
        self.assertEqual("full", cal.flipped(pair)["color"][0]["kind"])

    def test_transitive_chains_and_suggestions(self):
        c = cal.Calibration([AB, BC])
        self.assertEqual(["light.a", "light.b", "light.c"], c.path("light.a", "light.c"))
        h, s = c.chain("light.a", "light.c").color(0, 100)
        self.assertAlmostEqual(20, h)
        self.assertAlmostEqual(160, s)  # A full -> B 80 -> C would need 160 %: C is the weakest
        t = cal.Transform(c, ["light.a", "light.c"], "ceiling")
        self.assertEqual([("light.a", "light.c")], t.suggestions(c))

    def test_bond_reference_union_and_intersection(self):
        c = cal.Calibration([AB])
        look = {"on": True, "hs_color": [100, 100], "brightness": 255}
        up = cal.Transform(c, ["light.a", "light.b"], "ceiling")
        down = cal.Transform(c, ["light.a", "light.b"], "floor")
        # Ceiling: as vivid as B can be, so B gets full saturation and A (weaker) is capped at its full.
        self.assertEqual(100.0, up.to_member(look, "light.b")["hs_color"][1])
        self.assertEqual(100.0, up.to_member(look, "light.a")["hs_color"][1])
        # Floor: as vivid as A, so B is held back to 80 %.
        self.assertEqual(80.0, down.to_member(look, "light.b")["hs_color"][1])
        self.assertEqual(100.0, down.to_member(look, "light.a")["hs_color"][1])
        # Brightness: B is brighter, so on the floor it is dimmed to match A's full.
        self.assertEqual(170, down.to_member(look, "light.b")["brightness"])
        # Hues line up: B is sent 20 degrees further round than A for the same reference hue.
        ha, hb = (down.to_member(look, x)["hs_color"][0] for x in ("light.a", "light.b"))
        self.assertAlmostEqual(20, (hb - ha) % 360)
        # Back again: what B shows by hand, in the bond's terms.
        self.assertAlmostEqual(100, down.to_reference(down.to_member(look, "light.b"), "light.b")["hs_color"][1], delta=0.2)

    def test_uncalibrated_and_none_pass_through(self):
        c = cal.Calibration([AB])
        look = {"on": True, "hs_color": [10, 50], "brightness": 99}
        self.assertEqual(look, cal.Transform(c, ["light.a", "light.b"], "none").to_member(look, "light.b"))
        t = cal.Transform(c, ["light.a", "light.x"], "ceiling")
        self.assertFalse(t.calibrated("light.x"))
        self.assertEqual(look, t.to_member(look, "light.x"))


if __name__ == "__main__":
    unittest.main()
