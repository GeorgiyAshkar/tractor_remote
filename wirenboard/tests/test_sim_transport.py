"""Real subprocess IPC tests with offline mock radio and monotonic clock."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from wirenboard.sim_transport import SimTransport


class TransportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.binary = Path(cls.tmp.name) / "simulate_daemon"
        subprocess.run([os.environ.get("CXX", "c++"), "-std=c++11", "-Wall",
                        "-Wextra", "-Werror", str(ROOT / "wirenboard/native/simulate_daemon.cpp"),
                        "-o", str(cls.binary)], check=True)

    def start(self):
        transport = SimTransport(self.binary)
        self.addCleanup(transport.close)
        self.wait(transport, "READY,")
        self.assertTrue(transport.marked)
        return transport

    def wait(self, transport, prefix, timeout=2):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for line in transport.read_lines():
                if line.startswith(prefix):
                    return line
            time.sleep(0.002)
        self.fail("No response: " + prefix)

    def arm_fire(self, transport):
        transport.write("ARM LF f6 1234abcd")
        self.wait(transport, "ARMED,")
        transport.write("FIRE 1234abcd")
        self.wait(transport, "START,")

    def test_hello_ping(self):
        t = self.start()
        t.write("HELLO")
        self.wait(t, "READY,")
        t.write("PING")
        self.wait(t, "PONG")

    def test_independent_heartbeat(self):
        t = self.start()
        self.arm_fire(t)
        # No parent polling/KEEP; child must stop using its own clock.
        time.sleep(0.2)
        done = self.wait(t, "DONE,")
        self.assertIn("reason=heartbeat", done)
        self.assertIn("radio=off", done)
        t.write("FIRE 1234abcd")
        self.wait(t, "ERR,not_armed_or_expired")

    def test_stop_and_close(self):
        t = self.start()
        self.arm_fire(t)
        t.write("STOP")
        end = time.monotonic() + 2
        lines = []
        while time.monotonic() < end and "OK,stopped=1" not in lines:
            lines.extend(t.read_lines())
            time.sleep(0.002)
        self.assertTrue(any("reason=stop" in line for line in lines))
        self.assertIn("OK,stopped=1", lines)
        t.close()
        self.assertIsNotNone(t.process.poll())

    def test_invalid_command_not_forwarded(self):
        t = self.start()
        for command in ("TICK 1", "FAULT stuck", "ARM LF f6 1234abcd\nFIRE 1234abcd", "STOP\x00"):
            with self.subTest(command=command), self.assertRaises(ValueError):
                t.write(command)
        t.write("PING")
        self.wait(t, "PONG")

    def test_process_loss_detected(self):
        t = self.start()
        self.arm_fire(t)
        t.process.kill()
        t.process.wait(timeout=2)
        with self.assertRaises(OSError):
            t.write("KEEP 1234abcd")
        with self.assertRaises(OSError):
            for _ in range(3):
                t.read_lines()

    def test_close_while_active(self):
        t = self.start()
        self.arm_fire(t)
        t.close()
        self.assertEqual(t.process.returncode, 0)


if __name__ == "__main__":
    unittest.main()
