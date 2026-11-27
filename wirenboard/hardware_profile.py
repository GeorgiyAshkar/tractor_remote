"""Validate a WB7 inventory profile. No SPI opens, GPIO requests or RF writes."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys

# Linux asm-generic GPIO chardev ABI v1: metadata ioctls only.
CHIP_INFO = struct.Struct('=32s32sI')
LINE_INFO = struct.Struct('=II32s32s')
GPIO_GET_CHIPINFO = 0x8044B401
GPIO_GET_LINEINFO = 0xC048B402
FIELDS = {'schema', 'mode', 'revision', 'model', 'spi_device', 'spi_sysfs_target',
          'gpio_device', 'gpio_label', 'ce_offset', 'ce_name'}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate key: ' + key)
        result[key] = value
    return result


def validate(p):
    if not isinstance(p, dict) or set(p) != FIELDS:
        raise ValueError('Unexpected or missing profile fields')
    if type(p['schema']) is not int or p['schema'] != 1 or p['mode'] != 'inventory-only':
        raise ValueError('Only schema 1 inventory-only is supported')
    if p['revision'] not in ('7.2', '7.3', '7.4'):
        raise ValueError('WB7 revision must be explicitly verified')
    for key in ('model', 'spi_device', 'spi_sysfs_target', 'gpio_device', 'gpio_label', 'ce_name'):
        value = p[key]
        if not isinstance(value, str) or len(value) > 1024 or any(ord(c) < 32 for c in value):
            raise ValueError('Invalid or unfilled ' + key)
    if not p['model'].strip() or not p['spi_sysfs_target'].startswith('/sys/devices/'):
        raise ValueError('Exact model and canonical SPI sysfs path required')
    if '..' in Path(p['spi_sysfs_target']).parts:
        raise ValueError('Invalid SPI sysfs path')
    if not re.fullmatch(r'/dev/spidev[0-9]+\.[0-9]+', p['spi_device']):
        raise ValueError('Explicit SPI character device required')
    if not re.fullmatch(r'/dev/gpiochip[0-9]+', p['gpio_device']):
        raise ValueError('Explicit GPIO character device required')
    if type(p['ce_offset']) is not int or not 0 <= p['ce_offset'] <= 0xffffffff:
        raise ValueError('Explicit unsigned GPIO line offset required')
    return p


def decode_name(raw):
    return raw.split(b'\0', 1)[0].decode('utf-8', errors='strict')


def char_node(path):
    info = os.lstat(path)
    if not stat.S_ISCHR(info.st_mode):
        raise ValueError('Expected non-symlink character device: ' + path)
    return info


def gpio_metadata(path, offset):
    info = char_node(path)
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        actual = os.fstat(fd)
        if not stat.S_ISCHR(actual.st_mode) or actual.st_rdev != info.st_rdev:
            raise ValueError('GPIO device changed during inspection')
        chip = bytearray(CHIP_INFO.size)
        fcntl.ioctl(fd, GPIO_GET_CHIPINFO, chip, True)
        name, label, count = CHIP_INFO.unpack(chip)
        if offset >= count:
            raise ValueError('CE offset outside chip')
        line = bytearray(LINE_INFO.pack(offset, 0, b'', b''))
        fcntl.ioctl(fd, GPIO_GET_LINEINFO, line, True)
        returned, flags, line_name, consumer = LINE_INFO.unpack(line)
        if returned != offset:
            raise ValueError('Unexpected GPIO line response')
        return dict(chip=decode_name(name), label=decode_name(label), lines=count,
                    name=decode_name(line_name), consumer=decode_name(consumer), flags=flags)
    finally:
        os.close(fd)


def inspect(p):
    validate(p)
    model = Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode('utf-8')
    if model != p['model']:
        raise ValueError('Device-tree model mismatch')
    spi = char_node(p['spi_device'])
    base = Path('/sys/class/spidev') / Path(p['spi_device']).name
    target = str((base / 'device').resolve(strict=True))
    if target != p['spi_sysfs_target']:
        raise ValueError('SPI sysfs target mismatch')
    if (base / 'dev').read_text().strip() != '{}:{}'.format(os.major(spi.st_rdev), os.minor(spi.st_rdev)):
        raise ValueError('SPI device number mismatch')
    gpio = gpio_metadata(p['gpio_device'], p['ce_offset'])
    if (gpio['chip'] != Path(p['gpio_device']).name or gpio['label'] != p['gpio_label']
            or gpio['name'] != p['ce_name']):
        raise ValueError('GPIO identity mismatch')
    if gpio['flags'] & 1 or gpio['consumer']:
        raise ValueError('CE line reported as occupied')
    return {'model': model, 'spi_target': target, 'gpio': gpio}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('profile', type=Path)
    parser.add_argument('--inspect', action='store_true', help='Compare profile to live read-only metadata')
    args = parser.parse_args(argv)
    try:
        p = validate(json.loads(args.profile.read_text(encoding='utf-8'), object_pairs_hook=unique))
        result = inspect(p) if args.inspect else None
    except (OSError, ValueError, TypeError) as exc:
        print('Profile rejected: ' + str(exc), file=sys.stderr)
        return 1
    print(json.dumps({'status': 'metadata-match' if args.inspect else 'schema-valid',
                      'inventory': result, 'tx_authorized': False,
                      'note': 'Not wiring, pinmux, ownership, electrical or safety approval.'}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
