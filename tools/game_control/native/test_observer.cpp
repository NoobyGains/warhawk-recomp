#define PORT_SPLIT_OBSERVER_TEST
#include "port_split_observer.cpp"

#include <cstdlib>
#include <fstream>
#include <unordered_map>

extern "C" {
void (*g_port_split_observer_flip)(unsigned long long) = nullptr;
uint8_t* vm_base = nullptr;
}

namespace {
std::unordered_map<uint32_t, uint8_t> memory;
constexpr uint32_t hero0 = 0x48010000, hero1 = 0x48020000;
constexpr uint32_t camera = 0x48030000, seat = 0x48040000;
constexpr uint32_t ship = 0x48050000, node = 0x48060000, state = 0x48070000, model = 0x48080000;
constexpr uint32_t event = 0x48090000, pistol = 0x480A0000;

void require(bool result, const char* name)
{
    if (!result) {
        std::fprintf(stderr, "FAIL: %s\n", name);
        std::exit(1);
    }
}

bool test_read_guest(uint32_t ea, void* out, size_t n)
{
    auto* p = static_cast<uint8_t*>(out);
    for (size_t i = 0; i < n; ++i) {
        const auto found = memory.find(ea + uint32_t(i));
        if (found == memory.end()) return false;
        p[i] = found->second;
    }
    return true;
}

void fill(uint32_t ea, uint32_t size)
{
    for (uint32_t i = 0; i < size; ++i) memory[ea + i] = 0;
}

void set32(uint32_t ea, uint32_t value)
{
    for (unsigned i = 0; i < 4; ++i) memory[ea + i] = uint8_t(value >> (24 - 8 * i));
}

void setf(uint32_t ea, float value)
{
    uint32_t bits;
    std::memcpy(&bits, &value, sizeof bits);
    set32(ea, bits);
}

uint32_t bind(int local, int roster, uint32_t hero)
{
    const uint32_t record = 0x0097AD80 + 0x9B0 * roster;
    set32(kLocalPlayers + 4 * local, record);
    memory[record + 0x11] = uint8_t(roster);
    set32(record + 0x63C, local + 1);
    set32(record + 0x8D8, 2);
    memory[record + 0x8DD] = uint8_t(local);
    set32(record + 4, hero);
    set32(hero, kHeroClass);
    set32(hero + 0x7D0, record);
    fill(hero + 0x18, 12);
    setf(hero + 0x18, 100);
    setf(hero + 0x20, 100);
    return record;
}
}  // namespace

int main(int argc, char** argv)
{
    require(argc == 2, "JSONL output path");
    require(!port_split_observer_enabled && !g_port_split_observer_flip, "disabled by default");
    port_split_observer_init();
    require(!port_split_observer_enabled && !g_port_split_observer_flip, "unset config remains off");
    SetEnvironmentVariableA("PORT_SPLIT_OBSERVER", argv[1]);
    SetEnvironmentVariableA("PS3_NET_LOOPBACK", "1");
    SetEnvironmentVariableA("PS3_NET_ONLINE", "1");
    port_split_observer_init();
    require(!port_split_observer_enabled, "online mode cannot enable this observer");
    SetEnvironmentVariableA("PS3_NET_ONLINE", nullptr);
    SetEnvironmentVariableA("PORT_SPLIT_OBSERVER_EVERY", "1");
    port_split_observer_init();
    require(port_split_observer_enabled && g_port_split_observer_flip, "local opt-in installs the writer");
    require(open_new_output(argv[1]) == nullptr, "existing JSONL cannot be truncated");
    set32(kSessionState, 3);
    memory[kRoundPhase] = 0x0B;
    memory[kMatchMode] = 0;
    set32(kGameMilliseconds, 4512);
    const uint32_t pl0 = bind(0, 3, hero0);
    bind(1, 17, hero1);
    require(player(0).network_slot == 3 && player(1).network_slot == 17, "local and network ids are independent");
    set32(pl0 + 0x648, camera);
    memory[camera + 0x320] = 1;
    set32(kCameras + 4, camera);
    fill(camera + 0x2D8, 20);
    setf(camera + 0x2D8, 1.5f);
    setf(camera + 0x2E0, -20);
    setf(camera + 0x2E4, 30);
    setf(camera + 0x2E8, 450);

    fill(hero0 + 0xD60, 0x58);
    set32(hero0 + 0xDB0, hero0);
    set32(hero0 + 0xDB4, 1);
    set32(hero0 + 0xD90, hero1);
    set32(hero0 + 0xD94, 9);
    memory[kChunkActiveBits + 1] = 2;
    memory[hero1 + 0xA] = 0x12;
    memory[hero1 + 0xB] = 0x34;
    require(aim(hero0).target == hero1 && aim(hero0).target_actor_id == 0x1234, "active target from the game's chunk ID");
    memory[kChunkActiveBits + 1] = 0;
    require(!aim(hero0).observed, "stale target is unavailable");
    memory[kChunkActiveBits + 1] = 2;

    set32(hero1 + 0x7D4, seat);
    set32(hero0 + 0x7D4, 0);
    fill(seat, 0x24);
    set32(seat, 0x007A3E88);
    set32(seat + 4, ship);
    set32(seat + 8, hero1);
    set32(seat + 0x1C18, state);
    set32(state + 4, seat);
    set32(state + 8, 3);
    set32(ship + 0xC, node);
    set32(node, model);
    memory[model + 4] = 0;
    memory[model + 5] = 64;
    fill(node + 0x20, 0x2C);
    setf(node + 0x20, 1);
    setf(node + 0x40, -50);
    setf(node + 0x44, 30);
    setf(node + 0x48, 640);
    fill(seat + 0x770, 12);
    setf(seat + 0x770, 71);
    fill(kStatsRows + 3 * kStatsStride + 0x40, 0x40);
    fill(kStatsRows + 17 * kStatsStride + 0x40, 0x40);

    on_flip(1);
    {
        std::ifstream reader(argv[1]);
        std::string first;
        require(bool(std::getline(reader, first)) && !first.empty(), "live reader sees flushed line");
    }
    on_flip(1);
    set32(pistol + 4, hero0);
    const auto shot = port_split_observer_shot_begin(pistol);
    require(shot.hero == hero0 && shot.target == hero1 && shot.seat == 0, "local shooter and pre-shot target are retained");
    port_split_observer_shot_end(shot, 0);
    port_split_observer_shot_end(shot, 99);
    fill(event, 12);
    memory[event] = 3;
    set32(event + 8, 7);
    auto damage = port_split_observer_damage_begin(hero1, event, 120.0);
    require(damage.health_before == 100 && damage.victim_seat == 1 && damage.attacker_seat == 0, "damage attribution");
    port_split_observer_damage_end(damage);
    setf(hero1 + 0x20, 0);
    port_split_observer_damage_end(damage);
    port_split_observer_kill(kStatsRows + 3 * kStatsStride, 3, 1);
    port_split_observer_kill(kStatsRows + 3 * kStatsStride + 4, 17, 1);
    port_split_observer_kill(kStatsRows + 3 * kStatsStride, 17, 1);
    set32(kStatsRows + 3 * kStatsStride + 0x40, 1);
    set32(kStatsRows + 17 * kStatsStride + 0x7C, 1);
    set32(seat + 8, hero0);
    memory[kRoundPhase] = 12;
    on_flip(2);
    require(!port_split_observer_shot_begin(pistol).hero, "results phase rejects combat events");
    require(sequence == 5, "duplicates, failed submissions and ineligible credits suppressed");
    std::fclose(output);
    return 0;
}
