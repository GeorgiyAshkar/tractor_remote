"""Hardware profile checks with synthetic metadata; no actual devices opened."""
import copy
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from wirenboard import hardware_profile as hp

PROFILE = dict(schema=1, mode='inventory-only', revision='7.4', model='TEST BOARD',
               spi_device='/dev/spidev9.9', spi_sysfs_target='/sys/devices/test/spi9.9',
               gpio_device='/dev/gpiochip9', gpio_label='test', ce_offset=7, ce_name='CE')
GPIO = dict(chip='gpiochip9', label='test', lines=32, name='CE', consumer='', flags=0)


class HardwareProfile(unittest.TestCase):
    def test_schema_and_no_defaults(self):
        self.assertEqual(hp.validate(copy.deepcopy(PROFILE)), PROFILE)
        template = json.loads((ROOT/'wirenboard/config/hardware.example.json').read_text())
        with self.assertRaises(ValueError):
            hp.validate(template)

    def test_invalid_fields(self):
        for key, value in [('schema', True), ('mode', 'hardware'), ('revision', '7.1'),
                           ('model', ''), ('spi_device', '/dev/null'),
                           ('spi_sysfs_target', '/sys/devices/../bad'), ('gpio_device', '/dev/gpiochip0/'),
                           ('ce_offset', True), ('ce_offset', -1), ('ce_offset', 2**32), ('ce_name', None)]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                hp.validate(dict(PROFILE, **{key: value}))
        for p in (dict(PROFILE, tx_authorized=True), {k:v for k,v in PROFILE.items() if k != 'ce_offset'}):
            with self.assertRaises(ValueError):
                hp.validate(p)

    def test_duplicate_and_template_cli_rejected(self):
        with self.assertRaises(ValueError):
            json.loads('{"mode":"inventory-only","mode":"hardware"}', object_pairs_hook=hp.unique)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(hp.main([str(ROOT/'wirenboard/config/hardware.example.json')]), 1)

    def test_valid_cli_cannot_authorize_tx(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'p.json'; p.write_text(json.dumps(PROFILE))
            out = io.StringIO()
            with redirect_stdout(out), patch.object(hp, 'inspect') as inspect:
                self.assertEqual(hp.main([str(p)]), 0)
                inspect.assert_not_called()
            self.assertFalse(json.loads(out.getvalue())['tx_authorized'])

    def test_char_node_rejects_regular_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'file'; p.touch()
            link = Path(tmp)/'link'; link.symlink_to(p)
            for path in (p, link):
                with self.assertRaises(ValueError): hp.char_node(str(path))

    def test_live_metadata_match_and_mismatch(self):
        node = Mock(st_rdev=os.makedev(153, 2))
        with patch.object(Path, 'read_bytes', return_value=b'TEST BOARD\0'), \
             patch.object(Path, 'resolve', return_value=Path(PROFILE['spi_sysfs_target'])), \
             patch.object(Path, 'read_text', return_value='153:2\n'), \
             patch.object(hp, 'char_node', return_value=node), \
             patch.object(hp, 'gpio_metadata', return_value=GPIO) as gpio:
            self.assertEqual(hp.inspect(PROFILE)['gpio'], GPIO)
            for update in (dict(consumer='other'), dict(flags=1), dict(label='wrong'), dict(name='wrong'), dict(chip='wrong')):
                gpio.return_value = dict(GPIO, **update)
                with self.assertRaises(ValueError): hp.inspect(PROFILE)
            gpio.return_value = GPIO
            with patch.object(Path, 'read_bytes', return_value=b'OTHER\0'), self.assertRaises(ValueError): hp.inspect(PROFILE)
            with patch.object(Path, 'read_text', return_value='153:3'), self.assertRaises(ValueError): hp.inspect(PROFILE)
            with patch.object(Path, 'resolve', return_value=Path('/sys/devices/wrong')), self.assertRaises(ValueError): hp.inspect(PROFILE)

    def test_gpio_uses_only_metadata_ioctls(self):
        node = Mock(st_mode=stat.S_IFCHR, st_rdev=os.makedev(254, 9))
        def ioctl(fd, request, buf, mutate):
            self.assertEqual(fd, 17); self.assertTrue(mutate)
            if request == hp.GPIO_GET_CHIPINFO:
                buf[:] = hp.CHIP_INFO.pack(b'gpiochip9', b'test', 32)
            elif request == hp.GPIO_GET_LINEINFO:
                self.assertEqual(hp.LINE_INFO.unpack(buf)[0], 7)
                buf[:] = hp.LINE_INFO.pack(7, 0, b'CE', b'')
            else: self.fail('Unexpected ioctl')
        with patch.object(hp, 'char_node', return_value=node), patch.object(os, 'open', return_value=17) as op, \
             patch.object(os, 'fstat', return_value=node), patch.object(os, 'close') as close, \
             patch.object(hp.fcntl, 'ioctl', side_effect=ioctl) as call:
            self.assertEqual(hp.gpio_metadata(PROFILE['gpio_device'], 7), GPIO)
            op.assert_called_once_with(PROFILE['gpio_device'], os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
            close.assert_called_once_with(17)
            self.assertEqual([c.args[1] for c in call.call_args_list], [hp.GPIO_GET_CHIPINFO, hp.GPIO_GET_LINEINFO])
            with self.assertRaises(ValueError): hp.gpio_metadata(PROFILE['gpio_device'], 32)


if __name__ == '__main__':
    unittest.main()
