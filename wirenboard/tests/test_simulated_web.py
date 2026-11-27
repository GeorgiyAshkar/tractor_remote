"""Integration tests of existing HTTP API, Controller and native simulated process."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from web_control.controller import Controller
from web_control.server import LocalServer
from wirenboard.simulated_web import make_controller

CLIENT = "1" * 32


class SimulatedWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.binary = Path(cls.tmp.name) / "simulate_daemon"
        subprocess.run([os.environ.get("CXX", "c++"), "-std=c++11", "-Wall",
                        "-Wextra", "-Werror", str(ROOT / "wirenboard/native/simulate_daemon.cpp"),
                        "-o", str(cls.binary)], check=True)

    def setUp(self):
        self.controller = make_controller(self.binary)
        self.server = LocalServer(("127.0.0.1", 0), self.controller)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True,
                                       kwargs={"poll_interval": 0.01})
        self.base = "http://127.0.0.1:{}".format(self.server.server_address[1])
        self.seq = 0
        self.addCleanup(self.controller.close)
        self.addCleanup(self.server.server_close)
        self.thread.start()
        self.addCleanup(self.thread.join, 2)
        self.addCleanup(self.server.shutdown)
        self.controller.start()
        self.ready = self.until(lambda s: s["board"]["state"] == "ready")

    def request(self, path, body=None, trusted=True):
        headers = {}
        data = None
        if body is not None:
            headers = {"Content-Type": "application/json", "Origin": self.base}
            if trusted:
                headers["X-CSRF-Token"] = self.controller.csrf_token
            data = json.dumps(body).encode()
        with urlopen(Request(self.base + path, data=data, headers=headers), timeout=2) as r:
            return json.load(r)

    def until(self, predicate, timeout=3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status = self.request("/api/status")
            if predicate(status):
                return status
            time.sleep(0.01)
        self.fail("Status condition not reached: " + str(status))

    def confirm(self):
        status = self.request("/api/status")
        return self.request("/api/power", {"confirmed": True, "board_token": status["board"]["token"]})

    def hold(self, token, action="left_forward"):
        self.seq += 1
        return self.request("/api/control", {"client_id": CLIENT, "seq": self.seq,
                                             "action": action, "board_token": token})

    def stop(self):
        self.seq += 1
        return self.request("/api/stop", {"client_id": CLIENT, "seq": self.seq})

    def test_mode_and_memory_only(self):
        self.assertEqual(self.ready["mode"], "demo")
        self.assertIn("симулятор WB7", self.ready["board"]["message"])
        self.assertIs(self.controller.store, self.controller.memory_store)
        self.assertIsNone(self.controller.state_file)
        factory = lambda clock: None
        for kwargs in ({"mode": "hardware"}, {"mode": "demo", "state_file": Path("ignored")},
                       {"mode": "demo", "store_factory": lambda: None},
                       {"mode": "demo", "serial_port": "ignored"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Controller(demo_transport_factory=factory, **kwargs)

    def test_http_hold_stop_and_csrf(self):
        token = self.ready["board"]["token"]
        with self.assertRaises(HTTPError) as err:
            self.hold(token)
        self.assertEqual(err.exception.code, 409)
        with self.assertRaises(HTTPError) as err:
            self.request("/api/power", {"confirmed": True, "board_token": token}, trusted=False)
        self.assertEqual(err.exception.code, 403)
        status = self.confirm()
        self.hold(status["board"]["token"])
        self.until(lambda s: s["control"]["transmitting"])
        self.stop()
        result = self.until(lambda s: s["control"]["state"] == "idle")
        self.assertFalse(result["control"]["transmitting"])
        self.assertIsNone(result["control"]["action"])

    def test_lease_expires_without_rearming(self):
        self.confirm()
        self.hold(self.ready["board"]["token"])
        self.until(lambda s: s["control"]["transmitting"])
        result = self.until(lambda s: s["control"]["state"] == "idle" and
                            s["control"]["action"] is None)
        self.assertFalse(result["control"]["transmitting"])
        self.assertNotEqual(result["board"]["token"], self.ready["board"]["token"])

    def test_child_loss_requires_new_confirmation(self):
        self.confirm()
        self.hold(self.ready["board"]["token"])
        self.until(lambda s: s["control"]["transmitting"])
        with self.controller.lock:
            child = self.controller.transport.process
            child.kill()
            child.wait(timeout=2)
        self.until(lambda s: s["board"]["state"] == "error")
        result = self.until(lambda s: s["board"]["state"] == "ready", timeout=5)
        self.assertFalse(result["tractor"]["confirmed"])
        self.assertFalse(result["control"]["transmitting"])
        self.assertNotEqual(result["board"]["token"], self.ready["board"]["token"])
        self.assertIsNone(result["control"]["action"])


if __name__ == "__main__":
    unittest.main()
