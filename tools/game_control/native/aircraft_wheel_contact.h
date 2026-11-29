#pragma once

#include <cstdint>
#include <optional>

namespace warhawk {

struct WheelContact {
    uint32_t fresh;
    uint32_t total;
};

template <typename ReadWord>
std::optional<WheelContact> read_wheel_contact(ReadWord read, uint32_t pilot, uint32_t game_ms)
{
    // PilotSlot's embedded ShipDyn owns four inline wheel records.
    constexpr uint32_t owner = 0x1494, count = 0x1420, first_stamp = 0xC08, stride = 0x2B0;
    constexpr uint32_t wheel_capacity = 4, freshness_ms = 100;
    if (read(pilot + owner) != pilot)
        return std::nullopt;
    const auto wheels = read(pilot + count);
    if (!wheels || *wheels == 0 || *wheels > wheel_capacity)
        return std::nullopt;
    WheelContact result{0, *wheels};
    for (uint32_t i = 0; i < *wheels; ++i) {
        const auto stamp = read(pilot + first_stamp + i * stride);
        if (!stamp || (*stamp == 0 && game_ms < freshness_ms))
            return std::nullopt;
        // Zero is the constructor's default, so never count it as a callback.
        if (*stamp) {
            const uint32_t age = game_ms - *stamp;
            if (age > INT32_MAX)
                return std::nullopt;
            if (age < freshness_ms)
                ++result.fresh;
        }
    }
    return result;
}

}  // namespace warhawk
