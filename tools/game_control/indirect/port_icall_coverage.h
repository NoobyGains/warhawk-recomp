#pragma once

#include <cstdint>

enum class PortIcallPhase : uint32_t { attempted, resolved, invoked, returned };

struct PortIcallAttempt {
    uint32_t site = 0;
    uint32_t raw_target = 0;
    uint64_t attempt_id = 0;
    uint64_t thread_id = 0;
};

void port_icall_coverage_init();
extern bool port_icall_coverage_enabled;
PortIcallAttempt port_icall_coverage_begin(uint32_t site, uint32_t raw, uint64_t thread);
void port_icall_coverage_event(const PortIcallAttempt& attempt, PortIcallPhase phase, uint32_t resolved);
