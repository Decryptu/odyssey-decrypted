#include "Kaizo.hpp"

#include "hk/hook/Trampoline.h"
#include "hk/types.h"

#include "al/Library/Camera/IUseCamera.h"
#include "al/Library/Scene/Scene.h"

#include <cstddef>
#include <cstdio>
#include <cstring>

#include "../ap/ApState.hpp"
#include "../hooks/DeathHook.hpp"
#include "../util/Log.hpp"
#include "../util/SymLookup.hpp"

class PlayerActorHakoniwa;
class StageSceneStateMiss;
namespace al { class LiveActor; }

namespace smoap::kaizo {

namespace {

using smoap::ap::ApState;

struct GameDataHolderAccessor { void* mData; };

using GetStageNameFn = const char* (*)(GameDataHolderAccessor);
using IsActiveDemoFn = bool (*)(const PlayerActorHakoniwa*);
using GetFromActorFn = void* (*)(const PlayerActorHakoniwa*);
using GetHackNameFn  = const char* (*)(const void* hack_keeper);
using IsBindingFn    = bool (*)(const void* puppet);
using GetCameraMtxFn = const float* (*)(const al::IUseCamera*, int);

GetStageNameFn s_getStageName  = nullptr;
IsActiveDemoFn s_isActiveDemo  = nullptr;
GetFromActorFn s_getHackKeeper = nullptr;
GetFromActorFn s_getPuppet     = nullptr;
IsBindingFn    s_isBinding     = nullptr;
GetHackNameFn  s_getHackName   = nullptr;
GetCameraMtxFn s_getViewMtx    = nullptr;
GetCameraMtxFn s_getProjMtx    = nullptr;

// SMO 1.4.0 offsets.
constexpr std::size_t kActorPoseKeeper  = 0x50;
constexpr std::size_t kPoseKeeperTrans  = 0x8;
constexpr std::size_t kHitPointHealth   = 0xc;
constexpr std::size_t kHitPointHasMaxUp = 0x10;
constexpr std::size_t kMissStateHasWipe = 0x38;

constexpr int kDeathFrames     = 36;       // long enough to see what killed you
constexpr int kShadowTrapFrames = 30 * 60;
constexpr int kNormalHealth    = 3;
constexpr float kTeleport      = 600.0f;   // farther than Mario moves in a frame
constexpr int kStaleDraws      = 4;        // drawn frames without Mario moving
constexpr std::int64_t kBannerMs = 4500;

ShadowTrail s_trail;
char s_stage[64] = {};
std::uint8_t s_curses = kNoCurse;
int s_level = kOff;
std::uint32_t s_seed = 0;

const PlayerActorHakoniwa* s_player = nullptr;
const PlayerActorHakoniwa* s_mover = nullptr;  // like s_player, but in every mode
int s_draws_since_mover = kStaleDraws;
const al::Scene* s_scene = nullptr;
Vec3 s_pos;
bool s_has_pos = false;
bool s_paused = false;
int s_draws_since_move = kStaleDraws;

int s_frame = 0;            // gameplay frames, all stages
int s_room_frames = 0;      // unpaused gameplay frames since the last restart
int s_cap_throw_frame = 0;
int s_cap_ready_frame = 0;
int s_trap_frames = 0;
int s_dead_frames = 0;      // since Mario died, 0 while he is alive
int s_attempt = 1;
bool s_shield = false;
int s_saved_health = 0;     // hearts to give back after a one-hit stage

Banner s_banner;
std::int64_t s_banner_start_ms = 0;
std::int64_t s_banner_until_ms = 0;

template <typename T>
T& field(void* base, std::size_t offset) {
    return *reinterpret_cast<T*>(static_cast<std::uint8_t*>(base) + offset);
}

template <typename Fn>
void resolve(Fn& slot, const char* mangled) {
    const ptr addr = smoap::util::lookupSymbol(mangled);
    if (addr == 0) SMOAP_LOG_ERROR("[kaizo] %s lookup FAILED", mangled);
    slot = reinterpret_cast<Fn>(addr);
}

void* holder() {
    return ApState::instance().game_data_holder_cache.load(std::memory_order_relaxed);
}

void showBanner(const char* title, const char* text) {
    std::snprintf(s_banner.title, sizeof(s_banner.title), "%s", title);
    std::snprintf(s_banner.text, sizeof(s_banner.text), "%s", text);
    const std::int64_t now = ApState::nowMs();
    s_banner_start_ms = now;
    s_banner_until_ms = now + kBannerMs;
}

void announceCurses() {
    struct Entry { Curse curse; const char* title; const char* text; };
    constexpr Entry kEntries[] = {
        {kShadow, "The Shadow", "It walks where you walked. Keep moving."},
        {kLightsOut, "Lights Out", "You only see what is close to you."},
        {kBlackout, "Blackout", "Learn the room before the lights fade."},
        {kTiredCappy, "Tired Cappy", "Cappy rests after each throw. Make it count."},
    };
    const Entry* found[2] = {};
    int count = 0;
    for (const auto& e : kEntries) {
        if ((s_curses & e.curse) && count < 2) found[count++] = &e;
    }
    if (count == 0) return;
    if (count == 1) {
        showBanner(found[0]->title, found[0]->text);
        return;
    }
    char title[sizeof(s_banner.title)];
    char text[sizeof(s_banner.text)];
    std::snprintf(title, sizeof(title), "%s + %s", found[0]->title, found[1]->title);
    std::snprintf(text, sizeof(text), "%s %s", found[0]->text, found[1]->text);
    showBanner(title, text);
}

// A stage was entered or restarted, or the rules changed.
void startRun(const char* stage) {
    const bool same_room = std::strcmp(stage, s_stage) == 0;
    if (!same_room) {
        std::snprintf(s_stage, sizeof(s_stage), "%s", stage);
        s_attempt = 1;
        s_banner_until_ms = 0;
    }
    s_curses = dealCurses(s_stage, s_seed, s_level);
    s_trail.reset();
    s_has_pos = false;
    s_room_frames = 0;
    s_cap_ready_frame = 0;
    s_dead_frames = 0;
    if (!same_room && s_curses != kNoCurse) {
        SMOAP_LOG_INFO("[kaizo] %s curses=0x%x", s_stage, s_curses);
        announceCurses();
    }
}

void limitHealth(void* hp) {
    auto& health = field<std::int32_t>(hp, kHitPointHealth);
    if (health <= 0) return;
    if (!isOneHit(s_stage, s_level)) {
        if (s_saved_health > health) {
            health = s_saved_health;
            field<bool>(hp, kHitPointHasMaxUp) = health > kNormalHealth;
        }
        s_saved_health = 0;
        s_shield = false;
        return;
    }
    if (s_shield && health < 2) s_shield = false;
    const int limit = s_shield ? 2 : 1;
    if (health > limit) {
        if (health > s_saved_health) s_saved_health = health;
        health = limit;
        field<bool>(hp, kHitPointHasMaxUp) = false;
    }
}

bool isBusy(const PlayerActorHakoniwa* player) {
    if (s_isActiveDemo && s_isActiveDemo(player)) return true;
    if (s_getHackKeeper && s_getHackName) {
        const void* keeper = s_getHackKeeper(player);
        if (keeper && s_getHackName(keeper)) return true;
    }
    if (s_getPuppet && s_isBinding) {
        const void* puppet = s_getPuppet(player);
        if (puppet && s_isBinding(puppet)) return true;
    }
    return false;
}

void shadowTouched(void* hp) {
    s_trail.reset();
    auto& health = field<std::int32_t>(hp, kHitPointHealth);
    if (health > 1) {
        --health;
        s_shield = false;
        showBanner("The Shadow got you", "It will be back.");
        return;
    }
    SMOAP_LOG_INFO("[kaizo] killed by the Shadow in %s", s_stage);
    smoap::hooks::killMario(static_cast<PlayerHitPointData*>(static_cast<void*>(hp)));
}

HkTrampoline<void, PlayerActorHakoniwa*> playerMovementHook =
    hk::hook::trampoline([](PlayerActorHakoniwa* self) -> void {
        s_mover = self;
        s_draws_since_mover = 0;
        auto& st = ApState::instance();
        const int level = st.kaizo_mode.load(std::memory_order_relaxed);
        void* gdh = holder();
        void* hp = nullptr;
        if (level > kOff && gdh) hp = smoap::hooks::currentHitPointData(gdh);
        if (!hp) {
            s_level = kOff;
            s_player = nullptr;
            playerMovementHook.orig(self);
            return;
        }

        const char* stage = s_getStageName ? s_getStageName({gdh}) : nullptr;
        if (!stage) stage = "";
        const std::uint32_t seed = st.kaizo_seed.load(std::memory_order_relaxed);
        if (self != s_player || level != s_level || seed != s_seed ||
            std::strcmp(stage, s_stage) != 0) {
            s_player = self;
            s_level = level;
            s_seed = seed;
            startRun(stage);
        }
        ++s_frame;
        limitHealth(hp);

        playerMovementHook.orig(self);

        s_draws_since_move = 0;
        s_paused = isBusy(self);
        void* pose = field<void*>(self, kActorPoseKeeper);
        if (!pose) return;
        const Vec3 pos = field<Vec3>(pose, kPoseKeeperTrans);
        const float dx = pos.x - s_pos.x, dy = pos.y - s_pos.y, dz = pos.z - s_pos.z;
        if (!s_has_pos || dx * dx + dy * dy + dz * dz > kTeleport * kTeleport) s_trail.reset();
        s_pos = pos;
        s_has_pos = true;
        if (s_paused || s_dead_frames > 0 || field<std::int32_t>(hp, kHitPointHealth) <= 0) return;

        ++s_room_frames;
        const bool trapped = s_trap_frames > 0;
        if (!trapped && !(s_curses & kShadow)) return;
        s_trail.record(pos);
        if (trapped && --s_trap_frames == 0) {
            showBanner("The Shadow lost you", "The trap is over.");
            if (!(s_curses & kShadow)) s_trail.reset();
            return;
        }
        if (s_trail.touches(pos, level)) shadowTouched(hp);
    });

// The death scene waits for this before it closes the screen and restarts from
// the checkpoint.
HkTrampoline<bool, const al::LiveActor*> deadWipeStartHook =
    hk::hook::trampoline([](const al::LiveActor* player) -> bool {
        if (isActive() && s_dead_frames > kDeathFrames) return true;
        return deadWipeStartHook.orig(player);
    });

// The closing circle adds over two seconds. The game can restart without it, and
// so does Kaizo mode.
HkTrampoline<void, StageSceneStateMiss*> missStateHook =
    hk::hook::trampoline([](StageSceneStateMiss* self) -> void {
        if (isActive() && s_dead_frames > 0) field<bool>(self, kMissStateHasWipe) = false;
        missStateHook.orig(self);
    });

}  // namespace

void installKaizoHooks() {
    resolve(s_getStageName, "_ZN16GameDataFunction19getCurrentStageNameE22GameDataHolderAccessor");
    resolve(s_isActiveDemo, "_ZN2rs12isActiveDemoEPKN2al9LiveActorE");
    resolve(s_getHackKeeper, "_ZNK19PlayerActorHakoniwa19getPlayerHackKeeperEv");
    resolve(s_getPuppet, "_ZN19PlayerActorHakoniwa15getPlayerPuppetEv");
    resolve(s_isBinding, "_ZNK12PlayerPuppet9isBindingEv");
    resolve(s_getHackName, "_ZNK16PlayerHackKeeper18getCurrentHackNameEv");
    resolve(s_getViewMtx, "_ZN2al13getViewMtxPtrEPKNS_10IUseCameraEi");
    resolve(s_getProjMtx, "_ZN2al16getProjectionMtxEPKNS_10IUseCameraEi");
    playerMovementHook.installAtSym<"_ZN19PlayerActorHakoniwa8movementEv">();
    deadWipeStartHook.installAtSym<"_ZN14PlayerFunction21isPlayerDeadWipeStartEPKN2al9LiveActorE">();
    missStateHook.installAtSym<"_ZN19StageSceneStateMiss7exeMissEv">();
}

bool isActive() {
    return ApState::instance().kaizo_mode.load(std::memory_order_relaxed) > kOff;
}

void tickKaizo(const al::Scene* scene) {
    if (scene != s_scene) {
        s_scene = scene;
        s_player = nullptr;  // the next stage can reuse the same address
        s_mover = nullptr;
        s_dead_frames = 0;
        s_draws_since_move = kStaleDraws;
    }
    if (s_draws_since_move < kStaleDraws) ++s_draws_since_move;
    if (s_draws_since_mover < kStaleDraws) ++s_draws_since_mover;
    if (s_dead_frames > 0) ++s_dead_frames;
}

bool canMarioDie() {
    return s_mover && s_draws_since_mover < kStaleDraws &&
           !(s_isActiveDemo && s_isActiveDemo(s_mover));
}

void onDeath() {
    s_saved_health = 0;
    // A body can be hit again before the restart. That is still one attempt.
    if (!isActive() || s_dead_frames > 0) return;
    ++s_attempt;
    s_shield = false;
    s_trap_frames = 0;
    s_dead_frames = 1;
}

void onSaveLoad() {
    s_saved_health = 0;
    s_shield = false;
}

void onMoonCollected() {
    if (!isActive()) return;
    if (s_attempt > 1 || s_curses != kNoCurse) {
        char text[64];
        if (s_attempt == 1) {
            std::snprintf(text, sizeof(text), "First try!");
        } else {
            std::snprintf(text, sizeof(text), "It took %d attempts.", s_attempt);
        }
        showBanner("Cleared", text);
    }
    s_attempt = 1;
    s_trail.reset();
}

bool allowCapThrow() {
    if (!isActive() || !(s_curses & kTiredCappy)) return true;
    // The game can ask several times in the frame of one throw.
    if (s_frame == s_cap_throw_frame) return true;
    if (s_frame < s_cap_ready_frame) return false;
    s_cap_throw_frame = s_frame;
    s_cap_ready_frame = s_frame + kCappyRestFrames;
    return true;
}

bool tryGiveShield() {
    if (!isActive() || !isOneHit(s_stage, s_level)) return false;
    void* hp = smoap::hooks::currentHitPointData(holder());
    if (!hp || field<std::int32_t>(hp, kHitPointHealth) <= 0) return true;
    s_shield = true;
    field<std::int32_t>(hp, kHitPointHealth) = 2;
    showBanner("Shield", "You can take one extra hit.");
    return true;
}

bool tryStartShadowTrap() {
    if (!isActive()) return false;
    if (s_trap_frames == 0 && !(s_curses & kShadow)) s_trail.reset();
    s_trap_frames = kShadowTrapFrames;
    showBanner("Shadow Trap", "It walks where you walked. Keep moving.");
    return true;
}

bool currentFrame(Frame& out) {
    if (!isActive() || !s_scene || !s_player || !s_has_pos ||
        s_draws_since_move >= kStaleDraws) {
        return false;
    }
    out = Frame{};
    out.attempt = s_attempt;
    const std::int64_t now_ms = ApState::nowMs();
    if (now_ms < s_banner_until_ms) {
        out.banner = &s_banner;
        const float elapsed = static_cast<float>(now_ms - s_banner_start_ms);
        const float rem = static_cast<float>(s_banner_until_ms - now_ms);
        constexpr float kFadeInMs = 260.0f;
        constexpr float kFadeOutMs = 450.0f;
        float t_in = elapsed / kFadeInMs;
        if (t_in < 0.0f) t_in = 0.0f;
        if (t_in > 1.0f) t_in = 1.0f;
        float t_out = rem / kFadeOutMs;
        if (t_out < 0.0f) t_out = 0.0f;
        if (t_out > 1.0f) t_out = 1.0f;
        const float inv = 1.0f - t_in;
        out.banner_slide = 1.0f - inv * inv * inv;
        out.banner_alpha = t_in < t_out ? t_in : t_out;
    }
    const auto* camera = static_cast<const al::IUseCamera*>(s_scene);
    if (s_getViewMtx && s_getProjMtx && camera->getCameraDirector()) {
        out.view_mtx = s_getViewMtx(camera, 0);
        out.proj_mtx = s_getProjMtx(camera, 0);
    }
    out.mario = s_pos;
    out.shield = s_shield;
    out.trap_seconds = (s_trap_frames + 59) / 60;
    // A capture counts as busy, but the room stays dark.
    const bool demo = s_isActiveDemo && s_isActiveDemo(s_player);
    if (demo) return true;

    if (s_curses & kLightsOut) {
        out.darkness = 1.0f;
        out.light_radius = 0.24f;
    } else if (s_curses & kBlackout) {
        out.darkness = blackoutAt(s_room_frames);
        out.light_radius = 0.12f;
    }
    if ((s_curses & kTiredCappy) && s_frame < s_cap_ready_frame) {
        out.cappy_rest = static_cast<float>(s_cap_ready_frame - s_frame) / kCappyRestFrames;
    }
    if ((s_curses & kShadow) || s_trap_frames > 0) {
        for (int i = 0; i < ShadowTrail::countFor(s_level); ++i) {
            ShadowView& v = out.shadows[out.shadow_count];
            if (!s_trail.shadowAt(i, s_level, v.pos)) break;
            const int age = ShadowTrail::delayFor(s_level) + i * ShadowTrail::kSpacing;
            v.tail_count = 0;
            for (int k = 1; k <= 4; ++k) {
                if (!s_trail.at(age + k * 6, v.tail[v.tail_count])) break;
                ++v.tail_count;
            }
            ++out.shadow_count;
        }
    }
    return true;
}

}  // namespace smoap::kaizo
