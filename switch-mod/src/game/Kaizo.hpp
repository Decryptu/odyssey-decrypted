// Kaizo mode: one hit, fast retries, and a curse in every challenge room.
// The rules themselves are in KaizoRules.hpp; this file applies them to the
// running game. Frame thread only.

#pragma once

#include <cstdint>

#include "KaizoRules.hpp"

namespace al {
class Scene;
}

namespace smoap::kaizo {

void installKaizoHooks();

// The kaizo_mode option is on for this slot.
bool isActive();

// Once per drawn frame. `scene` is null while no stage is running.
void tickKaizo(const al::Scene* scene);

// Mario is moving and no cutscene runs, in every mode. The game never finishes
// a death that starts in a cutscene: Mario stays there with no health.
bool canMarioDie();

// Mario just died, whatever the cause.
void onDeath();
void onSaveLoad();
// Mario just collected a moon.
void onMoonCollected();

// Tired Cappy: call with each cap throw input. False drops the throw.
bool allowCapThrow();

// Life-Up Heart: one extra hit. False when Mario has normal health here.
bool tryGiveShield();
// Damage Trap: the Shadow hunts Mario for a while, in any stage. False when
// the trap should cost a heart as usual.
bool tryStartShadowTrap();

// What the overlay draws. Positions are in world space.
struct ShadowView {
    Vec3 pos;
    Vec3 tail[4];
    int tail_count = 0;
};
struct Banner {
    char title[48] = {};
    char text[96] = {};
};
struct Frame {
    Vec3 mario;
    ShadowView shadows[ShadowTrail::kMaxShadows];
    int shadow_count = 0;
    float darkness = 0;      // 0 (none) to 1
    float light_radius = 0;  // lit circle around Mario, share of screen height
    float cappy_rest = 0;    // share of the rest left, 0 when ready
    bool shield = false;
    int attempt = 1;
    int trap_seconds = 0;
    const Banner* banner = nullptr;
    float banner_alpha = 0.0f;  // 0..1 smooth fade-in / fade-out
    float banner_slide = 1.0f;  // 0..1 ease-out entrance progress
    const float* view_mtx = nullptr;  // 3x4, row major
    const float* proj_mtx = nullptr;  // 4x4, row major
};
// False when nothing should be drawn: menus, cutscenes and loading.
bool currentFrame(Frame& out);

}  // namespace smoap::kaizo
