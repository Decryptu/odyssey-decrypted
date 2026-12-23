// Kaizo mode rules: which curse each room gets, and how the Shadow moves.
//
// No game or SDK dependencies, so tests/test_kaizo_rules.cpp covers it.
//
// Every curse must leave every room beatable, whatever the player owns. That
// is what keeps Kaizo mode out of the generation logic: the Shadow only goes
// where Mario went seconds ago, darkness hides things without changing them,
// and a tired Cappy is late, never gone.

#pragma once

#include <cstddef>
#include <cstdint>
#include <string_view>

namespace smoap::kaizo {

// Values of the kaizo_mode option.
enum Level : int { kOff = 0, kLight = 1, kKaizo = 2, kGrand = 3 };

enum Curse : std::uint8_t {
    kNoCurse    = 0,
    kShadow     = 1 << 0,  // your own past chases you
    kLightsOut  = 1 << 1,  // you only see what is close to Mario
    kBlackout   = 1 << 2,  // the lights fade out and back in
    kTiredCappy = 1 << 3,  // Cappy rests between throws
};
inline constexpr std::uint8_t kAllCurses = kShadow | kLightsOut | kBlackout | kTiredCappy;
inline constexpr std::uint8_t kDarkness = kLightsOut | kBlackout;

struct RoomTraits {
    std::string_view stage;
    std::uint8_t banned;  // curses that would be unfair or do nothing there
};

// Rooms not listed can get any curse.
inline constexpr RoomTraits kRoomTraits[] = {
    // Races, rides on rails set by someone else, and puzzles: nothing to curse.
    {"SnowWorldLobbyExStage", kAllCurses},
    {"SnowWorldRaceExStage", kAllCurses},
    {"SnowWorldRaceHardExStage", kAllCurses},
    {"RadioControlExStage", kAllCurses},
    {"IceWalkerExStage", kAllCurses},
    {"GotogotonExStage", kAllCurses},
    // Played mostly in a capture or on a ride, where the Shadow waits.
    {"BikeSteelExStage", kShadow | kTiredCappy},
    {"BikeSteelNoCapExStage", kShadow | kTiredCappy},
    {"TrexBikeExStage", kShadow | kTiredCappy},
    {"TrexPoppunExStage", kShadow | kTiredCappy},
    {"FrogPoisonExStage", kShadow | kTiredCappy},
    {"FrogSearchExStage", kShadow | kTiredCappy},
    {"WaterValleyExStage", kShadow | kTiredCappy},
    {"ElectricWireExStage", kShadow | kTiredCappy},
    {"ForkExStage", kShadow | kTiredCappy},
    {"LavaWorldBubbleLaneExStage", kShadow | kTiredCappy},
    {"LavaWorldExcavationExStage", kShadow | kTiredCappy},
    {"SandWorldSphinxExStage", kShadow | kTiredCappy},
    {"SenobiTowerExStage", kShadow | kTiredCappy},
    {"SenobiTowerYoshiExStage", kShadow | kTiredCappy},
    {"LavaWorldUpDownYoshiExStage", kShadow | kTiredCappy},
    {"ShootingCityExStage", kShadow | kTiredCappy},
    {"ShootingCityYoshiExStage", kShadow | kTiredCappy},
    {"ShootingElevatorExStage", kShadow | kTiredCappy},
    {"YoshiCloudExStage", kShadow | kTiredCappy},
    {"TsukkunClimbExStage", kShadow | kTiredCappy},
    {"TsukkunRotateExStage", kShadow | kTiredCappy},
    {"ImomuPoisonExStage", kShadow | kTiredCappy},
    {"ReflectBombExStage", kShadow | kTiredCappy},
    {"WanwanClashExStage", kShadow | kTiredCappy},
    {"ByugoPuzzleExStage", kShadow | kTiredCappy},
    {"JizoSwitchExStage", kShadow | kTiredCappy},
    // Platforms that only exist for a moment after a cap throw.
    {"CapAppearExStage", kTiredCappy},
    {"CapAppearLavaLiftExStage", kTiredCappy},
    {"CapRotatePackunExStage", kTiredCappy},
    // No Cappy to tire.
    {"KillerRoadNoCapExStage", kTiredCappy},
    {"PackunPoisonNoCapExStage", kTiredCappy | kDarkness},
    // Already dark, foggy or invisible.
    {"DonsukeExStage", kDarkness},
    {"FogMountainExStage", kDarkness},
    {"PackunPoisonExStage", kShadow | kDarkness},
    {"SandWorldMeganeExStage", kShadow | kDarkness},
    {"MeganeLiftExStage", kShadow | kDarkness},
};

// Challenge rooms behind doors, pipes and paintings. Kingdoms, shops, towns
// and boss arenas are never cursed.
inline constexpr bool isRoom(std::string_view stage) {
    constexpr std::string_view kSuffix = "ExStage";
    return stage.size() > kSuffix.size() &&
           stage.substr(stage.size() - kSuffix.size()) == kSuffix;
}

inline constexpr std::uint32_t mix(std::uint32_t h) {
    h ^= h >> 16; h *= 0x85ebca6bu;
    h ^= h >> 13; h *= 0xc2b2ae35u;
    return h ^ (h >> 16);
}

inline constexpr std::uint32_t roomHash(std::string_view stage, std::uint32_t seed) {
    std::uint32_t h = 2166136261u;
    for (char c : stage) h = (h ^ static_cast<std::uint8_t>(c)) * 16777619u;
    return mix(h ^ mix(seed + 0x9e3779b9u));
}

// The same seed always gives a room the same curses, on every attempt.
inline constexpr std::uint8_t dealCurses(std::string_view stage, std::uint32_t seed, int level) {
    if (level <= kOff || !isRoom(stage)) return kNoCurse;
    std::uint8_t allowed = kAllCurses;
    for (const auto& t : kRoomTraits) {
        if (t.stage == stage) allowed = static_cast<std::uint8_t>(kAllCurses & ~t.banned);
    }
    std::uint32_t h = roomHash(stage, seed);
    if (level == kLight && (h & 0x10000u)) return kNoCurse;

    std::uint8_t dealt = kNoCurse;
    const int wanted = level >= kGrand ? 2 : 1;
    for (int n = 0; n < wanted && allowed; ++n) {
        // The Shadow is the star of the mode: two tickets, one for the others.
        int tickets = 0;
        for (int b = 0; b < 4; ++b) {
            if (allowed & (1 << b)) tickets += (b == 0) ? 2 : 1;
        }
        int pick = static_cast<int>(h % static_cast<std::uint32_t>(tickets));
        h = mix(h + 0x9e3779b9u);
        for (int b = 0; b < 4; ++b) {
            if (!(allowed & (1 << b))) continue;
            pick -= (b == 0) ? 2 : 1;
            if (pick >= 0) continue;
            dealt = static_cast<std::uint8_t>(dealt | (1 << b));
            allowed = static_cast<std::uint8_t>(allowed & ~(1 << b));
            // One kind of darkness is enough.
            if ((1 << b) & kDarkness) allowed = static_cast<std::uint8_t>(allowed & ~kDarkness);
            break;
        }
    }
    return dealt;
}

// Hit points Mario may have. Light mode is only one-hit inside rooms.
inline constexpr bool isOneHit(std::string_view stage, int level) {
    return level >= kKaizo || (level == kLight && isRoom(stage));
}

struct Vec3 { float x = 0, y = 0, z = 0; };

// Mario's path, replayed by one or more Shadows some frames behind him.
class ShadowTrail {
public:
    static constexpr int kCapacity = 512;
    static constexpr int kMaxShadows = 3;
    static constexpr int kSpacing = 45;       // frames between two Shadows
    static constexpr float kWakeDistance = 150.0f;
    static constexpr float kTouchRadius = 70.0f;
    static constexpr float kTouchHeight = 120.0f;

    static constexpr int delayFor(int level) {
        return level >= kGrand ? 135 : level == kKaizo ? 180 : 240;
    }
    static constexpr int countFor(int level) { return level >= kGrand ? kMaxShadows : 1; }

    void reset() { count_ = 0; head_ = 0; awake_ = false; has_origin_ = false; }

    // One gameplay frame. The trail starts once Mario leaves the entrance, so
    // there is always time to look at the room first.
    void record(const Vec3& p) {
        if (!awake_) {
            if (!has_origin_) { origin_ = p; has_origin_ = true; }
            const float dx = p.x - origin_.x, dy = p.y - origin_.y, dz = p.z - origin_.z;
            if (dx * dx + dy * dy + dz * dz < kWakeDistance * kWakeDistance) return;
            awake_ = true;
        }
        head_ = (head_ + 1) % kCapacity;
        path_[head_] = p;
        if (count_ < kCapacity) ++count_;
    }

    // Position of Shadow `i`, or false while it has not appeared yet.
    bool shadowAt(int i, int level, Vec3& out) const {
        if (i < 0 || i >= countFor(level)) return false;
        return at(delayFor(level) + i * kSpacing, out);
    }

    // Mario's position `age` recorded frames ago.
    bool at(int age, Vec3& out) const {
        if (age < 0 || age >= count_) return false;
        out = path_[(head_ - age + kCapacity) % kCapacity];
        return true;
    }

    bool touches(const Vec3& mario, int level) const {
        for (int i = 0; i < countFor(level); ++i) {
            Vec3 s;
            if (!shadowAt(i, level, s)) continue;
            const float dx = s.x - mario.x, dz = s.z - mario.z;
            const float dy = s.y > mario.y ? s.y - mario.y : mario.y - s.y;
            if (dx * dx + dz * dz < kTouchRadius * kTouchRadius && dy < kTouchHeight) return true;
        }
        return false;
    }

private:
    Vec3 path_[kCapacity] = {};
    Vec3 origin_{};
    int head_ = 0;
    int count_ = 0;
    bool awake_ = false;
    bool has_origin_ = false;
};

// How dark a Blackout room is at `frame`, 0 (lit) to 1. Slow fades only: no
// flashing.
inline constexpr float blackoutAt(int frame) {
    constexpr int kLit = 150, kFade = 45, kDark = 120;
    const int t = frame % (kLit + kFade + kDark + kFade);
    if (t < kLit) return 0.0f;
    if (t < kLit + kFade) return static_cast<float>(t - kLit) / kFade;
    if (t < kLit + kFade + kDark) return 1.0f;
    return 1.0f - static_cast<float>(t - kLit - kFade - kDark) / kFade;
}

inline constexpr int kCappyRestFrames = 150;

}  // namespace smoap::kaizo
