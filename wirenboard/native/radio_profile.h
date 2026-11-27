#pragma once
#include <cstddef>
#include <cstdint>

// Register-level profile copied from the proven TxRadio configuration.
// No Linux hardware adapter or TX method exists here. A future adapter must
// obtain exclusive access and guarantee CE low before calling this function.
namespace wb7 {
struct RegisterBus {
    virtual ~RegisterBus() {}
    virtual bool ceLow() = 0;
    virtual bool write(uint8_t reg, const uint8_t* data, std::size_t size) = 0;
    virtual bool read(uint8_t reg, uint8_t* data, std::size_t size) = 0;
    virtual bool command(uint8_t opcode) = 0;
};
struct RegisterValue { uint8_t address, value; };
constexpr RegisterValue idleProfile[] = {
    {0x00, 0x70}, // CONFIG: powered down, no hardware CRC
    {0x01, 0x00}, {0x02, 0x00}, {0x03, 0x03}, {0x04, 0x00},
    {0x05, 0x0f}, {0x06, 0x01}, // 1 Mbps, PA_MIN
    {0x1c, 0x00}, {0x1d, 0x00}
};
inline bool writeOne(RegisterBus& bus, uint8_t reg, uint8_t value) {
    return bus.write(reg, &value, 1);
}
// Attempt every safety step even if an earlier one failed.
inline bool safeIdle(RegisterBus& bus) {
    const bool low = bus.ceLow();
    const bool down = writeOne(bus, 0x00, 0x70);
    const bool flush = bus.command(0xe1);
    return low && down && flush;
}
inline bool configureIdle(RegisterBus& bus) {
    if (!safeIdle(bus)) return false;
    for (const auto& reg : idleProfile) {
        if (!writeOne(bus, reg.address, reg.value)) {
            safeIdle(bus);
            return false;
        }
    }
    const uint8_t address[5] = {0x55, 0x55, 0x55, 0x55, 0x55};
    if (!bus.write(0x10, address, sizeof(address)) ||
        !writeOne(bus, 0x07, 0x70) || !bus.command(0xe2)) {
        safeIdle(bus);
        return false;
    }
    for (const auto& reg : idleProfile) {
        uint8_t value = 0;
        if (!bus.read(reg.address, &value, 1) || value != reg.value) {
            safeIdle(bus);
            return false;
        }
    }
    uint8_t actual[5] = {};
    if (!bus.read(0x10, actual, sizeof(actual))) {
        safeIdle(bus);
        return false;
    }
    for (std::size_t i = 0; i < sizeof(actual); ++i) {
        if (actual[i] != address[i]) {
            safeIdle(bus);
            return false;
        }
    }
    return true;
}
} // namespace wb7
