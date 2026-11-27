// Native mock only: does not access hardware.
#include "../native/radio_profile.h"
#include <array>
#include <cassert>
#include <cstring>
#include <vector>

struct Mock : wb7::RegisterBus {
    std::array<std::array<uint8_t, 5>, 32> regs{};
    std::vector<unsigned> ops;
    bool failLow = false;
    int failWrite = -1;
    int corruptRead = -1;
    bool ceLow() override { ops.push_back(0x100); return !failLow; }
    bool write(uint8_t reg, const uint8_t* p, std::size_t size) override {
        ops.push_back(0x200 + reg);
        assert(size <= 5 && reg < 32);
        if (reg == failWrite) return false;
        std::memcpy(regs[reg].data(), p, size);
        return true;
    }
    bool read(uint8_t reg, uint8_t* p, std::size_t size) override {
        ops.push_back(0x300 + reg);
        std::memcpy(p, regs[reg].data(), size);
        if (reg == corruptRead) p[0] ^= 1;
        return true;
    }
    bool command(uint8_t opcode) override {
        assert(opcode == 0xe1 || opcode == 0xe2);
        ops.push_back(0x400 + opcode);
        return true;
    }
};
int main() {
    Mock good;
    assert(wb7::configureIdle(good));
    assert(good.ops.front() == 0x100);
    assert(good.regs[0][0] == 0x70);
    assert(good.regs[6][0] == 1);
    for (auto b : good.regs[0x10]) assert(b == 0x55);
    Mock low;
    low.failLow = true;
    assert(!wb7::configureIdle(low));
    assert(low.ops.size() == 3);
    assert(low.regs[0][0] == 0x70);
    Mock badWrite;
    badWrite.failWrite = 6;
    assert(!wb7::configureIdle(badWrite));
    assert(badWrite.ops.back() == 0x4e1);
    Mock badRead;
    badRead.corruptRead = 0x10;
    assert(!wb7::configureIdle(badRead));
    assert(badRead.ops.back() == 0x4e1);
    assert(badRead.regs[0][0] == 0x70);
}
