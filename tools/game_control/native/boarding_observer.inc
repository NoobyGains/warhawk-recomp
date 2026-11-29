// Included after the shared vehicle/roster readers in the local observer.
struct PendingBoarding {
    unsigned long long preceding_flip = 0;
    uint64_t life = 0;
    uint32_t pawn = 0;
    uint32_t vehicle = 0;
    uint32_t seat = 0;
    uint32_t seat_index = 0;
    std::optional<uint16_t> entity_id;
    std::optional<uint16_t> model_id;
};

std::array<PendingBoarding, 2> boarding_pending;
std::array<uint64_t, 32> boarding_lives;

std::optional<uint32_t> seat_at(uint32_t object, uint32_t index)
{
    if (!object_ea(object)) return std::nullopt;
    const auto count = read_word(object + 0x54);
    const uint32_t table = ptr(object + 0x50);
    if (!count || *count > 32 || index >= *count || !object_ea(table))
        return std::nullopt;
    const uint32_t seat = ptr(table + index * 4);
    return object_ea(seat) ? std::optional{seat} : std::nullopt;
}

uint64_t boarding_life(const Player& p)
{
    return p.network_slot >= 0 && p.network_slot < int(boarding_lives.size())
        ? boarding_lives[p.network_slot] : 0;
}

bool aircraft_pilot_candidate(const Vehicle& v, uint32_t object)
{
    return v.seat && v.object == object && v.role == 0 && (v.model_id == 64 || v.model_id == 65)
        && v.entity_id && *v.entity_id != UINT16_MAX && v.position && v.forward
        && ptr(v.seat) == 0x007A3E88;
}

void record_boarding_selection(uint32_t attachment, uint32_t result)
{
    if (!output || !round_live() || !object_ea(attachment)) return;
    const uint32_t hero = ptr(attachment + 4);
    const int local = seat_for_hero(hero);
    if (local < 0) return;
    auto& pending = boarding_pending[local];
    pending = {};
    if (result != 1 || read_word(hero + 0x7D4) != 0u) return;
    const auto hp = health(hero);
    if (!hp || *hp <= 0) return;
    const uint32_t object = ptr(attachment + 0x24);
    const auto index = read_word(attachment + 0x28);
    if (!index) return;
    const auto seat = seat_at(object, *index);
    if (!seat) return;
    const Vehicle observed = vehicle(0, *seat, std::nullopt);
    if (!aircraft_pilot_candidate(observed, object)) return;
    const Player same_player = player(local);
    if (same_player.hero != hero || ptr(attachment + 4) != hero || read_word(hero + 0x7D4) != 0u
        || ptr(attachment + 0x24) != object || read_word(attachment + 0x28) != index
        || seat_at(object, *index) != seat) return;
    pending = {latest_flip, boarding_life(same_player), hero, object, *seat, *index,
               observed.entity_id, observed.model_id};
}

void boarding_json(std::string& line, int local, const Player& p, bool on_foot,
                   std::optional<uint32_t> game_ms)
{
    const uint64_t life = p.hero ? boarding_life(p) : 0;
    line += ",\"life_epoch\":";
    if (life) number(line, life);
    else line += "null";
    const auto& pending = boarding_pending[local];
    Vehicle target;
    if (game_ms && on_foot && p.hero && pending.pawn == p.hero && pending.life == life
        && latest_flip > 0 && pending.preceding_flip == latest_flip - 1
        && seat_at(pending.vehicle, pending.seat_index) == pending.seat) {
        const auto observed = vehicle(0, pending.seat, game_ms);
        if (aircraft_pilot_candidate(observed, pending.vehicle)
            && observed.entity_id == pending.entity_id && observed.model_id == pending.model_id
            && read_word(p.hero + 0x7D4) == 0u && player(local).hero == p.hero) {
            target = observed;
        }
    }
    line += target.seat ? ",\"boarding_target_valid\":true" : ",\"boarding_target_valid\":false";
    line += ",\"boarding_target\":";
    if (!target.seat) {
        line += "null";
        return;
    }
    vehicle_json(line, target);
    line.pop_back();
    line += ",\"seat_index\":"; number(line, pending.seat_index);
    line += ",\"occupant_id\":0,\"selection_flip\":"; number(line, latest_flip);
    line += '}';
}
