// Offline trace runner for the exact Arduino state machine.
// No hardware access, no real clock, no RF. Time advances only via TICK.
#define TRACTOR_TX_NATIVE
#include "../../rf_nano_controller/tests/support/tx_radio.h"
#include <cerrno>
#include <cstdlib>
#include <iostream>
#include <limits>

uint64_t fakeClockUs = 0;
uint32_t fakeReadCostUs = 0, fakePrintCostUs = 0, fakeBuildCostUs = 0;
bool fakeBuildResult = true;
unsigned int fakeBuildCalls = 0;
FakeSerial Serial;
#include "../../rf_nano_controller/rf_nano_controller.ino"

namespace {
constexpr uint64_t maxAdvanceUs = 6000000;
bool number(const std::string& s, uint64_t& value) {
    if (s.empty() || s.size() > 7) return false;
    for (char c : s) if (c < '0' || c > '9') return false;
    errno = 0;
    char* end = nullptr;
    value = std::strtoull(s.c_str(), &end, 10);
    return !errno && *end == '\0' && value <= maxAdvanceUs;
}
void flush() {
    std::cout << Serial.output;
    Serial.output.clear();
}
void step() {
    loop();
    flush();
    // The test radio records pairs/sleeps for assertions. This runner doesn't
    // expose payloads; release the history so long sessions stay bounded.
    radio.pairs.clear();
    radio.sleeps.clear();
}
void state() {
    std::cout << "SIM_STATE,clock_us=" << fakeClockUs
              << ",armed=" << (armed ? "yes" : "no")
              << ",active=" << (firing ? "yes" : "no")
              << ",powered=" << (radio.powered ? "yes" : "no")
              << ",pending=" << (radio.pending ? "yes" : "no")
              << ",frames=" << framesQueued << '\n';
}
}
int main(int argc, char** argv) {
    if (argc != 2 || std::string(argv[1]) != "--simulate") {
        std::cerr << "usage: simulate_controller --simulate\n";
        return 2;
    }
    std::cerr << "OFFLINE SIMULATION: no SPI, GPIO, USB or RF\n";
    // Avoid coupling time to mock I/O overhead. TICK advances the clock.
    radio.queueCostUs = 0;
    radio.mayQueue = [] { return firing && !armed && framesQueued < MAX_FRAMES; };
    setup();
    flush();
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.size() > 4096) {
            stopTransmission("serial_error");
            flush();
            std::cout << "ERR,simulation_input_too_long\n";
        } else if (line == "STATE") {
            state();
        } else if (line.compare(0, 5, "TICK ") == 0) {
            uint64_t delta = 0;
            if (!number(line.substr(5), delta) ||
                delta > std::numeric_limits<uint64_t>::max() - fakeClockUs) {
                stopTransmission("serial_error");
                flush();
                std::cout << "ERR,simulation_clock\n";
            } else {
                // Deliberately one tick, not a catch-up loop. Large time jumps
                // model a delayed scheduler and cannot queue missed pairs.
                fakeClockUs += delta;
                step();
            }
        } else if (line == "FAULT queue") {
            radio.queueResult = false;
        } else if (line == "FAULT stuck") {
            radio.stuck = true;
        } else if (line == "FAULT power") {
            radio.powerUpResult = false;
        } else {
            Serial.feed(line + "\n");
            while (Serial.available()) step();
        }
        // Explicit response boundary for the trace protocol only.
        std::cout << "SIM_END\n" << std::flush;
    }
    stopTransmission("stop");
    flush();
    return 0;
}
