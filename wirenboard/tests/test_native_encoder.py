"""Offline test of the native executable against the independent passive decoder."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "rf_nano_receiver_probe"))
from analyze_raw import RawRecord
from decode_hs6200 import decode_record

ACTIONS = {
    "TL": (15, 6, 0x04), "TR": (15, 6, 0x0d),
    "BU": (31, 7, 0xd0), "BD": (31, 7, 0x70),
    "LF": (31, 5, 0x07), "LB": (31, 5, 0x0f),
    "RF": (31, 5, 0x70), "RB": (31, 5, 0xf0),
    "FF": (31, 5, 0x77),
}
ADDRESS = bytes.fromhex("8d5fb5cb75")


class NativeEncoder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.binary = Path(cls.tmp.name) / "encode_pair"
        subprocess.run([os.environ.get("CXX", "c++"), "-std=c++11", "-Wall",
                        "-Wextra", "-Werror", str(ROOT / "wirenboard/native/encode_pair.cpp"),
                        "-o", str(cls.binary)], check=True)

    def run_cli(self, *args):
        return subprocess.run([str(self.binary), *map(str, args)],
                              capture_output=True, text=True)

    def test_all_actions_and_counter_boundaries(self):
        for action, (channel, slot, value) in ACTIONS.items():
            for counter in (0, 246, 250, 255):
                for elapsed in (0, 127, 128, 896, 999):
                    for queued in (0, 2, 196, 198):
                        with self.subTest(action=action, counter=counter,
                                          elapsed=elapsed, queued=queued):
                            result = self.run_cli(action, counter, elapsed, queued)
                            self.assertEqual(result.returncode, 0, result.stderr)
                            got_channel, a, b = result.stdout.strip().split(",")
                            self.assertEqual(int(got_channel), channel)
                            expected = bytearray.fromhex("1513018800000000000000")
                            expected[4] = (counter + elapsed // 128) & 255
                            expected[slot] = value
                            expected[10] = (sum(expected[:10]) + 2) & 255
                            for offset, data in enumerate((a, b)):
                                raw = bytes.fromhex(data)
                                self.assertEqual(len(raw), 22)
                                self.assertEqual(raw[:7], ADDRESS + b"\x75\x75")
                                frames = [f for f in decode_record(
                                    RawRecord(channel, 0, raw + b"\xff" * 10),
                                    ADDRESS, max_missing_address_bits=0)
                                    if f.bit_offset == 0 and f.crc_valid]
                                self.assertEqual(len(frames), 1)
                                self.assertEqual(frames[0].payload, bytes(expected))
                                self.assertEqual(frames[0].pid, (queued + offset) & 3)
                                self.assertEqual(frames[0].no_ack, 1)

    def test_invalid_arguments(self):
        for args in ((), ("XX", 0, 0, 0), ("LFX", 0, 0, 0),
                     ("LF", -1, 0, 0), ("LF", 256, 0, 0),
                     ("LF", 0, 1000, 0), ("LF", 0, 0, 200),
                     ("LF", 0, 0, 1), ("LF", "0xff", 0, 0),
                     ("LF", " 1", 0, 0), ("LF", "", 0, 0)):
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
