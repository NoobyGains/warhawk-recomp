#pragma once

#include <cstdint>

extern bool port_boarding_observer_enabled;
void port_boarding_observer_selection(uint32_t attachment, uint32_t result);
void port_boarding_observer_respawn(uint32_t network_slot);
