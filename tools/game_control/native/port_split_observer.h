#pragma once

#include <cstdint>

struct PortObserverDamage {
    uint32_t victim;
    uint32_t damage_type;
    int victim_seat;
    int attacker_seat;
    int attacker_network_slot;
    float health_before;
    float amount;
};

struct PortObserverShot {
    uint32_t hero;
    uint32_t target;
    int seat;
};

extern bool port_split_observer_enabled;
void port_split_observer_init();
PortObserverDamage port_split_observer_damage_begin(uint32_t victim, uint32_t event, double amount);
void port_split_observer_damage_end(const PortObserverDamage& damage);
PortObserverShot port_split_observer_shot_begin(uint32_t pistol);
void port_split_observer_shot_end(const PortObserverShot& shot, uint32_t spawn_result);
void port_split_observer_kill(uint32_t stats_row, uint32_t victim_network_slot, uint32_t kill_count);
