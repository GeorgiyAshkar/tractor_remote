#!/usr/bin/env python3
"""Run RF-disabled WB7 regression stages; missing dependencies are not success."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
CORE_PY = ('native_encoder', 'simulator', 'sim_transport', 'mqtt_device', 'package_demo', 'hardware_profile')
FULL_PY = ('idle_probe', 'simulated_web', 'mqtt_e2e')
SCENARIOS = ('normal', 'heartbeat', 'warming', 'ce_delay', 'completion_delay', 'full', 'deadline')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--core', action='store_true', help='Only portable WB7 core; excludes HTTP, broker, idle probe and legacy regression')
    parser.add_argument('--json-report', type=Path)
    args = parser.parse_args(argv)
    if not sys.platform.startswith('linux'):
        parser.error('Linux required')
    if sys.version_info < (3, 9):
        parser.error('Python 3.9+ required')
    compiler = os.environ.get('CXX', 'c++')
    records = []
    def run(name, command, unittest_stage=False):
        print('\n=== ' + name + ' ===', flush=True)
        started = time.monotonic()
        try:
            p = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, timeout=180)
            print(p.stdout, end='', flush=True)
            skipped = unittest_stage and bool(re.search(r'\bskipped=\d+', p.stdout))
            # An empty discovery is not a successful regression either.
            empty = unittest_stage and not re.search(r'Ran [1-9]\d* tests? in', p.stdout)
            result = 'passed' if p.returncode == 0 and not skipped and not empty else 'failed'
            detail = 'skipped or empty unittest suite' if skipped or empty else 'exit {}'.format(p.returncode)
        except (OSError, subprocess.TimeoutExpired) as exc:
            result, detail = 'failed', str(exc)
        records.append(dict(stage=name, result=result, detail=detail,
                            seconds=round(time.monotonic()-started, 3)))
        print('{}: {} ({})'.format(name, result, detail), flush=True)
        return result == 'passed'
    def python(name, *arguments):
        return run(name, [sys.executable, '-B', *arguments], unittest_stage=True)
    with tempfile.TemporaryDirectory(prefix='wb7-checks-') as tmp:
        for name in CORE_PY + (() if args.core else FULL_PY):
            python(name, 'wirenboard/tests/test_' + name + '.py', '-v')
        native = ['bounded_tx', 'tx_firmware'] + ([] if args.core else ['radio_profile'])
        for name in native:
            binary = str(Path(tmp) / name)
            if run('build_' + name, [compiler, '-std=c++11', '-Wall', '-Wextra', '-Werror',
                                     'wirenboard/tests/test_' + name + '.cpp', '-o', binary]):
                for scenario in (SCENARIOS if name == 'tx_firmware' else ('',)):
                    run(name + ('_' + scenario if scenario else ''), [binary] + ([scenario] if scenario else []))
        for name in ('diagnose', 'install', 'uninstall'):
            if args.core and name == 'diagnose':
                continue
            run('syntax_' + name, ['sh', '-n', 'wirenboard/' + name + '.sh'])
        if not args.core:
            legacy = str(Path(tmp) / 'legacy_firmware')
            if run('build_legacy_firmware', [compiler, '-std=c++11', '-Wall', '-Wextra', '-Werror',
                                             'rf_nano_controller/tests/test_controller_firmware.cpp', '-o', legacy]):
                run('legacy_firmware', [legacy])
            python('legacy_web', '-m', 'unittest', 'discover', '-s', 'web_control', '-p', 'test_*.py', '-v')
            python('legacy_frontend', 'web_control/tests/test_frontend.py', '-v')
            python('legacy_packets', 'rf_nano_controller/tests/verify_packets.py', '-v')
            python('captured_fixtures', 'rf_nano_controller/tests/verify_captured_fixtures.py', '-v')
            run('systemd_unit', ['systemd-analyze', 'verify', 'wirenboard/deploy/tractor-wb7-demo.service'])
            run('package_full', [sys.executable, '-B', 'wirenboard/package_demo.py', '--output', str(Path(tmp)/'package')])
    failed = sum(r['result'] != 'passed' for r in records)
    report = dict(mode='core' if args.core else 'full', architecture=os.uname().machine,
                  passed=len(records)-failed, failed=failed, stages=records)
    print('\n{}: {} passed, {} failed'.format(report['mode'], report['passed'], failed))
    if args.json_report:
        args.json_report.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
