"""Deterministic native state-machine traces; no hardware or sleep calls."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
ARM = "ARM LF f6 1234abcd"
FIRE = "FIRE 1234abcd"
KEEP = "KEEP 1234abcd"


class Simulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.binary = Path(cls.tmp.name) / "simulate_controller"
        subprocess.run([os.environ.get("CXX", "c++"), "-std=c++11", "-Wall",
                        "-Wextra", "-Werror",
                        str(ROOT / "wirenboard/native/simulate_controller.cpp"),
                        "-o", str(cls.binary)], check=True)

    def trace(self, *commands):
        p = subprocess.run([str(self.binary), "--simulate"],
                           input="\n".join(commands) + "\n", text=True,
                           capture_output=True, timeout=10, check=True)
        self.assertIn("OFFLINE SIMULATION", p.stderr)
        parts = p.stdout.split("SIM_END\n")
        self.assertEqual(len(parts), len(commands) + 1)
        return parts

    def test_explicit_mode_required(self):
        p = subprocess.run([str(self.binary)], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(p.stdout, "")

    def test_boot_arm_and_stop(self):
        out = self.trace("STATE", FIRE, ARM, "STATE", FIRE, "TICK 5000",
                         "STATE", "STOP", "STATE", "TICK 50000", "STATE")
        self.assertIn("BOOT,protocol=tractorctl-v1", out[0])
        self.assertIn("armed=no,active=no,powered=no,pending=no,frames=0", out[0])
        self.assertIn("ERR,not_armed_or_expired", out[1])
        self.assertIn("ARMED,", out[2])
        self.assertIn("armed=yes,active=no,powered=no,pending=no,frames=0", out[3])
        self.assertIn("START,", out[4])
        self.assertIn("active=yes,powered=yes,pending=yes,frames=2", out[6])
        self.assertIn("reason=stop,frames=2", out[7])
        self.assertIn("OK,stopped=1", out[7])
        for i in (8, 10):
            self.assertIn("armed=no,active=no,powered=no,pending=no,frames=2", out[i])

    def test_arm_expiry_and_wrong_token(self):
        out = self.trace(ARM, "TICK 5000000", FIRE, "STATE", ARM,
                         "FIRE deadbeef", "STATE")
        for i in (2, 5):
            self.assertIn("ERR,not_armed_or_expired", out[i])
        for i in (3, 6):
            self.assertIn("active=no,powered=no,pending=no,frames=0", out[i])

    def test_heartbeat_and_no_replay(self):
        out = self.trace(ARM, FIRE, "TICK 5000", "TICK 1000", "TICK 94000",
                         KEEP, "STATE", ARM, FIRE, "TICK 50000", "STATE")
        self.assertIn("reason=heartbeat,frames=2", out[4])
        self.assertIn("active=no,powered=no,pending=no,frames=2", out[6])
        self.assertIn("ERR,token_reused", out[7])
        self.assertIn("ERR,not_armed_or_expired", out[8])
        self.assertIn("active=no,powered=no,pending=no,frames=2", out[10])

    def test_radio_failures(self):
        for fault, reason in (("power", "radio_error"), ("queue", "radio_error"),
                              ("stuck", "radio_timeout")):
            with self.subTest(fault=fault):
                out = self.trace("FAULT " + fault, ARM, FIRE, "TICK 5000",
                                 "TICK 2000", "STATE")
                self.assertIn("reason=" + reason, "".join(out))
                self.assertIn("active=no,powered=no,pending=no", out[5])

    def test_no_catch_up_and_deadline(self):
        out = self.trace(ARM, FIRE, "TICK 5000", "TICK 1000", KEEP,
                         "TICK 70000", "STATE", "TICK 1000", KEEP,
                         "TICK 1000000", "STATE")
        self.assertIn("frames=4", out[6])
        self.assertIn("reason=complete,frames=4", out[9])
        self.assertIn("active=no,powered=no,pending=no,frames=4", out[10])

    def test_full_burst_with_heartbeat(self):
        commands = [ARM, FIRE]
        for i in range(5000):
            commands.append("TICK 200")
            if (i + 1) % 125 == 0:
                commands.append(KEEP)
        commands.append("STATE")
        out = self.trace(*commands)
        self.assertIn("reason=complete,frames=200", "".join(out))
        self.assertIn("active=no,powered=no,pending=no,frames=200", out[-2])

    def test_malformed_input_disarms(self):
        for text in ("FIRE 1234abcd\x00junk", "X" * 48, "TICK -1"):
            with self.subTest(text=text):
                out = self.trace(ARM, text, FIRE, "STATE")
                self.assertIn("ERR,", out[1])
                self.assertIn("active=no,powered=no,pending=no,frames=0", out[3])


if __name__ == "__main__":
    unittest.main()
