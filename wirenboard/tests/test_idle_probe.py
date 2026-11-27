"""Build and exercise the idle probe without touching real hardware."""
import os
from pathlib import Path
import platform
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(platform.system() == "Linux", "Linux kernel UAPI required")
class IdleProbe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.binary = Path(cls.tmp.name) / "probe_idle"
        subprocess.run([os.environ.get("CXX", "c++"), "-std=c++11", "-Wall",
                        "-Wextra", "-Werror",
                        str(ROOT / "wirenboard/native/probe_idle.cpp"),
                        "-o", str(cls.binary)], check=True)

    def check_failure(self, args, code):
        result = subprocess.run([str(self.binary), *args], capture_output=True,
                                text=True, timeout=5)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr)

    def test_invalid_args(self):
        for args in ([], ["--verified-wiring", "/dev/null", "/dev/gpiochip0", "0"],
                     ["--verified-wiring", "/dev/spidev0.0", "/dev/gpiochip0", "-1"],
                     ["--verified-wiring", "/dev/spidev0", "/dev/gpiochip0", "1"],
                     ["--verified-wiring", "/dev/spidev0.0", "/dev/gpiochip", "1"],
                     ["--verified-wiring", "/dev/spidev0.0", "/dev/gpiochip0", "4294967296"]):
            with self.subTest(args=args):
                self.check_failure(args, 2)

    def test_missing_gpio(self):
        chip = "/dev/gpiochip999999"
        spi = "/dev/spidev999999.0"
        if os.path.lexists(chip) or os.path.lexists(spi):
            self.skipTest("reserved absent-device test paths exist")
        self.check_failure(["--verified-wiring", spi, chip, "0"], 1)


if __name__ == "__main__":
    unittest.main()
