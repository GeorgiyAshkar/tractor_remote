// Linux-only idle diagnostic. No TX payload or CE-high operation is exposed.
#include "radio_profile.h"
#include <linux/gpio.h>
#include <linux/spi/spidev.h>
#include <sys/ioctl.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <climits>
#include <stdexcept>

namespace {
class Fd {
    int fd_ = -1;
public:
    Fd() = default;
    ~Fd() { if (fd_ >= 0) ::close(fd_); }
    Fd(const Fd&) = delete;
    Fd& operator=(const Fd&) = delete;
    int get() const { return fd_; }
    void adopt(int fd) { fd_ = fd; }
    void openDevice(const char* path) {
        fd_ = ::open(path, O_RDWR | O_CLOEXEC | O_NOFOLLOW);
        if (fd_ < 0) throw std::runtime_error("open device failed");
        struct stat st{};
        if (::fstat(fd_, &st) < 0 || !S_ISCHR(st.st_mode))
            throw std::runtime_error("not a character device");
    }
};
class IdleBus final : public wb7::RegisterBus {
    Fd chip_, ce_, spi_;
    bool ready_ = false;
    bool transfer(const uint8_t* tx, uint8_t* rx, unsigned size) {
        if (!ready_) return false;
        spi_ioc_transfer msg{};
        msg.tx_buf = reinterpret_cast<uintptr_t>(tx);
        msg.rx_buf = reinterpret_cast<uintptr_t>(rx);
        msg.len = size;
        msg.speed_hz = 1000000;
        msg.bits_per_word = 8;
        return ::ioctl(spi_.get(), SPI_IOC_MESSAGE(1), &msg) == static_cast<int>(size);
    }
public:
    IdleBus(const char* spi, const char* chip, unsigned offset) {
        // Request output LOW atomically. Never acquire SPI before CE is low.
        chip_.openDevice(chip);
        gpiohandle_request req{};
        req.lineoffsets[0] = offset;
        req.flags = GPIOHANDLE_REQUEST_OUTPUT;
        req.default_values[0] = 0;
        req.lines = 1;
        std::strncpy(req.consumer_label, "wb7-nrf24-idle", sizeof(req.consumer_label)-1);
        if (::ioctl(chip_.get(), GPIO_GET_LINEHANDLE_IOCTL, &req) < 0)
            throw std::runtime_error("GPIO request failed (ABI v1 or line unavailable)");
        ce_.adopt(req.fd);
        if (::fcntl(ce_.get(), F_SETFD, FD_CLOEXEC) < 0 || !ceLow())
            throw std::runtime_error("cannot guarantee CE low");
        spi_.openDevice(spi);
        if (::flock(spi_.get(), LOCK_EX | LOCK_NB) < 0)
            throw std::runtime_error("SPI device locked");
        uint8_t mode = SPI_MODE_0, bits = 8, lsb = 0;
        uint32_t speed = 1000000;
        if (::ioctl(spi_.get(), SPI_IOC_WR_MODE, &mode) < 0 ||
            ::ioctl(spi_.get(), SPI_IOC_WR_BITS_PER_WORD, &bits) < 0 ||
            ::ioctl(spi_.get(), SPI_IOC_WR_LSB_FIRST, &lsb) < 0 ||
            ::ioctl(spi_.get(), SPI_IOC_WR_MAX_SPEED_HZ, &speed) < 0 ||
            ::ioctl(spi_.get(), SPI_IOC_RD_MODE, &mode) < 0 ||
            ::ioctl(spi_.get(), SPI_IOC_RD_BITS_PER_WORD, &bits) < 0 ||
            ::ioctl(spi_.get(), SPI_IOC_RD_LSB_FIRST, &lsb) < 0 ||
            ::ioctl(spi_.get(), SPI_IOC_RD_MAX_SPEED_HZ, &speed) < 0 ||
            mode != SPI_MODE_0 || bits != 8 || lsb != 0 || speed != 1000000)
            throw std::runtime_error("SPI configuration failed");
        ready_ = true;
    }
    ~IdleBus() override { if (ready_) wb7::safeIdle(*this); }
    bool ceLow() override {
        gpiohandle_data data{};
        return ce_.get() >= 0 &&
            ::ioctl(ce_.get(), GPIOHANDLE_SET_LINE_VALUES_IOCTL, &data) == 0;
    }
    bool write(uint8_t reg, const uint8_t* data, std::size_t size) override {
        // Strict idle-only allowlist, not an arbitrary register writer.
        bool allowed = false;
        for (const auto& r : wb7::idleProfile)
            if (reg == r.address && size == 1 && data[0] == r.value) allowed = true;
        if (reg == 0x07 && size == 1 && data[0] == 0x70) allowed = true;
        if (reg == 0x10 && size == 5) {
            allowed = true;
            for (unsigned i = 0; i < 5; ++i) if (data[i] != 0x55) allowed = false;
        }
        if (!allowed) return false;
        uint8_t tx[6]{}, rx[6]{};
        tx[0] = 0x20 | reg;
        std::memcpy(tx + 1, data, size);
        return transfer(tx, rx, static_cast<unsigned>(size + 1));
    }
    bool read(uint8_t reg, uint8_t* data, std::size_t size) override {
        if (reg > 0x1f || size < 1 || size > 5) return false;
        uint8_t tx[6]{}, rx[6]{};
        std::memset(tx, 0xff, sizeof(tx));
        tx[0] = reg;
        if (!transfer(tx, rx, static_cast<unsigned>(size + 1))) return false;
        std::memcpy(data, rx + 1, size);
        return true;
    }
    bool command(uint8_t opcode) override {
        if (opcode != 0xe1 && opcode != 0xe2) return false;
        uint8_t rx = 0;
        return transfer(&opcode, &rx, 1);
    }
};
bool offsetValue(const char* s, unsigned& offset) {
    if (!s || !*s) return false;
    for (const char* p = s; *p; ++p) if (*p < '0' || *p > '9') return false;
    errno = 0;
    char* end = nullptr;
    const unsigned long n = std::strtoul(s, &end, 10);
    if (errno || *end || n > UINT_MAX) return false;
    offset = static_cast<unsigned>(n);
    return true;
}
bool deviceName(const char* s, const char* prefix, bool dotted) {
    const std::size_t n = std::strlen(prefix);
    if (std::strncmp(s, prefix, n)) return false;
    s += n;
    if (*s < '0' || *s > '9') return false;
    while (*s >= '0' && *s <= '9') ++s;
    if (!dotted) return *s == '\0';
    if (*s++ != '.' || *s < '0' || *s > '9') return false;
    while (*s >= '0' && *s <= '9') ++s;
    return *s == '\0';
}
}
int main(int argc, char** argv) {
    unsigned offset = 0;
    if (argc != 5 || std::strcmp(argv[1], "--verified-wiring") ||
        !deviceName(argv[2], "/dev/spidev", true) ||
        !deviceName(argv[3], "/dev/gpiochip", false) || !offsetValue(argv[4], offset)) {
        std::fprintf(stderr, "usage: probe_idle --verified-wiring /dev/spidevX.Y /dev/gpiochipN OFFSET\n");
        return 2;
    }
    try {
        IdleBus bus(argv[2], argv[3], offset);
        const bool configured = wb7::configureIdle(bus);
        const bool stopped = wb7::safeIdle(bus);
        uint8_t config = 0, fifo = 0;
        const bool verifiedIdle = bus.read(0x00, &config, 1) && config == 0x70 &&
            bus.read(0x17, &fifo, 1) && (fifo & 0x10) != 0;
        if (!configured || !stopped || !verifiedIdle) {
            std::fprintf(stderr, "idle configuration/readback or cleanup failed; disconnect radio power\n");
            return 1;
        }
        std::puts("Idle register profile verified; CE requested low, radio powered down; no TX.");
        return 0;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "%s; no TX requested; verify wiring and radio power\n", e.what());
        return 1;
    }
}
