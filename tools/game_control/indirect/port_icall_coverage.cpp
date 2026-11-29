#include "port_icall_coverage.h"

#include <array>
#include <charconv>
#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <string>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#include <share.h>
#include <sys/stat.h>
#include <windows.h>
#endif

bool port_icall_coverage_enabled = false;

namespace {
constexpr size_t slot_count = 1u << 18;
constexpr uint32_t max_capacity = uint32_t(slot_count / 2);
constexpr std::array names = {"attempted", "resolved", "invoked", "returned"};

struct Key {
    uint32_t site, raw, resolved, phase;
    bool operator==(const Key&) const = default;
};

struct Counts { uint64_t seen, written, duplicate, dropped_capacity, dropped_sink; };
std::array<Key, slot_count> table{};
std::array<Counts, names.size()> counts{};
std::mutex mutex;
FILE* stream = nullptr;
uint32_t capacity = max_capacity, entries = 0;
uint64_t sequence = 0, next_attempt = 0;

uint32_t hash(const Key& key)
{
    uint32_t h = key.site * 0x9e3779b1u ^ key.raw * 0x85ebca6bu ^ key.resolved * 0xc2b2ae35u ^ key.phase;
    h = (h ^ (h >> 16)) * 0x7feb352du;
    return h ^ (h >> 15);
}

void record(const PortIcallAttempt& attempt, PortIcallPhase phase, uint32_t resolved)
{
    const auto index = static_cast<uint32_t>(phase);
    auto& stat = counts[index];
    ++stat.seen;
    if (!stream) { ++stat.dropped_sink; return; }
    const Key key{attempt.site, attempt.raw_target, resolved, index};
    size_t slot = hash(key) & (slot_count - 1);
    while (table[slot].site) {
        if (table[slot] == key) { ++stat.duplicate; return; }
        slot = (slot + 1) & (slot_count - 1);
    }
    if (entries >= capacity) { ++stat.dropped_capacity; return; }
    char target[16] = "null";
    if (phase != PortIcallPhase::attempted) std::snprintf(target, sizeof target, "%" PRIu32, resolved);
    const int written = std::fprintf(stream,
        "{\"schema\":1,\"kind\":\"indirect_coverage\",\"seq\":%" PRIu64 ",\"attempt_id\":%" PRIu64
        ",\"thread_id\":%" PRIu64 ",\"site\":%" PRIu32 ",\"phase\":\"%s\",\"raw_target\":%" PRIu32
        ",\"resolved_target\":%s}\n", sequence + 1, attempt.attempt_id, attempt.thread_id,
        attempt.site, names[index], attempt.raw_target, target);
    if (written < 0 || std::fflush(stream) != 0) {
        ++stat.dropped_sink;
        std::fclose(stream);
        stream = nullptr;
        return;
    }
    ++sequence;
    ++stat.written;
    table[slot] = key;
    ++entries;
}

void summary_to(FILE* file)
{
    std::fprintf(file, "{\"schema\":1,\"kind\":\"indirect_coverage_summary\",\"capacity\":%" PRIu32
                 ",\"retained\":%" PRIu64 ",\"phases\":{", capacity, sequence);
    for (size_t index = 0; index < names.size(); ++index) {
        const auto& s = counts[index];
        std::fprintf(file, "%s\"%s\":{\"seen\":%" PRIu64 ",\"written\":%" PRIu64
                     ",\"duplicate\":%" PRIu64 ",\"dropped_capacity\":%" PRIu64 ",\"dropped_sink\":%" PRIu64 "}",
                     index ? "," : "", names[index], s.seen, s.written, s.duplicate, s.dropped_capacity, s.dropped_sink);
    }
    std::fputs("}}\n", file);
}

void close_coverage()
{
    const std::lock_guard lock(mutex);
    if (stream) {
        summary_to(stream);
        const auto failed = std::ferror(stream);
        const auto status = std::fclose(stream);
        stream = nullptr;
        if (!failed && status == 0) return;
    }
    std::fputs("[icall-coverage] sink failed; fallback counts follow\n", stderr);
    summary_to(stderr);
}

#ifdef _WIN32
std::string env(const char* name)
{
    const DWORD needed = GetEnvironmentVariableA(name, nullptr, 0);
    if (!needed) return {};
    std::string value(needed, '\0');
    const DWORD written = GetEnvironmentVariableA(name, value.data(), needed);
    if (!written || written >= needed) return {};
    value.resize(written);
    return value;
}
#endif
}  // namespace

void port_icall_coverage_init()
{
#ifdef _WIN32
    const auto path = env("PORT_ICALL_COVERAGE");
    if (path.empty()) return;
    if (!env("PS3_NET_ONLINE").empty()) {
        std::fputs("[icall-coverage] use an offline or local-loopback run\n", stderr);
        return;
    }
    const auto limit = env("PORT_ICALL_COVERAGE_CAP");
    if (!limit.empty()) {
        const char* end = limit.data() + limit.size();
        const auto parsed = std::from_chars(limit.data(), end, capacity);
        if (parsed.ec != std::errc{} || parsed.ptr != end || capacity == 0 || capacity > max_capacity) {
            std::fputs("[icall-coverage] invalid row capacity\n", stderr);
            return;
        }
    }
    int fd = -1;
    constexpr int mode = _O_WRONLY | _O_CREAT | _O_EXCL | _O_BINARY | _O_NOINHERIT;
    if (_sopen_s(&fd, path.c_str(), mode, _SH_DENYWR, _S_IREAD | _S_IWRITE) == 0) {
        stream = _fdopen(fd, "wb");
        if (!stream) _close(fd);
    }
    if (!stream) {
        std::fputs("[icall-coverage] could not create a fresh trace file\n", stderr);
        return;
    }
    std::atexit(close_coverage);
    port_icall_coverage_enabled = true;
#endif
}

PortIcallAttempt port_icall_coverage_begin(uint32_t site, uint32_t raw, uint64_t thread)
{
    if (!port_icall_coverage_enabled || !site) return {};
    const std::lock_guard lock(mutex);
    const PortIcallAttempt attempt{site, raw, ++next_attempt, thread};
    record(attempt, PortIcallPhase::attempted, 0);
    return attempt;
}

void port_icall_coverage_event(const PortIcallAttempt& attempt, PortIcallPhase phase, uint32_t resolved)
{
    if (!attempt.site) return;
    const std::lock_guard lock(mutex);
    record(attempt, phase, resolved);
}
