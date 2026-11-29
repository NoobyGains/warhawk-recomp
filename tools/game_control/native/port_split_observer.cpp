#include "port_split_observer.h"

#include <array>
#include <charconv>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <optional>
#include <string>

#if defined(_WIN32)
#include <fcntl.h>
#include <io.h>
#include <share.h>
#include <sys/stat.h>
#include <windows.h>
#endif

extern "C" {
extern void (*g_port_split_observer_flip)(unsigned long long flip);
extern uint8_t* vm_base;
}

bool port_split_observer_enabled = false;

namespace {
constexpr uint32_t kLocalPlayers = 0x0088E100;
constexpr uint32_t kPlayerRecords = 0x0097AD80;
constexpr uint32_t kPlayerStride = 0x9B0;
constexpr uint32_t kCameras = 0x00BBF020;
constexpr uint32_t kHeroClass = 0x007A85A0;
constexpr uint32_t kChunkActiveBits = 0x0085A024;
constexpr uint32_t kStatsRows = 0x00ADF728;
constexpr uint32_t kStatsStride = 0x3FC;
constexpr uint32_t kGameMilliseconds = 0x0085B314;
constexpr uint32_t kSessionState = 0x0085CB6C;
constexpr uint32_t kMatchMode = 0x00A572FA;
constexpr uint32_t kRoundPhase = 0x00A572FB;

using Vec = std::array<float, 3>;
using Clock = std::chrono::steady_clock;

struct Player {
    uint32_t record = 0;
    uint32_t hero = 0;
    int network_slot = -1;
};

struct Aim {
    bool observed = false;
    uint32_t target = 0;
    std::optional<uint16_t> target_actor_id;
    std::optional<Vec> direction;
    std::optional<Vec> point;
};

std::mutex output_mutex;
FILE* output = nullptr;
Clock::time_point start;
unsigned long long latest_flip = 0;
unsigned long long sequence = 0;
unsigned every = 1;

// Read only committed bytes. A faulting raw guest load can commit an arena page.
bool read_guest(uint32_t ea, void* out, size_t bytes)
{
    if (ea < 0x10000 || uint64_t(ea) + bytes > 0x7FFF0000)
        return false;
#if defined(PORT_SPLIT_OBSERVER_TEST)
    extern bool test_read_guest(uint32_t, void*, size_t);
    return test_read_guest(ea, out, bytes);
#elif defined(_WIN32)
    SIZE_T count = 0;
    return vm_base && ReadProcessMemory(GetCurrentProcess(), vm_base + ea, out, bytes, &count) && count == bytes;
#else
    return false;
#endif
}

uint32_t word(const uint8_t* bytes)
{
    return (uint32_t(bytes[0]) << 24) | (uint32_t(bytes[1]) << 16) | (uint32_t(bytes[2]) << 8) | bytes[3];
}

std::optional<uint32_t> read_word(uint32_t ea)
{
    uint8_t bytes[4];
    if (!read_guest(ea, bytes, sizeof bytes)) return std::nullopt;
    return word(bytes);
}

uint32_t ptr(uint32_t ea) { return read_word(ea).value_or(0); }

int byte(uint32_t ea)
{
    uint8_t value = 0;
    return read_guest(ea, &value, 1) ? value : -1;
}

bool object_ea(uint32_t ptr)
{
    return ptr >= 0x10000 && ptr <= 0x7FFE0000 && (ptr & 3) == 0;
}

std::optional<uint16_t> short_value(uint32_t ea)
{
    uint8_t bytes[2];
    if (!read_guest(ea, bytes, sizeof bytes)) return std::nullopt;
    return (uint16_t(bytes[0]) << 8) | bytes[1];
}

std::optional<float> f32(const uint8_t* bytes)
{
    uint32_t bits = word(bytes);
    float value;
    std::memcpy(&value, &bits, sizeof value);
    if (!std::isfinite(value) || bits == 0xBDBDBDBD)
        return std::nullopt;
    return value;
}

std::optional<Vec> vec3(const uint8_t* bytes)
{
    const auto x = f32(bytes), y = f32(bytes + 4), z = f32(bytes + 8);
    if (!x || !y || !z)
        return std::nullopt;
    return Vec{*x, *y, *z};
}

std::optional<Vec> object_position(uint32_t object)
{
    const uint32_t node = ptr(object + 0xC);
    uint8_t bytes[12];
    if (!object_ea(node) || !read_guest((node + 0x40) & ~0xFu, bytes, sizeof bytes))
        return std::nullopt;
    return vec3(bytes);
}

Player player(int seat)
{
    const uint32_t record = ptr(kLocalPlayers + 4 * seat);
    if (!object_ea(record))
        return {};
    const int id = byte(record + 0x11);
    if (id < 0 || id >= 32 || record != kPlayerRecords + kPlayerStride * id)
        return {};
    const uint32_t hero = ptr(record + 4);
    if (!object_ea(hero) || ptr(hero) != kHeroClass || ptr(hero + 0x7D0) != record)
        return {record, 0, id};
    return {record, hero, id};
}

std::optional<float> health(uint32_t hero)
{
    uint8_t pool[12];
    if (!read_guest(hero + 0x18, pool, sizeof pool))
        return std::nullopt;
    const auto max = f32(pool), current = f32(pool + 8);
    if (!max || !current || *max <= 0 || *current < 0 || *current > *max)
        return std::nullopt;
    return current;
}

Aim aim(uint32_t hero)
{
    uint8_t bytes[0x58];
    if (!read_guest(hero + 0xD60, bytes, sizeof bytes) || word(bytes + 0x50) != hero || word(bytes + 0x54) != 1)
        return {};

    Aim result;
    const uint32_t target = word(bytes + 0x30), chunk = word(bytes + 0x34);
    if (!target && chunk == UINT32_MAX) {
        result.observed = true;
    } else if (object_ea(target) && chunk < 256) {
        const int bits = byte(kChunkActiveBits + (chunk >> 3));
        const auto identity = short_value(target + 0xA);
        if (bits >= 0 && (bits & (1 << (chunk & 7))) && identity) {
            result.observed = true;
            result.target = target;
            result.target_actor_id = identity;
        }
    }
    if (!result.observed)
        return {};
    result.direction = vec3(bytes);
    result.point = vec3(bytes + 0x10);
    return result;
}

bool round_live()
{
    return ptr(kSessionState) > 2 && byte(kRoundPhase) == 0x0B;
}

#if defined(_WIN32)
std::string env_value(const char* name)
{
    const DWORD needed = GetEnvironmentVariableA(name, nullptr, 0);
    if (!needed) return {};
    std::string buffer(needed, '\0');
    const DWORD written = GetEnvironmentVariableA(name, buffer.data(), needed);
    if (!written || written >= needed) return {};
    buffer.resize(written);
    return buffer;
}

FILE* open_new_output(const char* path)
{
    int fd = -1;
    constexpr int mode = _O_WRONLY | _O_CREAT | _O_EXCL | _O_BINARY | _O_NOINHERIT;
    if (_sopen_s(&fd, path, mode, _SH_DENYWR, _S_IREAD | _S_IWRITE) != 0) return nullptr;
    FILE* stream = _fdopen(fd, "wb");
    if (!stream) _close(fd);
    return stream;
}
#endif

template<class T> void number(std::string& line, T value)
{
    char bytes[40];
    const auto result = std::to_chars(bytes, bytes + sizeof bytes, value);
    if (result.ec == std::errc{}) line.append(bytes, result.ptr);
    else line += "null";
}

template<class T> void maybe_number(std::string& line, std::optional<T> value)
{
    if (value) number(line, *value);
    else line += "null";
}

void id(std::string& line, int value)
{
    if (value < 0) line += "null";
    else number(line, value);
}

void address(std::string& line, uint32_t value)
{
    if (!value) line += "null";
    else number(line, value);
}

void vec(std::string& line, std::optional<Vec> value)
{
    if (!value) {
        line += "null";
        return;
    }
    line += '[';
    number(line, (*value)[0]);
    line += ',';
    number(line, (*value)[1]);
    line += ',';
    number(line, (*value)[2]);
    line += ']';
}

struct Vehicle {
    uint32_t seat = 0;
    uint32_t object = 0;
    std::optional<uint32_t> role, state;
    std::optional<uint16_t> model_id, entity_id;
    std::optional<Vec> position, forward, world_velocity;
};

Vehicle vehicle(uint32_t hero, uint32_t seat)
{
    uint8_t link[0x24];
    if (!object_ea(seat) || !read_guest(seat, link, sizeof link) || word(link + 8) != hero) return {};
    const uint32_t object = word(link + 4);
    if (!object_ea(object)) return {};

    Vehicle result;
    result.seat = seat;
    result.object = object;
    const uint32_t role = word(link + 0x20);
    if (role <= INT32_MAX) result.role = role;

    const uint32_t node = ptr(object + 0xC);
    if (object_ea(node)) {
        uint8_t transform[0x2C];
        if (read_guest((node + 0x20) & ~0xFu, transform, sizeof transform)) {
            result.forward = vec3(transform);
            result.position = vec3(transform + 0x20);
        }
        result.entity_id = short_value(node + 0x50);
        const uint32_t model = ptr(node);
        if (object_ea(model)) result.model_id = short_value(model + 4);
    }

    if (word(link) == 0x007A3E88 && role == 0) {
        const uint32_t active_state = ptr(seat + 0x1C18);
        uint8_t state_fields[8];
        if (object_ea(active_state) && read_guest(active_state + 4, state_fields, sizeof state_fields) && word(state_fields) == seat)
            result.state = word(state_fields + 4);
        uint8_t velocity[12];
        if (read_guest(seat + 0x770, velocity, sizeof velocity)) result.world_velocity = vec3(velocity);
    }
    if (ptr(hero + 0x7D4) != seat || ptr(seat + 8) != hero) return {};
    return result;
}

void vehicle_json(std::string& line, const Vehicle& v)
{
    if (!v.seat) {
        line += "null";
        return;
    }
    line += "{\"seat_id\":"; address(line, v.seat);
    line += ",\"vehicle_id\":"; address(line, v.object);
    line += ",\"role\":"; maybe_number(line, v.role);
    line += ",\"ship_state_id\":"; maybe_number(line, v.state);
    line += ",\"model_id\":"; maybe_number(line, v.model_id);
    line += ",\"entity_id\":"; maybe_number(line, v.entity_id);
    line += ",\"position\":"; vec(line, v.position);
    line += ",\"forward\":"; vec(line, v.forward);
    line += ",\"world_velocity\":"; vec(line, v.world_velocity);
    line += '}';
}

int seat_for_network_slot(int network_slot)
{
    if (network_slot < 0 || network_slot >= 32)
        return -1;
    for (int seat = 0; seat != 2; ++seat)
        if (player(seat).network_slot == network_slot) return seat;
    return -1;
}

int seat_for_hero(uint32_t hero)
{
    if (!hero) return -1;
    for (int seat = 0; seat != 2; ++seat)
        if (player(seat).hero == hero) return seat;
    return -1;
}

std::string line_header(const char* kind)
{
    std::string line;
    line.reserve(960);
    line += "{\"schema\":1,\"kind\":\"";
    line += kind;
    line += "\",\"flip\":";
    number(line, latest_flip);
    line += ",\"seq\":";
    number(line, ++sequence);
    line += ",\"monotonic_us\":";
    number(line, std::chrono::duration_cast<std::chrono::microseconds>(Clock::now() - start).count());
    return line;
}

void write_line(std::string& line)
{
    if (!output) return;
    line += "}\n";
    if (std::fwrite(line.data(), 1, line.size(), output) != line.size() || std::fflush(output) != 0) {
        std::fclose(output);
        output = nullptr;
        std::fputs("[split-observer] telemetry output stopped after a write error\n", stderr);
    }
}

void player_json(std::string& line, int seat)
{
    Player p = player(seat);
    std::optional<float> yaw, hp;
    std::optional<Vec> eye, pose;
    Aim selected;
    Vehicle mounted;
    std::optional<bool> is_mounted;
    int viewport = -1;
    std::optional<uint32_t> pad, team;
    std::optional<int32_t> kills, deaths;
    if (p.record) {
        const auto port = read_word(p.record + 0x63C);
        if (port && *port < 7) pad = port;
        const auto team_id = read_word(p.record + 0x8D8);
        if (team_id && *team_id <= 2) team = team_id;
        const uint32_t attached = ptr(p.record + 0x648);
        const int index = object_ea(attached) ? byte(attached + 0x320) : byte(p.record + 0x8DD);
        if (index >= 0 && index < 4) viewport = index;
        if (object_ea(attached)) {
            uint8_t pose_words[20];
            if (viewport >= 0 && ptr(kCameras + index * 4) == attached &&
                read_guest(attached + 0x2D8, pose_words, sizeof pose_words)) {
                yaw = f32(pose_words);
                eye = vec3(pose_words + 8);
            }
        }
        uint8_t counters[0x40];
        if (read_guest(kStatsRows + kStatsStride * p.network_slot + 0x40, counters, sizeof counters)) {
            kills = static_cast<int32_t>(word(counters));
            deaths = static_cast<int32_t>(word(counters + 0x3C));
        }
    }
    if (p.hero) {
        hp = health(p.hero);
        pose = object_position(p.hero);
        selected = aim(p.hero);
        const auto seat = read_word(p.hero + 0x7D4);
        if (seat) {
            if (*seat == 0) is_mounted = false;
            else mounted = vehicle(p.hero, *seat);
        }
        if (mounted.seat) is_mounted = true;
    }

    // Discard fields on a binding change spanning the sample.
    const Player again = player(seat);
    if (again.record != p.record || again.hero != p.hero || again.network_slot != p.network_slot) {
        p = {};
        yaw.reset(); hp.reset(); eye.reset(); pose.reset();
        selected = {};
        mounted = {};
        is_mounted.reset();
        viewport = -1;
        kills.reset(); deaths.reset(); pad.reset(); team.reset();
    }

    line += "{\"slot\":"; number(line, seat);
    line += ",\"network_slot\":"; id(line, p.network_slot);
    line += ",\"pad_port\":"; maybe_number(line, pad);
    line += ",\"team\":"; maybe_number(line, team);
    line += p.hero ? ",\"state\":\"present\"" : ",\"state\":\"unavailable\"";
    line += ",\"viewport\":"; id(line, viewport);
    line += ",\"pawn_id\":"; address(line, p.hero);
    line += ",\"position\":"; vec(line, pose);
    line += ",\"camera_eye\":"; vec(line, eye);
    line += ",\"camera_yaw_rad\":"; maybe_number(line, yaw);
    line += ",\"camera_forward\":null";
    line += ",\"health\":"; maybe_number(line, hp);
    line += !hp ? ",\"alive\":null" : *hp > 0 ? ",\"alive\":true" : ",\"alive\":false";
    line += selected.observed ? ",\"aim_valid\":true" : ",\"aim_valid\":false";
    line += ",\"crosshair_target\":"; address(line, selected.target);
    line += ",\"target_actor_id\":"; maybe_number(line, selected.target_actor_id);
    line += ",\"aim_direction\":"; vec(line, selected.direction);
    line += ",\"aim_point\":"; vec(line, selected.point);
    line += ",\"kills\":"; maybe_number(line, kills);
    line += ",\"deaths\":"; maybe_number(line, deaths);
    line += !is_mounted ? ",\"mounted\":null" : *is_mounted ? ",\"mounted\":true" : ",\"mounted\":false";
    line += ",\"vehicle\":"; vehicle_json(line, mounted);
    line += '}';
}

void on_flip(unsigned long long flip)
{
    const std::lock_guard lock(output_mutex);
    if (!output || flip <= latest_flip) return;
    latest_flip = flip;
    if ((flip - 1) % every != 0) return;
    auto line = line_header("sample");
    const int phase = byte(kRoundPhase);
    line += ",\"game_ms\":"; maybe_number(line, read_word(kGameMilliseconds));
    line += ",\"round_phase\":"; id(line, phase);
    line += ",\"match_mode\":"; id(line, byte(kMatchMode));
    line += ptr(kSessionState) > 2 && phase == 0x0B ? ",\"round_live\":true" : ",\"round_live\":false";
    line += ",\"players\":[";
    player_json(line, 0);
    line += ',';
    player_json(line, 1);
    line += ']';
    write_line(line);
}
}  // namespace

void port_split_observer_init()
{
#if defined(_WIN32)
    const auto path = env_value("PORT_SPLIT_OBSERVER");
    if (path.empty()) return;
    if (env_value("PS3_NET_LOOPBACK") != "1" || !env_value("PS3_NET_ONLINE").empty()) {
        std::fputs("[split-observer] requires the local loopback run mode\n", stderr);
        return;
    }
    const auto sample_every = env_value("PORT_SPLIT_OBSERVER_EVERY");
    if (!sample_every.empty()) {
        const char* end = sample_every.data() + sample_every.size();
        const auto parsed = std::from_chars(sample_every.data(), end, every);
        if (parsed.ec != std::errc{} || parsed.ptr != end || every == 0 || every > 600) {
            std::fputs("[split-observer] sampling interval must be an integer from 1 to 600\n", stderr);
            return;
        }
    }
    output = open_new_output(path.c_str());
    if (!output) {
        std::fputs("[split-observer] could not create a new JSONL file\n", stderr);
        return;
    }
    start = Clock::now();
    g_port_split_observer_flip = on_flip;
    port_split_observer_enabled = true;
#endif
}

PortObserverDamage port_split_observer_damage_begin(uint32_t victim, uint32_t event, double amount)
{
    if (!round_live() || !object_ea(event) || !std::isfinite(amount) || amount <= 0.0 || amount > 1e6)
        return {};
    const int victim_seat = seat_for_hero(victim);
    if (victim_seat < 0) return {};
    const auto hp = health(victim);
    uint8_t bytes[12];
    if (!hp || *hp <= 0 || !read_guest(event, bytes, sizeof bytes)) return {};
    const int attacker_net = bytes[0] < 32 ? bytes[0] : -1;
    return {victim, word(bytes + 8), victim_seat, seat_for_network_slot(attacker_net), attacker_net, *hp, float(amount)};
}

void port_split_observer_damage_end(const PortObserverDamage& damage)
{
    if (!damage.victim || player(damage.victim_seat).hero != damage.victim) return;
    const auto after = health(damage.victim);
    if (!after || *after >= damage.health_before) return;

    const std::lock_guard lock(output_mutex);
    auto line = line_header("damage");
    line += ",\"victim_slot\":"; id(line, damage.victim_seat);
    line += ",\"victim_pawn_id\":"; address(line, damage.victim);
    line += ",\"attacker_slot\":"; id(line, damage.attacker_seat);
    line += ",\"attacker_network_slot\":"; id(line, damage.attacker_network_slot);
    line += ",\"damage_type\":"; number(line, damage.damage_type);
    line += ",\"amount\":"; number(line, damage.amount);
    line += ",\"health_before\":"; number(line, damage.health_before);
    line += ",\"health_after\":"; number(line, *after);
    write_line(line);
}

PortObserverShot port_split_observer_shot_begin(uint32_t pistol)
{
    if (!round_live() || !object_ea(pistol)) return {};
    const uint32_t hero = ptr(pistol + 4);
    const int seat = seat_for_hero(hero);
    if (seat < 0) return {};
    return {hero, aim(hero).target, seat};
}

void port_split_observer_shot_end(const PortObserverShot& shot, uint32_t spawn_result)
{
    if (!shot.hero || !spawn_result) return;
    const std::lock_guard lock(output_mutex);
    auto line = line_header("pistol_shot");
    line += ",\"slot\":"; id(line, shot.seat);
    line += ",\"pawn_id\":"; address(line, shot.hero);
    line += ",\"crosshair_target\":"; address(line, shot.target);
    line += ",\"spawn_result\":"; number(line, spawn_result);
    write_line(line);
}

void port_split_observer_kill(uint32_t stats_row, uint32_t victim_network_slot, uint32_t kill_count)
{
    if (stats_row < kStatsRows || victim_network_slot >= 32 || !round_live()) return;
    const uint32_t offset = stats_row - kStatsRows;
    const uint32_t killer_network_slot = offset / kStatsStride;
    if (offset % kStatsStride || killer_network_slot >= 32 || killer_network_slot == victim_network_slot) return;
    const int killer_seat = seat_for_network_slot(killer_network_slot);
    const int victim_seat = seat_for_network_slot(victim_network_slot);
    if (killer_seat < 0 && victim_seat < 0) return;

    const std::lock_guard lock(output_mutex);
    auto line = line_header("kill_credit");
    line += ",\"killer_slot\":"; id(line, killer_seat);
    line += ",\"victim_slot\":"; id(line, victim_seat);
    line += ",\"killer_network_slot\":"; number(line, killer_network_slot);
    line += ",\"victim_network_slot\":"; number(line, victim_network_slot);
    line += ",\"kills\":"; number(line, kill_count);
    write_line(line);
}
