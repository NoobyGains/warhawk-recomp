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
constexpr uint32_t kPawn = 0x48010000, kOtherPawn = 0x48020000, kState = 0x48030000;
constexpr uint32_t kSeat = 0x48040000, kPlane = 0x48050000, kNode = 0x48060000;
constexpr uint32_t kModel = 0x48070000, kSeatTable = 0x48080000;
constexpr uint32_t kNetworkSlot = 7, kRecord = kPlayerRecords + kNetworkSlot * kPlayerStride;

void require(bool result, const char* test)
{
    if (result) return;
    std::fprintf(stderr, "FAIL: %s\n", test);
    std::exit(1);
}

bool test_read_guest(uint32_t ea, void* out, size_t n)
{
    auto* bytes = static_cast<uint8_t*>(out);
    for (size_t i = 0; i < n; ++i) {
        const auto found = memory.find(ea + uint32_t(i));
        if (found == memory.end()) return false;
        bytes[i] = found->second;
    }
    return true;
}

void set32(uint32_t ea, uint32_t value)
{
    for (unsigned i = 0; i < 4; ++i) memory[ea + i] = uint8_t(value >> (24 - 8 * i));
}

void setf(uint32_t ea, float value)
{
    uint32_t raw;
    std::memcpy(&raw, &value, sizeof raw);
    set32(ea, raw);
}

void initialize_fixture()
{
    set32(kSessionState, 3);
    memory[kRoundPhase] = 0x0B;
    set32(kGameMilliseconds, 1000);
    set32(kLocalPlayers, kRecord);
    memory[kRecord + 0x11] = kNetworkSlot;
    set32(kRecord + 4, kPawn);
    set32(kRecord + 0x63C, 0);
    set32(kPawn, kHeroClass);
    set32(kPawn + 0x7D0, kRecord);
    set32(kPawn + 0x7D4, 0);
    setf(kPawn + 0x18, 100);
    set32(kPawn + 0x1C, 0);
    setf(kPawn + 0x20, 72);
    set32(kState + 4, kPawn);
    set32(kState + 0x24, kPlane);
    set32(kState + 0x28, 0);
    set32(kPlane + 0x50, kSeatTable);
    set32(kPlane + 0x54, 1);
    set32(kPlane + 0xC, kNode);
    set32(kSeatTable, kSeat);
    for (uint32_t off = 0; off < 0x24; off += 4) set32(kSeat + off, 0);
    set32(kSeat, 0x007A3E88);
    set32(kSeat + 4, kPlane);
    set32(kNode, kModel);
    memory[kModel + 4] = 0;
    memory[kModel + 5] = 64;
    for (uint32_t off = 0x20; off < 0x4C; off += 4) set32(kNode + off, 0);
    setf(kNode + 0x20, 1);
    setf(kNode + 0x40, 20);
    setf(kNode + 0x44, 30);
    setf(kNode + 0x48, 40);
    memory[kNode + 0x50] = 0;
    memory[kNode + 0x51] = 19;
    for (uint32_t off = 0x770; off < 0x77C; off += 4) set32(kSeat + off, 0);
}
}  // namespace

int main(int argc, char** argv)
{
    require(argc == 2 && !port_boarding_observer_enabled, "disabled before configuration");
    SetEnvironmentVariableA("PORT_SPLIT_OBSERVER", argv[1]);
    SetEnvironmentVariableA("PS3_NET_LOOPBACK", "1");
    SetEnvironmentVariableA("PS3_NET_ONLINE", nullptr);
    SetEnvironmentVariableA("PORT_SPLIT_OBSERVER_EVERY", "1");
    SetEnvironmentVariableA("PORT_BOARDING_OBSERVER", "1");
    port_split_observer_init();
    require(port_boarding_observer_enabled && output, "local opt-in opens output");
    initialize_fixture();
    port_boarding_observer_respawn(kNetworkSlot);
    port_boarding_observer_selection(kState, 0);
    on_flip(1);  // game rejected
    set32(kSeat + 8, kOtherPawn);
    port_boarding_observer_selection(kState, 1);
    on_flip(2);  // occupied
    set32(kSeat + 8, 0);
    set32(kState + 0x28, 1);
    port_boarding_observer_selection(kState, 1);
    on_flip(3);  // out-of-range index
    set32(kState + 0x28, 0);
    memory.erase(kSeat + 8);
    port_boarding_observer_selection(kState, 1);
    on_flip(4);  // failed read is not vacancy
    set32(kSeat + 8, 0);
    port_boarding_observer_selection(kState, 1);
    set32(kSeat + 8, kOtherPawn);
    on_flip(5);  // became occupied between game selection and sample
    set32(kSeat + 8, 0);
    port_boarding_observer_selection(kState, 1);
    memory[kNode + 0x51] = 20;
    on_flip(6);  // scene identity changed despite same address
    memory[kNode + 0x51] = 19;
    port_boarding_observer_selection(kState, 1);
    port_boarding_observer_respawn(kNetworkSlot);
    on_flip(7);  // respawn invalidates previous candidate on identical pawn address
    port_boarding_observer_selection(kState, 1);
    on_flip(8);  // valid target
    on_flip(9);  // target cannot carry forward without another successful query
    port_boarding_observer_selection(kState, 1);
    on_flip(10);
    set32(kSeat + 8, kPawn);
    set32(kPawn + 0x7D4, kSeat);
    on_flip(11);  // actual attachment to the exact prior target in same generation
    set32(kSeat + 8, kOtherPawn);
    on_flip(12);  // one-sided attachment is unknown
    std::fclose(output);
    output = nullptr;
}
