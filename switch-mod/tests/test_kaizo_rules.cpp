// Host test for the Kaizo mode rules.

#include "../src/game/KaizoRules.hpp"

#include <cstdio>

using namespace smoap::kaizo;

static int g_failed = 0;
#define EXPECT(c) do { if (!(c)) { ++g_failed; std::printf("FAIL %s:%d %s\n", __FILE__, __LINE__, #c); } } while (0)

static void walk(ShadowTrail& t, int frames, float speed, float& x) {
    for (int i = 0; i < frames; ++i) { x += speed; t.record({x, 0, 0}); }
}

int main() {
    // Only challenge rooms are cursed.
    EXPECT(isRoom("PoisonWaveExStage"));
    EXPECT(!isRoom("SandWorldHomeStage"));
    EXPECT(!isRoom("SandWorldShopStage"));
    EXPECT(!isRoom("ExStage"));
    EXPECT(dealCurses("SandWorldHomeStage", 1, kGrand) == kNoCurse);
    EXPECT(dealCurses("PoisonWaveExStage", 1, kOff) == kNoCurse);

    // Bans hold for every seed and level, and the count matches the level.
    int seen[16] = {};
    int light_clean = 0;
    for (std::uint32_t seed = 0; seed < 2000; ++seed) {
        for (const auto& t : kRoomTraits) {
            for (int level = kLight; level <= kGrand; ++level) {
                EXPECT((dealCurses(t.stage, seed, level) & t.banned) == 0);
            }
        }
        const auto one = dealCurses("RollingExStage", seed, kKaizo);
        const auto two = dealCurses("RollingExStage", seed, kGrand);
        EXPECT(__builtin_popcount(one) == 1);
        EXPECT(__builtin_popcount(two) == 2);
        EXPECT((two & kDarkness) != kDarkness);
        EXPECT(one == dealCurses("RollingExStage", seed, kKaizo));
        ++seen[one];
        if (dealCurses("RollingExStage", seed, kLight) == kNoCurse) ++light_clean;
    }
    EXPECT(seen[kShadow] > 700 && seen[kShadow] < 900);
    EXPECT(seen[kLightsOut] > 300 && seen[kBlackout] > 300 && seen[kTiredCappy] > 300);
    EXPECT(light_clean > 900 && light_clean < 1100);

    EXPECT(isOneHit("SandWorldHomeStage", kKaizo));
    EXPECT(!isOneHit("SandWorldHomeStage", kLight));
    EXPECT(isOneHit("RollingExStage", kLight));
    EXPECT(!isOneHit("RollingExStage", kOff));

    // The Shadow waits at the entrance, then never catches a moving Mario.
    ShadowTrail t;
    float x = 0;
    walk(t, 600, 0.0f, x);
    Vec3 s;
    EXPECT(!t.shadowAt(0, kKaizo, s));
    EXPECT(!t.touches({0, 0, 0}, kKaizo));
    walk(t, 600, 5.0f, x);
    EXPECT(t.shadowAt(0, kKaizo, s));
    EXPECT(s.x == x - 5.0f * ShadowTrail::delayFor(kKaizo));
    EXPECT(!t.touches({x, 0, 0}, kKaizo));
    EXPECT(!t.touches({x, 0, 0}, kGrand));
    EXPECT(!t.shadowAt(1, kKaizo, s));
    EXPECT(t.shadowAt(2, kGrand, s));
    // Standing still for the whole delay is what kills.
    int still = 0;
    while (!t.touches({x, 0, 0}, kKaizo) && still < 1000) { t.record({x, 0, 0}); ++still; }
    EXPECT(still > 150 && still <= ShadowTrail::delayFor(kKaizo));
    // Jumping over it is allowed.
    EXPECT(!t.touches({x, 200, 0}, kKaizo));
    t.reset();
    EXPECT(!t.shadowAt(0, kKaizo, s));
    // The longest delay fits in the buffer.
    EXPECT(ShadowTrail::delayFor(kGrand) + 2 * ShadowTrail::kSpacing < ShadowTrail::kCapacity);

    float last = blackoutAt(0);
    for (int f = 1; f < 1000; ++f) {
        const float now = blackoutAt(f);
        EXPECT(now >= 0.0f && now <= 1.0f);
        EXPECT(now - last < 0.05f && last - now < 0.05f);
        last = now;
    }

    std::printf(g_failed ? "%d FAILED\n" : "all kaizo tests passed\n", g_failed);
    return g_failed != 0;
}
