# Wiren Board 7: native HN1594 port (development)

See [PLAN_RU.md](PLAN_RU.md) for progress and acceptance gates. This branch currently provides OFFLINE encoding, mock register initialization and passive diagnostics only. No live transmission or device-tree changes are implemented. The original RF-Nano and macOS path remains unchanged.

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

The next gate is a Linux SPI/GPIO transport with an injected mock and a verified hardware profile. Live radio activation must remain disabled until a fail-safe has been verified on the actual WB7 and receiver.

## Powered-down NRF24 profile (mock)

`native/radio_profile.h` defines an injected register bus, low-CE/power-down/flush cleanup and readback of the idle register profile. No actual SPI/GPIO adapter or live transmission exists.

```sh
c++ -std=c++11 -Wall -Wextra -Werror wirenboard/tests/test_radio_profile.cpp -o /tmp/wb7-radio-profile-test
/tmp/wb7-radio-profile-test
```

The four mock scenarios passed on Linux x86_64 (source hashes verified against GitHub). Full native encoder suite and WB7 tests remain pending.
