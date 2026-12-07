// Reverse lookups over the auto-generated shine_table.h.
//
// shine_table.h is the canonical (stage_name, obj_id, shine_uid, kingdom,
// shine_id_display_name) join. It's generated from apworld/.../locations.json
// + the per-machine shine_map.json by scripts/sync_shine_table.py — see the
// header at the top of shine_table.h for the format.
//
// This file adds three small lookups on top of that table:
//
//   - shine_uid_by_stage_obj(stage, obj)    : Phase 4 block hook input is
//     (stage, obj_id) read from a ShineInfo*. We need the shine_uid to index
//     the named_moons bitset.
//
//   - shine_uid_by_display_name(name)       : Phase 4 named-set publish path:
//     the substitute hook picks an AP-pool entry by display name string. We
//     need its shine_uid to add to the named_moons bitset.
//
//   - max_known_shine_uid                   : bitset-sizing constant. The
//     largest shine_uid in shine_table.h, hardened with a comfortable margin
//     for future apworld additions.
//
// All three are linear scans over the 436-row table. At ~10 calls per Talkatoo
// visit and ~50 ns per row, the overhead is negligible compared to a single
// log line. We deliberately don't sort + binary search — keeping the table
// generator dumb is more valuable than the microseconds.
//
// M6.1 allocator safety: no std::string / std::map. Inputs are `const char*`
// + string_view comparisons via memcmp.

#pragma once

#include <array>
#include <atomic>
#include <cstddef>
#include <cstring>
#include <string_view>

#include "shine_table.h"

namespace smoap::game {

// Runtime shine table populated from the bridge via `shine_table` chunks
// after HELLO. Allows prebuilt release binaries (compiled in CI with an empty
// compile-time shine_table.h) to resolve moons at runtime with zero heap
// allocation (BSS fixed buffers, M6.1 allocator-safe).
inline constexpr std::size_t kMaxRuntimeShineRows = 512;

struct RuntimeShineRow {
    char stage_name[64] = {};
    char object_id[32] = {};
    int shine_uid = -1;
    char kingdom[24] = {};
    char shine_id[128] = {};
    bool progression = false;
};

namespace detail {

inline RuntimeShineRow g_runtime_shine_rows[kMaxRuntimeShineRows]{};
inline std::size_t g_runtime_shine_count = 0;
inline std::atomic_flag g_runtime_shine_lock = ATOMIC_FLAG_INIT;

struct ShineTableGuard {
    ShineTableGuard()  { while (g_runtime_shine_lock.test_and_set(std::memory_order_acquire)) {} }
    ~ShineTableGuard() { g_runtime_shine_lock.clear(std::memory_order_release); }
};

template <std::size_t N>
inline void copyShineField(char (&dst)[N], const char* src) {
    if (!src) {
        dst[0] = '\0';
        return;
    }
    std::size_t i = 0;
    while (i + 1 < N && src[i] != '\0') {
        dst[i] = src[i];
        ++i;
    }
    dst[i] = '\0';
}

}  // namespace detail

inline void resetRuntimeShineTable() {
    detail::ShineTableGuard g;
    detail::g_runtime_shine_count = 0;
}

inline bool appendRuntimeShineRow(const char* stage_name,
                                  const char* object_id,
                                  int shine_uid,
                                  const char* kingdom,
                                  const char* shine_id,
                                  bool progression) {
    detail::ShineTableGuard g;
    if (detail::g_runtime_shine_count >= kMaxRuntimeShineRows) return false;
    auto& row = detail::g_runtime_shine_rows[detail::g_runtime_shine_count++];
    detail::copyShineField(row.stage_name, stage_name);
    detail::copyShineField(row.object_id, object_id);
    row.shine_uid = shine_uid;
    detail::copyShineField(row.kingdom, kingdom);
    detail::copyShineField(row.shine_id, shine_id);
    row.progression = progression;
    return true;
}

inline std::size_t runtimeShineRowCount() {
    detail::ShineTableGuard g;
    return detail::g_runtime_shine_count;
}

// Iterate active shine rows (runtime table when populated, else compile-time
// kShineTable). Callback signature: void(const char* kingdom, const char* shine_id,
// int shine_uid, bool progression).
template <typename Fn>
inline void forEachShineRow(Fn&& fn) {
    detail::ShineTableGuard g;
    if (detail::g_runtime_shine_count > 0) {
        for (std::size_t i = 0; i < detail::g_runtime_shine_count; ++i) {
            const auto& r = detail::g_runtime_shine_rows[i];
            fn(r.kingdom, r.shine_id, r.shine_uid, r.progression);
        }
        return;
    }
    for (const auto& r : kShineTable) {
        fn(r.kingdom.data(), r.shine_id.data(), r.shine_uid, r.progression);
    }
}

// Kingdoms that have no Talkatoo NPC. Talkatoo% relies on Talkatoo naming a
// moon before its collection counts; a kingdom without Talkatoo can NEVER
// name its moons, so every non-progression moon there would be permanently
// blocked. Such moons must be exempt from the block exactly like progression
// moons — always collectible ("marked like story moons"). Ruined (Crumbleden)
// is a boss-transition kingdom with no free-roam NPCs / no Talkatoo. Strings
// are AP-form, matching ShineTableRow::kingdom.
//
// Keep in sync with NO_TALKATOO_KINGDOMS in
// apworld/smo_archipelago/talkatoo_order.py — the apworld excludes the same
// kingdoms from the cursor-window pool so the two layers agree.
inline constexpr std::array<std::string_view, 1> kNoTalkatooKingdoms = {
    "Ruined",
};

// Returns the shine_uid for (stage_name, obj_id), or -1 if unknown. Both
// arguments may be nullptr; nullptr/empty → -1.
//
// Two callers today:
//   - Phase 4 block hook: read (stage, obj) from a Shine actor's ShineInfo
//     via ShineInfoLayout, resolve to shine_uid, check the bitset.
//   - Future: a build-time validator that checks shine_table.h vs ShineInfo
//     offsets at runtime via a known-uid sanity hit.
inline int shineUidByStageObj(const char* stage, const char* obj) {
    if (stage == nullptr || obj == nullptr) return -1;
    const std::string_view sv_stage{stage};
    const std::string_view sv_obj{obj};
    if (sv_stage.empty() || sv_obj.empty()) return -1;
    detail::ShineTableGuard g;
    if (detail::g_runtime_shine_count > 0) {
        for (std::size_t i = 0; i < detail::g_runtime_shine_count; ++i) {
            const auto& row = detail::g_runtime_shine_rows[i];
            if (sv_stage == row.stage_name && sv_obj == row.object_id) {
                return row.shine_uid;
            }
        }
        return -1;
    }
    for (const auto& row : kShineTable) {
        if (row.stage_name == sv_stage && row.object_id == sv_obj) {
            return row.shine_uid;
        }
    }
    return -1;
}

// Returns the shine_uid for a display name like "Cascade Kingdom Timer
// Challenge 2", or -1 if not in the table. Names are USen ASCII; the
// substitute hook's chosen_ascii buffer is null-terminated and copied
// straight from the apworld's display strings, so comparison is byte-for-byte.
inline int shineUidByDisplayName(const char* display_name) {
    if (display_name == nullptr) return -1;
    const std::string_view sv{display_name};
    if (sv.empty()) return -1;
    detail::ShineTableGuard g;
    if (detail::g_runtime_shine_count > 0) {
        for (std::size_t i = 0; i < detail::g_runtime_shine_count; ++i) {
            const auto& row = detail::g_runtime_shine_rows[i];
            if (sv == row.shine_id) return row.shine_uid;
        }
        return -1;
    }
    for (const auto& row : kShineTable) {
        if (row.shine_id == sv) return row.shine_uid;
    }
    return -1;
}

// True if the moon identified by (stage_name, obj_id) is flagged
// `progression: true` in locations.json (a Multi Moon / boss-fight clear /
// scenario-advancing equivalent). Phase 4's Talkatoo% block calls this to
// skip the named-set check — scenario-advance moons must always be
// collectible or the player soft-locks on downstream moons that gate on
// scenario_no.
//
// Returns false for unknown (stage, obj) — fail-open. Unknown moons fall
// through the block's existing "shine_uid < 0 → vanilla" branch, so this
// "false default" is consistent with the existing not-in-shine-table semantic.
inline bool isProgressionShine(const char* stage, const char* obj) {
    if (stage == nullptr || obj == nullptr) return false;
    const std::string_view sv_stage{stage};
    const std::string_view sv_obj{obj};
    if (sv_stage.empty() || sv_obj.empty()) return false;
    detail::ShineTableGuard g;
    if (detail::g_runtime_shine_count > 0) {
        for (std::size_t i = 0; i < detail::g_runtime_shine_count; ++i) {
            const auto& row = detail::g_runtime_shine_rows[i];
            if (sv_stage == row.stage_name && sv_obj == row.object_id) {
                return row.progression;
            }
        }
        return false;
    }
    for (const auto& row : kShineTable) {
        if (row.stage_name == sv_stage && row.object_id == sv_obj) {
            return row.progression;
        }
    }
    return false;
}

// True if the moon identified by (stage_name, obj_id) lives in a kingdom with
// no Talkatoo NPC (see kNoTalkatooKingdoms). Phase 4's Talkatoo% block calls
// this alongside isProgressionShine: a moon Talkatoo can never name would be
// permanently un-collectible if blocked, so these bypass the block and behave
// like story moons.
//
// Returns false for unknown (stage, obj) — fail-open, matching
// isProgressionShine. Unknown moons fall through the block's existing
// "shine_uid < 0 → vanilla" branch, so the false default is consistent.
inline bool isNoTalkatooKingdomShine(const char* stage, const char* obj) {
    if (stage == nullptr || obj == nullptr) return false;
    const std::string_view sv_stage{stage};
    const std::string_view sv_obj{obj};
    if (sv_stage.empty() || sv_obj.empty()) return false;
    detail::ShineTableGuard g;
    if (detail::g_runtime_shine_count > 0) {
        for (std::size_t i = 0; i < detail::g_runtime_shine_count; ++i) {
            const auto& row = detail::g_runtime_shine_rows[i];
            if (sv_stage == row.stage_name && sv_obj == row.object_id) {
                for (const auto& kingdom : kNoTalkatooKingdoms) {
                    if (kingdom == row.kingdom) return true;
                }
                return false;
            }
        }
        return false;
    }
    for (const auto& row : kShineTable) {
        if (row.stage_name == sv_stage && row.object_id == sv_obj) {
            for (const auto& kingdom : kNoTalkatooKingdoms) {
                if (row.kingdom == kingdom) return true;
            }
            return false;
        }
    }
    return false;
}

// Compile-time upper bound on shine_uid for sizing the named_moons bitset.
// As of 2026-05-20 the max shine_uid in the apworld is 1166 ("Lake Gardening:
// Spiky Passage Seed"). 2048 = nearest power-of-2 above with ~76% headroom.
// 2048 bits = 256 bytes / 32 u64 words.
inline constexpr int kMaxKnownShineUid = 2048;

}  // namespace smoap::game
