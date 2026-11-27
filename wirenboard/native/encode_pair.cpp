// Offline native entry point. No SPI, GPIO, USB or RF access.
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "../../rf_nano_controller/tx_frame_builder.h"

static bool number(const char* s, unsigned long max, unsigned long& value) {
    if (!s || !*s) return false;
    for (const char* p = s; *p; ++p)
        if (*p < '0' || *p > '9') return false;
    errno = 0;
    char* end = nullptr;
    value = std::strtoul(s, &end, 10);
    return !errno && *end == '\0' && value <= max;
}
static void hex(const uint8_t* frame) {
    for (unsigned i = 0; i < CONTROLLER_FRAME_SIZE; ++i)
        std::printf("%02x", static_cast<unsigned>(frame[i]));
}
int main(int argc, char** argv) {
    unsigned long counter, elapsed, queued;
    if (argc != 5 || std::strlen(argv[1]) != 2 ||
        !number(argv[2], 255, counter) || !number(argv[3], 999, elapsed) ||
        !number(argv[4], 198, queued) || queued % 2 != 0) {
        std::fprintf(stderr, "usage: encode_pair ACTION COUNTER_DEC ELAPSED_MS QUEUED_EVEN\n");
        return 2;
    }
    const int8_t index = findControllerAction(argv[1]);
    if (index < 0) {
        std::fprintf(stderr, "unknown action\n");
        return 2;
    }
    uint8_t a[CONTROLLER_FRAME_SIZE], b[CONTROLLER_FRAME_SIZE];
    if (!buildControllerPair(static_cast<uint8_t>(index), static_cast<uint8_t>(counter),
                             static_cast<uint32_t>(elapsed), static_cast<uint16_t>(queued), a, b))
        return 1;
    std::printf("%u,", static_cast<unsigned>(CONTROLLER_ACTIONS[index].channel));
    hex(a); std::printf(","); hex(b); std::printf("\n");
    return 0;
}
