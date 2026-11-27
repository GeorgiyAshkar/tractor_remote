#pragma once
#include "radio_profile.h"

// Register-level TX candidate, currently for simulated buses only.
// No implementation of TxBus backed by a physical device is provided.
namespace wb7 {
struct TxBus : RegisterBus {
    virtual bool enqueue(const uint8_t* data, std::size_t size) = 0;
    virtual bool ceHigh() = 0;
};
enum class TxState { off, warming, ready, pending, fault };
enum class TxResult { ok, waiting, complete, rejected, fault };

class BoundedTx {
    TxBus& bus_;
    uint64_t (*clock_)();
    bool (*permit_)();
    TxState state_ = TxState::off;
    uint64_t start_ = 0, warm_ = 0, pair_ = 0, last_ = 0;
    unsigned frames_ = 0;
    bool clockKnown_ = false;
    bool readEquals(uint8_t reg, uint8_t expected) {
        uint8_t v = 0;
        return bus_.read(reg, &v, 1) && v == expected;
    }
    bool empty() {
        uint8_t v = 0;
        return bus_.read(0x17, &v, 1) && (v & 0x10) != 0;
    }
    bool shutdown() {
        const bool idle = safeIdle(bus_);
        const bool config = readEquals(0x00, 0x70);
        const bool fifo = empty();
        return idle && config && fifo;
    }
    TxResult fail() {
        state_ = TxState::fault;
        shutdown();
        return TxResult::fault;
    }
    bool timeValid(uint64_t now) {
        if (clockKnown_ && now < last_) return false;
        last_ = now;
        clockKnown_ = true;
        return true;
    }
    uint64_t sample(uint64_t fallback) const { return clock_ ? clock_() : fallback; }
    bool permitted() const { return !permit_ || permit_(); }
public:
    // Null callbacks are for deterministic legacy mock tests only.
    explicit BoundedTx(TxBus& bus, uint64_t (*clock)() = nullptr,
                       bool (*permit)() = nullptr)
        : bus_(bus), clock_(clock), permit_(permit) {}
    BoundedTx(const BoundedTx&) = delete;
    BoundedTx& operator=(const BoundedTx&) = delete;
    TxState state() const { return state_; }
    unsigned frames() const { return frames_; }
    // Explicit initialization/recovery only. Never called automatically.
    TxResult initialize() {
        if (state_ != TxState::off && state_ != TxState::fault)
            return TxResult::rejected;
        if (!configureIdle(bus_) || !shutdown()) return fail();
        state_ = TxState::off;
        frames_ = 0;
        clockKnown_ = false;
        return TxResult::ok;
    }
    TxResult start(uint8_t channel, uint64_t now) {
        if (state_ != TxState::off || (channel != 15 && channel != 31))
            return TxResult::rejected;
        // Revalidate the idle profile for each burst, including after a reset.
        if (!timeValid(now) || !configureIdle(bus_) || !bus_.ceLow() ||
            !bus_.command(0xe1) || !writeOne(bus_, 0x05, channel) ||
            !writeOne(bus_, 0x00, 0x72) || !readEquals(0x05, channel) ||
            !readEquals(0x00, 0x72)) return fail();
        start_ = now;
        warm_ = sample(now);
        if (!timeValid(warm_) || warm_ - start_ >= 1000000 || !permitted()) return fail();
        frames_ = 0;
        state_ = TxState::warming;
        return TxResult::ok;
    }
    TxResult poll(uint64_t now) {
        if (state_ == TxState::fault) return TxResult::fault;
        if (state_ == TxState::off) return TxResult::complete;
        if (!timeValid(now)) return fail();
        if (now - start_ >= 1000000) return stop();
        if (state_ == TxState::warming) {
            if (now - warm_ < 5000) return TxResult::waiting;
            state_ = TxState::ready;
            return TxResult::ok;
        }
        if (state_ == TxState::pending) {
            if (now - pair_ >= 2000) return fail();
            if (now - pair_ < 1000) return TxResult::waiting;
            uint8_t fifo = 0, status = 0;
            if (!bus_.read(0x17, &fifo, 1) || !bus_.read(0x07, &status, 1))
                return fail();
            const uint64_t observed = sample(now);
            if (!timeValid(observed) || observed - pair_ >= 2000 ||
                observed - start_ >= 1000000 || !permitted()) return fail();
            if ((status & 0x10) != 0) return fail(); // unexpected MAX_RT
            if (!(fifo & 0x10) || !(status & 0x20)) return TxResult::waiting;
            if (!bus_.ceLow()) return fail();
            state_ = TxState::ready;
            if (frames_ == 200) return stop();
            return TxResult::complete;
        }
        return TxResult::ok;
    }
    TxResult queuePair(const uint8_t* a, const uint8_t* b, std::size_t size, uint64_t now) {
        if (state_ != TxState::ready || !a || !b || a == b || size != 22)
            return TxResult::rejected;
        if (!timeValid(now)) return fail();
        if (now - start_ >= 1000000) return stop();
        // Do not begin a pair too close to the burst deadline, or catch up.
        if (now - start_ > 995000 || frames_ >= 200 ||
            (frames_ && now - pair_ < 10000)) return TxResult::rejected;
        if (!bus_.ceLow() || !bus_.command(0xe1) || !empty() ||
            !writeOne(bus_, 0x07, 0x70) || !bus_.enqueue(a, size) ||
            !bus_.enqueue(b, size)) return fail();
        // Recheck authorization and actual elapsed time AFTER queue I/O.
        const uint64_t beforeCe = sample(now);
        if (!timeValid(beforeCe) || beforeCe - start_ > 995000 ||
            (frames_ && beforeCe - pair_ < 10000) || !permitted()) return fail();
        if (!bus_.ceHigh()) return fail();
        const uint64_t afterCe = sample(beforeCe);
        if (!timeValid(afterCe) || afterCe - beforeCe >= 2000 ||
            afterCe - start_ >= 1000000 || !permitted()) return fail();
        pair_ = beforeCe;
        frames_ += 2;
        state_ = TxState::pending;
        return TxResult::ok;
    }
    TxResult stop() {
        const bool wasFault = state_ == TxState::fault;
        const bool stopped = shutdown();
        state_ = stopped && !wasFault ? TxState::off : TxState::fault;
        return state_ == TxState::off ? TxResult::complete : TxResult::fault;
    }
};
} // namespace wb7
