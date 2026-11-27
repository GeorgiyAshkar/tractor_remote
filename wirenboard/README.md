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
