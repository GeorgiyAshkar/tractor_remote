"""Build an isolated RF-disabled runtime package; no root/system changes."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODULES = (
    "web_control/controller.py", "web_control/server.py",
    "wirenboard/sim_transport.py", "wirenboard/simulated_web.py",
    "wirenboard/mqtt_device.py", "wirenboard/simulated_mqtt.py",
)
MARKER = "tractor-wb7-demo-v1"


def copy_file(root, target, relative):
    src = root / relative
    if src.resolve() != src or not src.is_file():
        raise ValueError("Expected regular non-symlink source: " + str(src))
    dst = target / relative
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    dst.chmod(0o644)


def package(root, output, compiler="c++"):
    root = Path(root).resolve()
    output = Path(output).absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError("Output already exists: " + str(output))
    parent = output.parent.resolve(strict=True)
    output = parent / output.name
    if sys.version_info < (3, 9):
        raise RuntimeError("Python 3.9+ required")
    if not sys.platform.startswith("linux"):
        raise RuntimeError("Build on target Linux architecture")
    staging = Path(tempfile.mkdtemp(prefix=".wb7-demo-", dir=parent))
    try:
        for name in MODULES:
            copy_file(root, staging, name)
        static = root / "web_control/static"
        if static.resolve() != static or not (static / "index.html").is_file():
            raise ValueError("Missing web UI")
        for path in sorted(static.rglob("*")):
            if path.is_symlink() or (not path.is_file() and not path.is_dir()):
                raise ValueError("Unsupported static entry: " + str(path))
            if path.is_file():
                copy_file(root, staging, str(path.relative_to(root)))
        for name in ("tractor-wb7-demo.service", "demo.env"):
            src = root / "wirenboard/deploy" / name
            if src.resolve() != src or not src.is_file():
                raise ValueError("Invalid deployment source")
            shutil.copyfile(src, staging / name)
        binary = staging / "bin/simulate_daemon"
        binary.parent.mkdir()
        subprocess.run([compiler, "-std=c++11", "-O2", "-Wall", "-Wextra", "-Werror",
                        str(root / "wirenboard/native/simulate_daemon.cpp"),
                        "-o", str(binary)], check=True, timeout=120)
        binary.chmod(0o755)
        probe = subprocess.run([str(binary), "--simulate"], input="HELLO\n",
                               capture_output=True, text=True, timeout=5, check=True)
        if not probe.stdout.startswith("SIMULATION,backend=wb7-native,rf=disabled\n"):
            raise ValueError("Missing simulator marker")
        if "READY,protocol=tractorctl-v1" not in probe.stdout:
            raise ValueError("Missing protocol handshake")
        (staging / ".wb7-demo-package").write_text(MARKER + "\n", encoding="ascii")
        (staging / "build-info.json").write_text(json.dumps({
            "mode": "simulation", "architecture": os.uname().machine,
            "python": sys.version.split()[0],
        }, indent=2) + "\n", encoding="utf-8")
        if output.exists() or output.is_symlink():
            raise FileExistsError(str(output))
        staging.rename(output)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--compiler", default=os.environ.get("CXX", "c++"))
    args = p.parse_args()
    print(package(ROOT, args.output, args.compiler))


if __name__ == "__main__":
    main()
