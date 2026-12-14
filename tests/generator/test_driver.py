"""How effects treat a light that stops answering: they wait for it instead of piling up commands."""
import asyncio
import importlib
import pathlib
import sys
import types
import unittest
from unittest import mock

PKG = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "companion"


def load_lights():
    """lights.py, with stand-ins for the few Home Assistant names it imports."""
    class Context:
        def __init__(self, **_):
            self.id = object()
            self.user_id = None

    names = {
        "homeassistant": {},
        "homeassistant.const": {"EVENT_STATE_CHANGED": "state_changed"},
        "homeassistant.core": {"Context": Context, "Event": object, "HomeAssistant": object, "callback": lambda f: f},
        "homeassistant.helpers": {},
        "homeassistant.helpers.storage": {"Store": object},
    }
    modules = {}
    for name, values in names.items():
        modules[name] = types.ModuleType(name)
        vars(modules[name]).update(values)
    package = types.ModuleType("companion_under_test")
    package.__path__ = [str(PKG)]
    modules["companion_under_test"] = package
    with mock.patch.dict(sys.modules, modules):
        return importlib.import_module("companion_under_test.lights")


lights = load_lights()


class FakeHass:
    def __init__(self):
        self.state = types.SimpleNamespace(state="on", attributes={"supported_color_modes": ["hs"], "brightness": 100, "hs_color": (0, 100)})
        self.states = types.SimpleNamespace(get=lambda _id: self.state)
        self.services = self
        self.calls = []
        self.answer = None  # an Event the light waits for before it answers; None: at once
        self.error = None

    async def async_call(self, domain, service, data, blocking=False, context=None):
        self.calls.append((service, data))
        if self.answer is not None:
            await self.answer.wait()
        if self.error:
            raise self.error

    def async_create_task(self, coro, name=None):
        return asyncio.get_running_loop().create_task(coro)

    async_create_background_task = async_create_task


class DriverTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hass = FakeHass()
        self.hub = types.SimpleNamespace(hass=self.hass, pace=0.01, frame_shown=lambda e: None, effects={}, changed=lambda: None, plays=lambda e, fx: True)
        self.driver = lights.Driver(self.hub, "light.lamp")
        for patch in (mock.patch.object(lights, "STUCK_SECONDS", 0.05, create=True), mock.patch.object(lights.fx, "MIN_FRAME", 0.01)):
            patch.start()
            self.addCleanup(patch.stop)

    async def play(self, seconds):
        effect = lights.fx.normalize_effect({"id": "t", "name": "T", "order": "sequence", "frames": [{"hue": h, "time": 0.01} for h in (0, 60, 120, 180)]})
        task = asyncio.create_task(self.driver._play(effect, {"on": True, "hs_color": [0, 100], "brightness": 100}))
        await asyncio.sleep(seconds)
        return task

    async def test_frames_reach_a_light_that_answers(self):
        task = await self.play(0.3)
        task.cancel()
        self.assertGreater(len(self.hass.calls), 5)

    async def test_a_light_that_does_not_answer_gets_no_pile_of_frames(self):
        self.hass.answer = asyncio.Event()
        task = await self.play(0.4)
        waiting = len(self.hass.calls)
        self.assertTrue(self.driver.stuck)
        await asyncio.sleep(0.3)
        self.assertEqual(waiting, len(self.hass.calls))
        self.hass.answer.set()  # it answers again: the effect goes on
        await asyncio.sleep(0.3)
        task.cancel()
        self.assertGreater(len(self.hass.calls), waiting)
        self.assertFalse(self.driver.stuck)

    async def test_turning_off_does_not_wait_for_a_stuck_light(self):
        self.hass.answer = asyncio.Event()
        task = await self.play(0.2)
        task.cancel()
        self.driver.send({"on": False})
        await asyncio.sleep(0.05)
        self.assertEqual("turn_off", self.hass.calls[-1][0])
        self.hass.answer.set()

    async def test_nothing_is_sent_while_unavailable_and_the_whole_look_after(self):
        task = await self.play(0.1)
        on = self.hass.state
        self.hass.state = types.SimpleNamespace(state="unavailable", attributes={})
        await asyncio.sleep(0.05)
        before = len(self.hass.calls)
        await asyncio.sleep(0.2)
        self.assertEqual(before, len(self.hass.calls))
        self.hass.state = on
        await asyncio.sleep(0.1)
        task.cancel()
        self.assertIn("brightness", self.hass.calls[before][1])

    async def test_a_failing_light_is_logged_once(self):
        self.hass.error = RuntimeError("Channel is closed")
        with self.assertLogs(lights._LOGGER, "WARNING") as log:
            task = await self.play(0.3)
            task.cancel()
        self.assertEqual(1, len(log.records))


if __name__ == "__main__":
    unittest.main()
