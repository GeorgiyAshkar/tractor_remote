"""Offline MQTT contract and arbitration tests; no broker or hardware."""
import json
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from wirenboard.mqtt_device import ACTIONS, CELLS, DemoBridge, command_topics, metadata, topic


class FakeController:
    mode = "demo"
    demo_transport_factory = object()
    state_file = store_factory = None

    def __init__(self):
        self.lock = threading.RLock()
        self.token = "a"
        self.ready = True
        self.confirmed = False
        self.owner = self.action = None
        self.calls = []
        self.last_seq = 0

    def status(self):
        return {"board": {"state": "ready" if self.ready else "missing", "token": self.token},
                "tractor": {"confirmed": self.confirmed},
                "control": {"owner": self.owner, "action": self.action,
                            "state": "active" if self.owner else "idle",
                            "enabled": self.ready and self.confirmed,
                            "transmitting": self.owner is not None}}

    def set_power(self, confirmed, token):
        assert self.ready and token == self.token
        self.confirmed = confirmed

    def control(self, owner, seq, action, token):
        assert token == self.token and self.owner in (None, owner)
        assert seq > self.last_seq
        self.last_seq = seq
        self.calls.append(action)
        self.owner = owner if action else None
        self.action = action

    def stop(self, owner, seq):
        assert seq > self.last_seq
        self.last_seq = seq
        self.owner = self.action = None
        self.calls.append("stop")


class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.controller = FakeController()
        self.bridge = DemoBridge(self.controller, clock=lambda: self.now)
        self.bridge.set_online(True)

    def send(self, key, payload=b"1", **flags):
        return self.bridge.receive(topic(key) + "/on", payload, **flags)

    def test_metadata_and_subscriptions(self):
        meta = dict(metadata())
        self.assertEqual(len(ACTIONS), 9)
        self.assertEqual(len(command_topics()), 11)
        for key, (kind, readonly, _) in CELLS.items():
            row = json.loads(meta[topic(key) + "/meta"])
            self.assertEqual(row["type"], kind)
            self.assertEqual(row["readonly"], readonly)
            self.assertEqual(topic(key) + "/on" in command_topics(), not readonly)
        self.assertNotIn("forward", self.bridge.values())

    def test_no_motion_before_enable(self):
        for key in ACTIONS:
            self.assertFalse(self.send(key))
        self.assertEqual(self.controller.calls, [])
        self.assertEqual(self.bridge.values()["enabled"], "0")

    def test_reject_retained_duplicate_and_invalid(self):
        for flags in ({"retained": True}, {"duplicate": True}):
            self.assertFalse(self.send("enabled", **flags))
        self.assertTrue(self.send("enabled"))
        for flags in ({"retained": True}, {"duplicate": True}):
            self.assertFalse(self.send("forward", **flags))
        for payload in (b"0", b"true", b"1\n", b"", b"2"):
            self.assertFalse(self.send("forward", payload))
        self.assertFalse(self.send("unknown"))
        self.assertEqual(self.controller.calls, [])

    def test_all_actions_and_pulse_limit(self):
        self.assertTrue(self.send("enabled"))
        for key, (action, _) in ACTIONS.items():
            self.assertTrue(self.send(key))
            self.assertEqual(self.controller.action, action)
            self.assertFalse(self.send(key))  # cannot extend pulse
            self.now += 0.201
            self.bridge.tick()
            self.assertIsNone(self.controller.owner)
            self.assertEqual(self.controller.calls[-2:], [action, None])

    def test_web_owner_is_not_preempted_or_released(self):
        self.assertTrue(self.send("enabled"))
        self.controller.owner = "web"
        self.controller.action = "forward"
        self.assertFalse(self.send("tower_left"))
        self.assertFalse(self.send("enabled"))
        self.bridge.set_online(False)
        self.assertEqual(self.controller.owner, "web")
        self.assertEqual(self.controller.calls, [])

    def test_stop_preempts_and_disables(self):
        self.assertTrue(self.send("enabled"))
        self.controller.owner = "web"
        self.controller.action = "forward"
        self.assertTrue(self.send("stop"))
        self.assertIsNone(self.controller.owner)
        self.assertEqual(self.bridge.values()["enabled"], "0")
        self.assertFalse(self.send("forward"))

    def test_disconnect_and_token_change(self):
        self.assertTrue(self.send("enabled"))
        self.assertTrue(self.send("forward"))
        self.bridge.set_online(False)
        self.assertIsNone(self.controller.owner)
        self.assertFalse(self.send("enabled"))
        self.bridge.set_online(True)
        self.assertFalse(self.send("forward"))
        self.assertTrue(self.send("enabled"))
        self.controller.token = "b"
        self.controller.confirmed = False
        self.bridge.tick()
        self.assertEqual(self.bridge.values()["enabled"], "0")
        self.assertFalse(self.send("forward"))

    def test_reject_hardware_or_persistent_state(self):
        for name, value in (("mode", "hardware"), ("state_file", "state.json"),
                            ("store_factory", object()), ("demo_transport_factory", None)):
            c = FakeController()
            setattr(c, name, value)
            with self.subTest(name=name), self.assertRaises(ValueError):
                DemoBridge(c)


if __name__ == "__main__":
    unittest.main()
