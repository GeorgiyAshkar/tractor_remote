#include "../native/bounded_tx.h"
#include <array>
#include <cassert>
#include <cstring>
#include <iostream>
#include <vector>

using namespace wb7;
struct Mock final : TxBus {
    std::array<std::array<uint8_t, 5>, 32> regs{};
    std::vector<std::array<uint8_t, 22>> fifo;
    bool ce = false, lowFails = false;
    unsigned calls = 0, failAt = 0, highCalls = 0, maxFifo = 0;
    bool success() { return ++calls != failAt; }
    bool ceLow() override { if (!success() || lowFails) return false; ce = false; return true; }
    bool ceHigh() override {
        if (!success()) return false;
        assert(!ce && regs[0][0] == 0x72 && fifo.size() == 2);
        ce = true; ++highCalls; return true;
    }
    bool write(uint8_t reg, const uint8_t* data, std::size_t size) override {
        if (!success()) return false;
        assert(reg < 32 && size <= 5);
        if (reg == 7) regs[reg][0] &= static_cast<uint8_t>(~data[0]);
        else std::memcpy(regs[reg].data(), data, size);
        return true;
    }
    bool read(uint8_t reg, uint8_t* data, std::size_t size) override {
        if (!success()) return false;
        if (reg == 0x17) { assert(size == 1); data[0] = fifo.empty() ? 0x10 : 0; }
        else std::memcpy(data, regs[reg].data(), size);
        return true;
    }
    bool command(uint8_t op) override {
        if (!success()) return false;
        assert(op == 0xe1 || op == 0xe2);
        if (op == 0xe1) fifo.clear();
        return true;
    }
    bool enqueue(const uint8_t* data, std::size_t size) override {
        if (!success()) return false;
        assert(!ce && size == 22 && fifo.size() < 2);
        std::array<uint8_t, 22> frame{};
        std::memcpy(frame.data(), data, size);
        fifo.push_back(frame);
        if (fifo.size() > maxFifo) maxFifo = fifo.size();
        return true;
    }
    void finish() { assert(ce); fifo.clear(); regs[7][0] |= 0x20; }
    bool off() const { return !ce && fifo.empty() && regs[0][0] == 0x70; }
};
const uint8_t a[22] = {1}, b[22] = {2};
void ready(BoundedTx& tx) {
    assert(tx.initialize() == TxResult::ok);
    assert(tx.start(31, 0) == TxResult::ok);
    assert(tx.poll(4999) == TxResult::waiting);
    assert(tx.poll(5000) == TxResult::ok);
}
int main() {
    {
        Mock m; BoundedTx tx(m); ready(tx);
        assert(tx.queuePair(a,b,21,5000) == TxResult::rejected);
        assert(tx.queuePair(a,b,22,5000) == TxResult::ok);
        assert(m.fifo[0][0] == 1 && m.fifo[1][0] == 2);
        assert(tx.queuePair(a,b,22,5001) == TxResult::rejected);
        m.finish();
        assert(tx.poll(5999) == TxResult::waiting);
        assert(tx.poll(6000) == TxResult::complete);
        assert(!m.ce && tx.frames() == 2);
        assert(tx.queuePair(a,b,22,14999) == TxResult::rejected);
        assert(tx.stop() == TxResult::complete && m.off());
    }
    {
        Mock m; BoundedTx tx(m); ready(tx);
        for (unsigned i = 0; i < 100; ++i) {
            uint64_t now = 5000 + 10000ULL*i;
            assert(tx.queuePair(a,b,22,now) == TxResult::ok);
            m.finish(); assert(tx.poll(now+1000) == TxResult::complete);
        }
        assert(tx.frames() == 200 && m.highCalls == 100 && m.maxFifo == 2 && m.off());
        assert(tx.queuePair(a,b,22,999000) == TxResult::rejected);
    }
    {
        Mock m; BoundedTx tx(m); ready(tx);
        assert(tx.queuePair(a,b,22,5000) == TxResult::ok);
        assert(tx.poll(6999) == TxResult::waiting);
        assert(tx.poll(7000) == TxResult::fault && m.off());
        assert(tx.start(31,8000) == TxResult::rejected);
        assert(tx.stop() == TxResult::fault);
        assert(tx.initialize() == TxResult::ok && m.off());
    }
    {
        Mock m; BoundedTx tx(m); ready(tx);
        assert(tx.queuePair(a,b,22,996000) == TxResult::rejected);
        assert(tx.poll(1000000) == TxResult::complete && m.off());
        assert(m.highCalls == 0);
    }
    {
        Mock m; BoundedTx tx(m); ready(tx);
        assert(tx.poll(4999) == TxResult::fault && m.off());
        assert(tx.start(9,6000) == TxResult::rejected);
    }
    {
        Mock m; BoundedTx tx(m); ready(tx);
        assert(tx.queuePair(a,b,22,5000) == TxResult::ok);
        m.regs[7][0] |= 0x10;
        assert(tx.poll(6000) == TxResult::fault && m.off());
    }
    {
        Mock m; BoundedTx tx(m); ready(tx);
        assert(tx.queuePair(a,b,22,5000) == TxResult::ok);
        m.lowFails = true;
        assert(tx.stop() == TxResult::fault);
        assert(m.fifo.empty() && m.regs[0][0] == 0x70);
        assert(m.ce); // failed CE cannot be claimed low
        assert(tx.start(31,6000) == TxResult::rejected);
    }
    unsigned queueOps = 0;
    { Mock m; BoundedTx tx(m); ready(tx); unsigned before = m.calls;
      assert(tx.queuePair(a,b,22,5000) == TxResult::ok); queueOps = m.calls-before; }
    for (unsigned i=1; i<=queueOps; ++i) {
        Mock m; BoundedTx tx(m); ready(tx); m.failAt = m.calls+i;
        assert(tx.queuePair(a,b,22,5000) == TxResult::fault);
        assert(m.off() && m.highCalls == 0 && tx.state() == TxState::fault);
    }
    std::cout << "7 scenarios + " << queueOps << " injected queue failures passed\n";
}
