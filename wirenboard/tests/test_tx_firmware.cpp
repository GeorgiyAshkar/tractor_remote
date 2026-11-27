// Offline integration of the existing firmware and candidate register driver.
// The preprocessor alias is confined to this test; no production firmware changes.
#define TRACTOR_TX_NATIVE
#define TxRadio LegacyTestRadio
#include "../../rf_nano_controller/tests/support/tx_radio.h"
#undef TxRadio
#include "../native/bounded_tx.h"
#include <array>
#include <cstring>
#include <iostream>

uint64_t fakeClockUs = 0;
uint32_t fakeReadCostUs = 0, fakePrintCostUs = 0, fakeBuildCostUs = 0;
bool fakeBuildResult = true;
unsigned int fakeBuildCalls = 0;
FakeSerial Serial;
static bool permitted();
static uint64_t clockUs() { return fakeClockUs; }

class MockBus final : public wb7::TxBus {
public:
    std::array<std::array<uint8_t, 5>, 32> regs{};
    unsigned queued = 0, highCalls = 0;
    uint64_t raisedAt = 0;
    uint32_t enqueueCost = 0, powerCost = 0, highCost = 0, readCost = 0;
    bool high = false;
    bool ceLow() override { high = false; return true; }
    bool ceHigh() override {
        assert(!high && queued == 2 && regs[0][0] == 0x72);
        high = true; raisedAt = fakeClockUs; ++highCalls;
        fakeClockUs += highCost;
        return true;
    }
    bool write(uint8_t reg, const uint8_t* data, std::size_t size) override {
        assert(reg < regs.size() && size <= 5);
        if (reg == 7) regs[reg][0] &= static_cast<uint8_t>(~data[0]);
        else std::memcpy(regs[reg].data(), data, size);
        if (reg == 0 && data[0] == 0x72) fakeClockUs += powerCost;
        return true;
    }
    bool read(uint8_t reg, uint8_t* data, std::size_t size) override {
        if (high) fakeClockUs += readCost;
        if (high && fakeClockUs - raisedAt >= 800) {
            queued = 0; regs[7][0] |= 0x20;
        }
        if (reg == 0x17) data[0] = queued == 0 ? 0x10 : 0;
        else std::memcpy(data, regs[reg].data(), size);
        return true;
    }
    bool command(uint8_t op) override {
        assert(op == 0xe1 || op == 0xe2);
        if (op == 0xe1) queued = 0;
        return true;
    }
    bool enqueue(const uint8_t*, std::size_t size) override {
        assert(!high && size == 22 && queued < 2);
        ++queued; fakeClockUs += enqueueCost; return true;
    }
    bool off() const { return !high && !queued && regs[0][0] == 0x70; }
};
class TxRadio {
public:
    MockBus bus;
    wb7::BoundedTx tx{bus, clockUs, permitted};
    bool begin() { return tx.initialize() == wb7::TxResult::ok; }
    bool powerUp(uint8_t channel) { return tx.start(channel, clockUs()) == wb7::TxResult::ok; }
    bool queuePair(const uint8_t* a, const uint8_t* b, uint8_t size) {
        if (tx.poll(clockUs()) != wb7::TxResult::ok) return false;
        return tx.queuePair(a,b,size,clockUs()) == wb7::TxResult::ok;
    }
    bool pairDone() { return tx.poll(clockUs()) == wb7::TxResult::complete; }
    void sleep() { tx.stop(); }
};
#include "../../rf_nano_controller/rf_nano_controller.ino"

static bool permitted() {
    return firing && !armed &&
        static_cast<uint32_t>(millis() - heartbeatAtMs) < HEARTBEAT_TIMEOUT_MS &&
        static_cast<uint32_t>(micros() - burstStartedUs) < MAX_BURST_US;
}
static void command(const char* line) { Serial.feed(std::string(line) + "\n"); loop(); }
static void tick(uint64_t now) { assert(now >= fakeClockUs); fakeClockUs = now; loop(); }
static void start() {
    setup(); assert(radio.bus.off());
    command("ARM LF f6 1234abcd"); assert(armed && radio.bus.off());
    command("FIRE 1234abcd"); assert(firing);
}
static void checkStopped(unsigned count, bool fault) {
    assert(!firing && radio.bus.off() && radio.bus.highCalls == count);
    assert(radio.tx.state() == (fault ? wb7::TxState::fault : wb7::TxState::off));
}
int main(int argc, char** argv) {
    if (argc != 2) return 2;
    const std::string scenario = argv[1];
    if (scenario == "normal") {
        start(); tick(5000); assert(framesQueued == 2 && radio.bus.high);
        tick(6000); assert(!radio.bus.high); command("STOP"); checkStopped(1, false);
    } else if (scenario == "heartbeat") {
        start(); radio.bus.enqueueCost = 700;
        tick(99000); checkStopped(0, true);
    } else if (scenario == "warming") {
        radio.bus.powerCost = 4000; start(); tick(5000); checkStopped(0, false);
    } else if (scenario == "ce_delay") {
        start(); radio.bus.highCost = 2100; tick(5000); checkStopped(1, true);
    } else if (scenario == "completion_delay") {
        start(); tick(5000); radio.bus.readCost = 600;
        tick(6000); tick(8000); checkStopped(1, true);
    } else if (scenario == "full" || scenario == "deadline") {
        start();
        for (uint64_t t=1000; t<=1000000 && firing; t+=1000) {
            if (t == 995000 && scenario == "deadline") radio.bus.enqueueCost = 1000;
            tick(t);
            if (t % 25000 == 0 && firing) command("KEEP 1234abcd");
        }
        checkStopped(scenario == "full" ? 100 : 99, scenario == "deadline");
    } else return 2;
    std::cout << scenario << ": passed\n";
    return 0;
}
