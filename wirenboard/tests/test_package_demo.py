"""Packaging tests with fixture Python/UI files and genuine native simulator sources."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from wirenboard.package_demo import MODULES, MARKER, package


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux package only")
class PackageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / "source"
        self.output = self.base / "package"
        for name in (*MODULES, "web_control/static/index.html", "web_control/static/app.js",
                     "web_control/runtime/state.json"):
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("fixture\n")
        for name in ("wirenboard/deploy/demo.env", "wirenboard/deploy/tractor-wb7-demo.service",
                     "wirenboard/native/simulate_daemon.cpp", "rf_nano_controller/controller_actions.h",
                     "rf_nano_controller/rf_nano_controller.ino", "rf_nano_controller/tx_frame_builder.h",
                     "rf_nano_controller/tests/support/tx_radio.h",
                     "rf_nano_controller/tests/support/tx_frame_builder.h"):
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, p)

    def test_build_and_isolation(self):
        self.assertEqual(package(self.root, self.output), self.output)
        self.assertEqual((self.output / ".wb7-demo-package").read_text().strip(), MARKER)
        self.assertEqual(json.loads((self.output / "build-info.json").read_text())["mode"], "simulation")
        self.assertFalse((self.output / "web_control/runtime").exists())
        self.assertFalse((self.output / "rf_nano_controller").exists())
        for name in MODULES:
            self.assertTrue((self.output / name).is_file())
        self.assertTrue((self.output / "web_control/static/app.js").is_file())
        r = subprocess.run([str(self.output / "bin/simulate_daemon"), "--simulate"],
                           input="HELLO\n", capture_output=True, text=True, check=True, timeout=5)
        self.assertIn("SIMULATION,backend=wb7-native,rf=disabled", r.stdout)

    def test_refuses_existing_output(self):
        self.output.mkdir()
        sentinel = self.output / "preserve"
        sentinel.write_text("keep")
        with self.assertRaises(FileExistsError):
            package(self.root, self.output)
        self.assertEqual(sentinel.read_text(), "keep")

    def test_missing_source_rolls_back(self):
        (self.root / MODULES[0]).unlink()
        with self.assertRaises(ValueError):
            package(self.root, self.output)
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.base.glob(".wb7-demo-*")), [])

    def test_symlink_rejected(self):
        (self.root / "web_control/static/link").symlink_to(self.root / MODULES[0])
        with self.assertRaises(ValueError):
            package(self.root, self.output)
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.base.glob(".wb7-demo-*")), [])

    def test_failed_compiler_rolls_back(self):
        with self.assertRaises(subprocess.CalledProcessError):
            package(self.root, self.output, compiler="/bin/false")
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.base.glob(".wb7-demo-*")), [])


if __name__ == "__main__":
    unittest.main()
