#include "port_icall_coverage.h"

#include <cassert>
#include <cstring>
#include <initializer_list>
#include <windows.h>

int main(int argc, char** argv)
{
    assert(argc == 3);
    assert(!port_icall_coverage_begin(0x100, 0x200, 7).site);
    assert(SetEnvironmentVariableA("PORT_ICALL_COVERAGE", argv[2]));
    assert(SetEnvironmentVariableA("PORT_ICALL_COVERAGE_CAP", "5"));
    assert(SetEnvironmentVariableA("PS3_NET_ONLINE", nullptr));
    if (std::strcmp(argv[1], "online") == 0) {
        assert(SetEnvironmentVariableA("PS3_NET_ONLINE", "1"));
        port_icall_coverage_init();
        assert(!port_icall_coverage_enabled);
        return 0;
    }
    if (std::strcmp(argv[1], "existing") == 0) {
        port_icall_coverage_init();
        assert(!port_icall_coverage_enabled);
        return 0;
    }
    assert(std::strcmp(argv[1], "offline") == 0);
    port_icall_coverage_init();
    assert(port_icall_coverage_enabled);
    const auto hit = [](uint32_t site, uint64_t thread) {
        const auto attempt = port_icall_coverage_begin(site, 0x200, thread);
        for (const auto phase : {PortIcallPhase::resolved, PortIcallPhase::invoked, PortIcallPhase::returned}) {
            port_icall_coverage_event(attempt, phase, 0x300);
        }
    };
    assert(!port_icall_coverage_begin(0, 0x200, 7).site);
    hit(0x100, 7);
    hit(0x100, 8);
    port_icall_coverage_begin(0x100, 0, 9);
    port_icall_coverage_begin(0x100, 0, 9);
    hit(0x104, 9);
}
