# Wiren Board 7: native HN1594 port (development)

See [PLAN_RU.md](PLAN_RU.md) for progress and acceptance gates. This branch currently provides OFFLINE encoding, mock register initialization, passive diagnostics, a Linux idle-only SPI/GPIO probe and a deterministic offline state-machine simulator, a monotonic native simulator process and an experimental integration with the existing localhost web UI. No live transmission or device-tree changes are implemented. The original RF-Nano and macOS path remains unchanged.

## Inventory on WB7
Clone this branch, then run:
```sh
sh wirenboard/diagnose.sh
```
No root or installation is required for the script itself; some information may be restricted. Review the output before sharing. Do not wire the radio until the board revision, pinout, voltage and power budget have been verified.

## Offline native build (Linux or macOS with C++11 compiler)
```sh
c++ -std=c++11 -Wall -Wextra -Werror wirenboard/native/encode_pair.cpp -o /tmp/wb7-encode-pair
/tmp/wb7-encode-pair LF 246 128 2
python3 -B wirenboard/tests/test_native_encoder.py
```
CLI arguments: action, decimal start counter (0–255), elapsed milliseconds (0–999), even count of frames already queued (0–198). Output: channel and two hex frames. It uses the exact existing Arduino-independent headers; it does NOT open hardware or transmit. Tests exercise 720 pairs (1440 frames) plus invalid arguments. These test counts describe the suite, not a claim of execution.

The idle-only SPI/GPIO probe is implemented; the next gate is a verified hardware profile and a bench test without TX. Live radio activation must remain disabled until a fail-safe has been verified on the actual WB7 and receiver.

## Powered-down NRF24 profile (mock)

`native/radio_profile.h` defines an injected register bus, low-CE/power-down/flush cleanup and readback of the idle register profile. The separate idle-only SPI/GPIO adapter is described below. Live transmission remains disabled.

```sh
c++ -std=c++11 -Wall -Wextra -Werror wirenboard/tests/test_radio_profile.cpp -o /tmp/wb7-radio-profile-test
/tmp/wb7-radio-profile-test
```

The four mock scenarios passed on Linux x86_64 (source hashes verified against GitHub). Full native encoder suite and WB7 tests remain pending.

## Linux idle-only SPI/GPIO probe

```sh
c++ -std=c++11 -Wall -Wextra -Werror wirenboard/native/probe_idle.cpp -o /tmp/wb7-probe-idle
python3 -B wirenboard/tests/test_idle_probe.py -v
```

Build and tests need Linux UAPI headers and a C++11 compiler; no libgpiod library is needed. This uses GPIO character-device ABI v1, subject to kernel support on the actual controller. The probe requires explicit verified wiring, SPI character-device path, GPIO chip path and line offset; there are no board-specific defaults. **Do not run the hardware probe until the WB7 revision, unused pinmux, supply/logic levels, CE pulldown, and exclusive access have been verified.** Its invocation contract is `probe_idle --verified-wiring SPI_DEVICE GPIO_CHIP CE_OFFSET` (replace each placeholder with verified values). The program writes the idle register configuration, not a read-only inventory; use `diagnose.sh` for inventory. No CE-high or TX payload operation exists. It checks register readback and final CONFIG=0x70 and TX_EMPTY. Advisory flock is not a hardware isolation mechanism. If cleanup fails, disconnect radio power. An external CE pulldown is required when the GPIO is released. No live RF or physical WB7 test has been performed.

The x86_64 build and two offline unittest tests passed (seven argument/missing-device cases); this does not demonstrate successful hardware ioctl operations.

## Deterministic native simulator

```sh
c++ -std=c++11 -Wall -Wextra -Werror wirenboard/native/simulate_controller.cpp -o /tmp/wb7-simulator
python3 -B wirenboard/tests/test_simulator.py -v
printf 'STATE\nARM LF f6 1234abcd\nFIRE 1234abcd\nTICK 5000\nSTATE\nTICK 100000\nSTATE\n' | /tmp/wb7-simulator --simulate
```

The simulator compiles the exact existing Arduino `.ino` using its test support (`TRACTOR_TX_NATIVE`) and shared encoder. It does not open hardware, use real time, or write persistent counters. `TICK N` advances virtual microseconds by N (0–6000000) with no catch-up loop; `STATE` returns simulated state; `FAULT power`, `FAULT queue`, `FAULT stuck` inject failures. Other lines enter the existing firmware command parser. `SIM_END` delimits a trace response. A simulated READY/START/DONE is not actual hardware telemetry. Do not use this trace executable as the production Controller transport. The future production adapter needs monotonic time, bounded IPC, and independently verified hardware shutdown.

All 8 new unittest tests passed on Linux x86_64 (source Git blob SHA verified for the two new files and five Arduino dependencies). Tested normal stop, arm expiry, wrong/reused tokens, heartbeat loss, all three simulated radio failures, delayed scheduling without catch-up, full 200-frame burst and invalid input. This is not a hardware, RF or real-time timing validation.

## Native simulation process and experimental web integration

From the repository root, with Python 3.9+ and a C++11 compiler:

```sh
c++ -std=c++11 -Wall -Wextra -Werror wirenboard/native/simulate_daemon.cpp -o /tmp/wb7-sim-daemon
python3 -B wirenboard/tests/test_sim_transport.py -v
python3 -B wirenboard/tests/test_simulated_web.py -v
python3 -B -m wirenboard.simulated_web --binary /tmp/wb7-sim-daemon --port 8766
```

Open `http://127.0.0.1:8766`. Use a locally built trusted simulator binary. It is the existing demo UI and API, using an independently clocked C++ process over nonblocking pipes instead of DemoSerial. The launcher binds only to localhost and does not accept a persistent counter file or a serial device. It does not use SPI, GPIO, USB or RF; the board readiness and transmission status are simulated. `Controller` rejects custom demo transport with hardware mode, a state file, a store factory or a serial port. The existing Arduino launch path remains unchanged.

The native process requires `--simulate`, uses steady_clock and poll, reads bounded input, does not catch up missed frames, and stops simulated operations on heartbeat expiry even when Python is not polling. The transport requires a simulation marker before forwarding motion commands and bounds IPC and shutdown. Neither this marker nor the simulation is a proof of physical radio safety. The native process is not a production radio driver.

Verified on Linux x86_64: 8 deterministic trace tests and 6 IPC tests (all 14 passed). The four HTTP integration tests are written but not yet run because full checkout in the test environment failed DNS resolution. ARM build, actual WB7, real-time scheduling and RF tests are still pending. To run all Python WB7 suites after checkout:

```sh
python3 -B -m unittest discover -s wirenboard/tests -p 'test_*.py' -v
```

## MQTT virtual device (native simulation only)

The experimental launcher starts one existing Controller, the localhost HTTP API and a local MQTT client. It publishes `/devices/huina_1594_sim` using [WB MQTT conventions](https://github.com/wirenboard/conventions): JSON metadata, legacy type/readonly/order metadata, lowercase control IDs, and exact writable `/on` subscriptions. It does not install or reconfigure Mosquitto.

On a trusted development machine or WB7 with an existing local test broker, Python 3.9+, C++11 and Paho MQTT (Debian package `python3-paho-mqtt`):

```sh
c++ -std=c++11 -Wall -Wextra -Werror wirenboard/native/simulate_daemon.cpp -o /tmp/wb7-sim-daemon
python3 -B wirenboard/tests/test_mqtt_device.py -v
python3 -B -m wirenboard.simulated_mqtt --binary /tmp/wb7-sim-daemon --port 8766 --mqtt-port 1883
```

HTTP remains on `127.0.0.1:8766`. MQTT connects to `127.0.0.1`; this does **not** prevent other clients from accessing an externally exposed broker. Never expose an unauthenticated broker to untrusted networks. This demo does not configure broker ACL/TLS or support production motion.

Inspect the topics:
```sh
mosquitto_sub -h 127.0.0.1 -t '/devices/huina_1594_sim/#' -v
```
Send only explicitly intended simulated operations (do not use `-r`):
```sh
mosquitto_pub -h 127.0.0.1 -q 0 -t /devices/huina_1594_sim/controls/enabled/on -m 1
mosquitto_pub -h 127.0.0.1 -q 0 -t /devices/huina_1594_sim/controls/forward/on -m 1
mosquitto_pub -h 127.0.0.1 -q 0 -t /devices/huina_1594_sim/controls/stop/on -m 1
```

Read-only controls: `online`, `mode`, `ready`, `active`, `last_action`, `error`. Writable: `enabled` (0/1), `stop` and nine motion buttons (1). Button requests are stateless, not retained by the bridge; visibility of metadata-only pushbuttons must be verified on actual WB UI. State and metadata are retained. Read `online` first; on abrupt loss other retained values may be stale. A broker last will publishes `online=0`.

The bridge rejects hardware mode and persistent counters. Each button requests one 200 ms simulated control lease (release at deadline; inherited 350 ms Controller expiry is a fallback), not an exact physical motion duration. No renewal or overlap; web ownership is not preempted except explicit global STOP. MQTT enable is separate from web enable, tied to the current board token, and is cleared on disconnect/reconnect, STOP or board change. Enabling MQTT also confirms the shared demo power. Disabling MQTT only releases its own operation; it does not disable an independent web owner. Clean session, QoS 0 commands, no automatic reconnect. The launcher is intentionally demo only. MQTT 3.1.1 retain/dup delivery flags are not an authentication or anti-replay mechanism: a live retained publication may arrive without the retain flag, and plain UI button payloads have no freshness nonce. Before any hardware MQTT operation, design authenticated, time-limited, replay-resistant commands and broker ACLs plus a physical fail-safe.

Eight offline unit tests passed on Linux using FakeController (both source blob SHAs matched GitHub). The Paho/Mosquitto integration, WB UI, shared actual Controller and end-to-end HTTP/IPC flow have not been exercised for this launcher. No live RF.

## Autonomous demo deployment (Linux / WB7)

Build from a trusted checkout, as an ordinary user where possible. The package uses only selected Python files, static UI, a compiled native mock and the demo service/config. No live radio or persistent counter ledger is packaged. Build directly on the target architecture; do not copy an x86 binary to ARM. Python 3.9+, a C++11 compiler and Paho MQTT are required for deployment. Install missing dependencies yourself after reviewing the target Debian release (`g++`, `python3`, `python3-paho-mqtt`; an existing trusted local broker is required). No script installs packages or changes the broker.

```sh
python3 -B wirenboard/tests/test_package_demo.py -v
python3 -B wirenboard/package_demo.py --output ./wb7-demo-package
# On the target, explicitly as root, with a trusted package:
sh wirenboard/install.sh --install-demo ./wb7-demo-package
systemctl start tractor-wb7-demo.service
systemctl status tractor-wb7-demo.service
journalctl -u tractor-wb7-demo.service -n 100 --no-pager
```

The installer refuses an existing app/unit and does not enable or start it. Installed files: `/opt/tractor-wb7-demo`, unit `/etc/systemd/system/tractor-wb7-demo.service`. Root-owned `/opt/tractor-wb7-demo/demo.env` sets HTTP_PORT=8766 and MQTT_PORT=1883; edit ports and restart to apply. DynamicUser, PrivateDevices, read-only filesystem and no added privileges isolate the demo. HTTP and MQTT client use loopback; this is not broker ACL/TLS. Do not install from an untrusted package or run simultaneous install/remove operations. Once verified on the target, opt-in autostart with `systemctl enable tractor-wb7-demo.service`. Stop with `systemctl stop tractor-wb7-demo.service`. No automatic restart is configured. Access the web UI through an SSH tunnel to port 8766, not an exposed HTTP listener.

Remove explicitly as root:
```sh
sh wirenboard/uninstall.sh --remove-demo
```

This removes only the recognized demo unit and application (including its demo.env); save custom port configuration first. No broker configuration or retained topics are deleted. Retained metadata may remain visible offline. A firmware update can remove third-party software outside /mnt/data; keep trusted checkout and configuration backup in /mnt/data and rebuild/reinstall afterwards as needed. See [WB7 firmware update](https://wiki.wirenboard.com/wiki/Wiren_Board_7_Firmware_Update).

Optional broker integration test (requires Mosquitto and Paho, starts a separate temporary loopback broker on a free port, no production broker or hardware):
```sh
python3 -B wirenboard/tests/test_mqtt_e2e.py -v
```

Optional `examples/wb_rules_monitor.js` logs simulated device status changes; no motion commands, no automatic installation. Review and manually add via WB rules editor only if desired.

Verified: five package tests with fixture Python/UI and genuine native C++ sources, systemd-analyze verify (exit 0), both shell syntax checks and missing-argument refusals. Privileged install/uninstall, target systemd runtime, full application package, broker integration, wb-rules and ARM remain unverified. No RF transmission.

## Experimental register-level TX candidate (mock only)

`native/bounded_tx.h` uses an abstract TxBus and the existing idle profile. It is intentionally not linked into the native daemon or connected to real Linux SPI/GPIO. It models a two-frame queue, power-up delay, completion/status checks, burst bounds, shutdown and latched faults. Run:

```sh
c++ -std=c++11 -Wall -Wextra -Werror wirenboard/tests/test_bounded_tx.cpp -o /tmp/wb7-tx-test
/tmp/wb7-tx-test
```

Verified 14/14 mock scenarios on Linux x86_64 (three file blob SHAs match GitHub). No live RF. Caller-supplied mock timestamps do not account for actual ioctl latency; production must recheck monotonic deadlines after I/O and before CE. See [HARDWARE_RU.md](HARDWARE_RU.md) for hardware requirements, independent RF interlock concept, documentation links and acceptance gates. Exact wiring and parts remain unapproved until the controller revision and power budget are confirmed.

## Iteration 8: independent encoder validation and firmware/TX integration (offline)

The complete existing encoder test passed on Linux x86_64: 720 pairs / 1440 frames, nine actions, CRC, PID, channel, payload and counter wrap, plus 11 rejected invalid arguments. All six exact source Git blob SHAs matched the branch. Run:

```sh
python3 -B wirenboard/tests/test_native_encoder.py -v
c++ -std=c++11 -Wall -Wextra -Werror wirenboard/tests/test_bounded_tx.cpp -o /tmp/wb7-tx-test
/tmp/wb7-tx-test
c++ -std=c++11 -Wall -Wextra -Werror wirenboard/tests/test_tx_firmware.cpp -o /tmp/wb7-tx-fw
for scenario in normal heartbeat warming ce_delay completion_delay full deadline; do
    /tmp/wb7-tx-fw "$scenario" || exit 1
done
```

All 14 existing register mock scenarios and seven new integration scenarios passed. The new test compiles the unchanged Arduino `.ino` with a test-only `TxRadio` adapter backed by `BoundedTx` and a virtual-clock register bus. Clock/permit callbacks recheck after simulated power-up, FIFO writes and completion reads and around CE; null callbacks are for legacy deterministic mocks only. The test adapter is not linked to the daemon or physical devices. If power-up consumes part of the firmware's warmup interval, the test adapter rejects the premature pair and stops; real scheduling must be aligned to actual hardware time. CE latency detected after the CE call cannot retroactively prevent RF, and the original firmware's shutdown acknowledgement must not be reused as physical proof on failed GPIO/SPI. Production hardware interlock, fault reporting, ARM and full end-to-end integration remain required.

## Unified regression and CI

Run on Linux from the repository root (no real RF):

```sh
python3 -B wirenboard/run_checks.py --core --json-report wb7-core.json
python3 -B wirenboard/run_checks.py --json-report wb7-regression.json
```

Core is deliberately limited to the encoder, deterministic simulator, IPC, fake-controller MQTT tests, package fixtures, bounded TX and firmware/TX integration, plus shell syntax checks for install/remove. Full also runs idle probe, HTTP, private-broker MQTT E2E, original Arduino firmware boundary tests, legacy web/frontend/packet/capture tests, systemd verification and actual checkout packaging. Install g++, clang, Mosquitto, Paho MQTT, a JavaScriptCore CLI (`jsc`) and systemd-analyze for Full. The runner treats skipped or empty unittest suites as failures rather than silently passing them; missing files/dependencies therefore fail the relevant stage. Neither mode performs privileged installation or hardware transmission.

The Core run on the restored Linux x86_64 subset passed all 17 stages (29 Python unittest, 21 C++ mock scenarios plus compilation/shell stages). GitHub Actions workflow `.github/workflows/wb7-regression.yml` is configured to run Full on pushes to `feature/wirenboard7` or manual dispatch, with JSON report artifact. CI execution result is not yet verified. The initial locally tested runner SHA matched GitHub; an additional Full-only original Arduino test stage was subsequently added. Full checkout, physical WB7/ARM and RF validation remain pending.

## Hardware inventory profile (iteration 10)

See [FIRST_BRINGUP_RU.md](FIRST_BRINGUP_RU.md) for staged board inventory, profile filling and commissioning gates. Start with `sh wirenboard/diagnose.sh`. The template `config/hardware.example.json` is deliberately incomplete; copy to a local file and fill only from verified board documentation and inspection. The validator never enables transmission:

```sh
python3 -B wirenboard/hardware_profile.py hardware.local.json
python3 -B wirenboard/hardware_profile.py hardware.local.json --inspect
```

Without `--inspect` only JSON/schema is checked. With it, the validator compares the model, SPI sysfs target and device number, GPIO chip/label/line and occupancy using read-only GPIO ABI v1 metadata ioctls. No SPI open, GPIO line request or RF operation. A successful `metadata-match` is not pinmux, electrical, exclusive-ownership or safety approval, and `tx_authorized` is always false. Physical board identity and ABI compatibility remain unverified. Seven new unittest tests passed and Core now passes 18/18 stages on the restored Linux x86_64 subset. The cloud Full push-run outcome remains unavailable through the PR-filtered workflow query.
