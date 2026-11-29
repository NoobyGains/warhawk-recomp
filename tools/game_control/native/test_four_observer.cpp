#define PORT_SPLIT_OBSERVER_TEST
#include <port_split_observer.cpp>
#include <cstdlib>
#include <unordered_map>

extern "C" {
void (*g_port_split_observer_flip)(unsigned long long) = nullptr;
uint8_t* vm_base = nullptr;
}

namespace {
std::unordered_map<uint32_t, uint8_t> memory;
bool perturb = false;
int slot3_reads = 0;
void require(bool ok, const char* label) {
    if (!ok) { std::fprintf(stderr, "FAIL %s\n", label); std::exit(1); }
}
void set32(uint32_t ea, uint32_t value) {
    for (int i = 0; i < 4; ++i) memory[ea + i] = uint8_t(value >> (24 - 8 * i));
}
bool test_read_guest(uint32_t ea, void* out, size_t count) {
    if (perturb && ea == kLocalPlayers + 12 && ++slot3_reads == 2) set32(ea, 0);
    auto* dst = static_cast<uint8_t*>(out);
    for (size_t i = 0; i < count; ++i) {
        const auto found = memory.find(ea + uint32_t(i));
        if (found == memory.end()) return false;
        dst[i] = found->second;
    }
    return true;
}
void bind(int slot) {
    uint32_t record = kPlayerRecords + kPlayerStride * uint32_t(slot + 3);
    uint32_t hero = 0x48010000 + 0x10000 * uint32_t(slot);
    set32(kLocalPlayers + 4 * slot, record);
    memory[record + 0x11] = uint8_t(slot + 3);
    set32(record + 4, hero);
    set32(record + 0x63C, uint32_t(slot));
    set32(record + 0x8D8, 2);
    memory[record + 0x8DD] = uint8_t(slot);
    set32(hero, kHeroClass);
    set32(hero + 0x7D0, record);
    for (int i = 0; i < 12; ++i) memory[hero + 0x18 + i] = 0;
    set32(hero + 0x18, 0x42c80000);
    set32(hero + 0x20, 0x42c80000);
}
}

int main(int argc, char** argv) {
    require(argc == 2, "output path");
    if (FILE* existing = std::fopen(argv[1], "rb")) {
        std::fclose(existing);
        require(false, "choose a new synthetic output path");
    }
    require(observed_players == 2, "two-player default");
    std::string env_path = std::string(argv[1]) + ".env";
    SetEnvironmentVariableA("PORT_SPLIT_OBSERVER", env_path.c_str());
    SetEnvironmentVariableA("PS3_NET_LOOPBACK", "1");
    SetEnvironmentVariableA("PS3_NET_ONLINE", nullptr);
    SetEnvironmentVariableA("PORT_SPLIT_OBSERVER_EVERY", "1");
    SetEnvironmentVariableA("PORT_SPLIT_OBSERVER_PLAYERS", "5");
    port_split_observer_init();
    require(!port_split_observer_enabled && !output, "invalid player setting fails closed");
    SetEnvironmentVariableA("PORT_SPLIT_OBSERVER_PLAYERS", "3");
    port_split_observer_init();
    require(port_split_observer_enabled && observed_players == 3 && output, "three-player environment opt-in");
    std::fclose(output); output = nullptr;
    require(std::remove(env_path.c_str()) == 0, "remove empty test file");
    port_split_observer_enabled = false;
    g_port_split_observer_flip = nullptr;
    SetEnvironmentVariableA("PORT_SPLIT_OBSERVER_PLAYERS", "4");
    port_split_observer_init();
    require(port_split_observer_enabled && observed_players == 4 && output, "four-player environment opt-in");
    std::fclose(output); output = nullptr;
    require(std::remove(env_path.c_str()) == 0, "remove second empty test file");
    observed_players = 2;
    for (int i = 0; i < 4; ++i) bind(i);
    require(seat_for_network_slot(5) == -1, "default lookup limited to two");
    observed_players = 4;
    for (int i = 0; i < 4; ++i) {
        require(player(i).network_slot == i + 3, "roster differs from local index");
        require(seat_for_network_slot(i + 3) == i, "four reverse roster mappings");
        require(seat_for_hero(0x48010000 + 0x10000 * uint32_t(i)) == i, "four reverse actor mappings");
    }
    set32(kLocalPlayers + 12, kPlayerRecords + kPlayerStride * 3);
    require(seat_for_network_slot(3) == -1, "duplicate network identity is ambiguous");
    require(seat_for_hero(0x48010000) == -1, "duplicate actor identity is ambiguous");
    bind(3);
    set32(kSessionState, 3);
    memory[kRoundPhase] = 0x0B;
    memory[kMatchMode] = 0;
    output = open_new_output(argv[1]);
    require(output != nullptr, "output opens");
    observed_players = 3;
    on_flip(1);
    observed_players = 4;
    on_flip(2);
    set32(kLocalPlayers + 12, 0);
    on_flip(3);
    bind(3);
    perturb = true;
    slot3_reads = 0;
    on_flip(4);
    std::fclose(output);
    output = nullptr;
    std::puts("four-slot synthetic observer PASS");
}
