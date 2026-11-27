// Monotonic-clock simulation only. No hardware transport is linked.
#define TRACTOR_TX_NATIVE
#include "../../rf_nano_controller/tests/support/tx_radio.h"
#include <chrono>
#include <cerrno>
#include <csignal>
#include <cstdio>
#include <fcntl.h>
#include <poll.h>
#include <unistd.h>

uint64_t fakeClockUs = 0;
uint32_t fakeReadCostUs = 0, fakePrintCostUs = 0, fakeBuildCostUs = 0;
bool fakeBuildResult = true;
unsigned int fakeBuildCalls = 0;
FakeSerial Serial;
#include "../../rf_nano_controller/rf_nano_controller.ino"

namespace {
using Clock = std::chrono::steady_clock;
const auto origin = Clock::now();
void updateClock() {
    fakeClockUs = static_cast<uint64_t>(std::chrono::duration_cast<
        std::chrono::microseconds>(Clock::now() - origin).count());
}
bool nonblocking(int fd) {
    const int flags = fcntl(fd, F_GETFL);
    return flags >= 0 && fcntl(fd, F_SETFL, flags | O_NONBLOCK) == 0;
}
bool flushOutput() {
    if (Serial.output.size() > 16384) return false;
    if (Serial.output.empty()) return true;
    const auto n = write(STDOUT_FILENO, Serial.output.data(), Serial.output.size());
    if (n > 0) { Serial.output.erase(0, static_cast<std::size_t>(n)); return true; }
    return n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR);
}
}
int main(int argc, char** argv) {
    if (argc != 2 || std::string(argv[1]) != "--simulate") {
        std::fprintf(stderr, "usage: simulate_daemon --simulate\n");
        return 2;
    }
    std::signal(SIGPIPE, SIG_IGN);
    if (!nonblocking(STDIN_FILENO) || !nonblocking(STDOUT_FILENO)) return 1;
    radio.queueCostUs = 0;
    radio.mayQueue = [] { return firing && !armed && framesQueued < MAX_FRAMES; };
    setup();
    // Distinct handshake marker: Python must never confuse this with a physical board.
    std::string marker = "SIMULATION,backend=wb7-native,rf=disabled\n";
    Serial.output.insert(0, marker);
    int result = 0;
    while (true) {
        updateClock();
        tickTransmission();
        if (!flushOutput()) { result = 1; break; }
        pollfd fds[2] = {{STDIN_FILENO, POLLIN, 0},
                         {STDOUT_FILENO, static_cast<short>(Serial.output.empty() ? 0 : POLLOUT), 0}};
        const int rc = poll(fds, 2, 1);
        if (rc < 0) { if (errno == EINTR) continue; result = 1; break; }
        if (fds[1].revents & (POLLERR | POLLHUP | POLLNVAL)) { result = 1; break; }
        if (fds[0].revents & (POLLERR | POLLNVAL)) { result = 1; break; }
        if (fds[0].revents & (POLLIN | POLLHUP)) {
            char input[48];
            const auto n = read(STDIN_FILENO, input, sizeof(input));
            if (n == 0) break;
            if (n < 0) {
                if (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) { result = 1; break; }
            } else {
                Serial.feed(std::string(input, static_cast<std::size_t>(n)));
            }
        }
        // A stalled parent cannot revive an expired operation with a late KEEP.
        updateClock();
        loop();
        radio.pairs.clear();
        radio.sleeps.clear();
    }
    updateClock();
    stopTransmission("stop");
    flushOutput(); // Best effort; never wait for a disconnected reader.
    return result;
}
