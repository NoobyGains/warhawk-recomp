#include "aircraft_wheel_contact.h"

#include <cassert>
#include <unordered_map>

int main()
{
    constexpr uint32_t pilot = 0x10000, wheel0 = pilot + 0xC08, wheel1 = wheel0 + 0x2B0;
    constexpr uint32_t wheel2 = wheel1 + 0x2B0, count = pilot + 0x1420, owner = pilot + 0x1494;
    std::unordered_map<uint32_t, uint32_t> words{{owner, pilot}, {count, 3}, {wheel0, 0}, {wheel1, 0}, {wheel2, 0}};
    const auto sample = [&words](uint32_t now) {
        return warhawk::read_wheel_contact([&words](uint32_t ea) -> std::optional<uint32_t> {
            const auto found = words.find(ea);
            return found == words.end() ? std::nullopt : std::optional<uint32_t>(found->second);
        }, pilot, now);
    };

    assert(!sample(20));  // Initialized zero stamps on a new or wrapped clock are ambiguous.
    assert(sample(1000) && sample(1000)->fresh == 0 && sample(1000)->total == 3);
    words[wheel0] = 901;
    words[wheel1] = 900;
    assert(sample(1000) && sample(1000)->fresh == 1);  // 99 ms fresh, 100 ms stale.
    words[wheel2] = 1001;
    assert(!sample(1000));  // Writes beyond the sample's clock are incoherent.
    assert(sample(1102) && sample(1102)->fresh == 0);
    words[wheel0] = words[wheel1] = words[wheel2] = 1000;
    assert(sample(1000) && sample(1000)->fresh == 3);
    words[wheel0] = words[wheel1] = words[wheel2] = UINT32_MAX - 10;
    assert(sample(20) && sample(20)->fresh == 3);  // Unsigned game clock rollover.
    words.erase(wheel2);
    assert(!sample(1102));  // Incomplete guest read cannot claim absence.
    words[count] = 5;
    assert(!sample(1102));  // Greater than the verified inline allocation.
    words[count] = 0;
    assert(!sample(1102));
    words[count] = 2;
    words[owner] = pilot + 4;
    assert(!sample(1102));
}
