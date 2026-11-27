"""Run the original localhost web UI with the native mock radio, never hardware."""
import argparse
import os
from pathlib import Path
import signal

from web_control.controller import Controller
from web_control.server import LocalServer
from .sim_transport import SimTransport


def make_controller(executable):
    executable = Path(executable).resolve(strict=True)
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise ValueError("Build the native simulation executable first")
    return Controller(mode="demo",
                      demo_transport_factory=lambda clock: SimTransport(executable))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True,
                        help="Trusted locally built simulate_daemon executable")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("port must be 1..65535")
    try:
        controller = make_controller(args.binary)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    server = LocalServer(("127.0.0.1", args.port), controller)
    def terminate(signum, frame):
        raise KeyboardInterrupt
    previous = signal.signal(signal.SIGTERM, terminate)
    try:
        controller.start()
        print("WB7 SIMULATION (RF disabled): http://127.0.0.1:{}".format(args.port),
              flush=True)
        server.serve_forever(poll_interval=0.1)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        controller.close()
        signal.signal(signal.SIGTERM, previous)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
