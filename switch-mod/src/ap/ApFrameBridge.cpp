// Frame-thread <-> socket-thread marshalling.
//
// All Check fields are fixed char[64] buffers — no allocation on the frame
// thread. libstdc++'s std::string allocator NULL-derefs in our subsdk9
// context for non-SSO strings; see ApProtocol.hpp for the kCheckFieldCap
// rationale.

#include "ApFrameBridge.hpp"

#include <atomic>
#include <cstdio>

#include "ApProtocol.hpp"
#include "ApState.hpp"
#include "../util/Log.hpp"
#include "../util/SpinLock.hpp"

namespace smoap::ap {

namespace {

// outbound_logs producer-side spinlock. SpscRing is single-producer only,
// but enqueueRemoteLog can be called from ANY thread (frame, worker, hook
// callbacks). A short spin around the push() keeps the ring invariant
// honest.
smoap::util::SpinLock g_logs_push_lock;

}  // namespace

static void enqueueCheck(const Check& c) {
    auto& st = ApState::instance();
    if (st.synthetic_grant_this_frame) return;  // suppress on AP-granted moons
    const std::uint64_t h = ApState::hashCheck(c);
    if (st.locations_checked.contains(h)) return;  // already checked this session
    // Only remember a check that was queued, so a dropped one can be reported
    // again: shop purchases are re-read every second.
    const auto generation = st.save_generation.load(std::memory_order_relaxed);
    if (!st.outbound_checks.push({generation, c})) {
        if (c.kind != ItemKind::Shop) {
            SMOAP_LOG_WARN("[check] queue full, dropping stage=%s obj=%s",
                           c.stage_name, c.object_id);
        }
        return;
    }
    st.locations_checked.tryInsert(h);
}

void reportMoonChecked(const char* stage_name, const char* object_id, int shine_uid) {
    Check c{};
    c.kind = ItemKind::Moon;
    copyCheckField(c.stage_name, stage_name);
    copyCheckField(c.object_id, object_id);
    c.shine_uid = shine_uid;
    // M6 phase A.5 — stamp a sequence id so the bridge can correlate its
    // MoonLabelMsg reply with *this* check. Only Moon checks get one (it's
    // the only kind that triggers a cutscene with a label to substitute).
    // fetch_add(1) gives us monotonic per-session ids starting at 1.
    c.seq = ApState::instance().next_check_seq.fetch_add(1, std::memory_order_relaxed);
    enqueueCheck(c);
}

void reportCaptureChecked(const char* hack_name) {
    Check c{};
    c.kind = ItemKind::Capture;
    copyCheckField(c.hack_name, hack_name);
    enqueueCheck(c);
}

void reportShopPurchase(const char* type, const char* item_name) {
    Check c{};
    c.kind = ItemKind::Shop;
    copyCheckField(c.stage_name, type);
    copyCheckField(c.object_id, item_name);
    enqueueCheck(c);
}

void reportStatus(const char* stage_name, int scenario_no) {
    // Status updates aren't deduped — bridge logs / tracker uses the latest.
    // For now we don't enqueue these into a ring (would require a new one);
    // M4 ships scenario tracking via the existing log-string path: emit a
    // structured log line that the bridge picks up. M5 (web tracker) will
    // surface this from the bridge state.
    (void)stage_name;
    (void)scenario_no;
    // TODO(M5): wire to a dedicated outbound_status_ring for the tracker.
}

void reportDeath() {
    // A flag, not a queue: two deaths before the worker's next pass are one.
    auto& st = ApState::instance();
    if (st.ap_connected.load(std::memory_order_acquire) &&
        st.deathlink_enabled.load(std::memory_order_relaxed)) {
        st.death_pending_send.store(true, std::memory_order_release);
    }
}

void reportGoal() {
    auto& st = ApState::instance();
    const auto generation = st.save_generation.load(std::memory_order_relaxed);
    st.goal_pending_generation.store(generation, std::memory_order_release);
}

void reportKingdomExit(const char* kingdom_short, const char* dest_stage) {
    if (!kingdom_short || !*kingdom_short) return;
    KingdomExit k{};
    copyCheckField(k.kingdom, kingdom_short);
    copyCheckField(k.dest_stage, dest_stage);
    auto& st = ApState::instance();
    const auto generation = st.save_generation.load(std::memory_order_relaxed);
    if (!st.outbound_kingdom_exits.push({generation, k})) {
        SMOAP_LOG_WARN("[kingdom-exit] queue full, dropping %s", kingdom_short);
    }
}

void enqueueRemoteLog(const char* level, const char* msg) {
    auto& st = ApState::instance();
    // Don't bother enqueuing if no one is listening — the line still went out
    // via svcOutputDebugString. This also prevents an infinite backlog when
    // the bridge has never connected.
    if (st.conn.load(std::memory_order_relaxed) == ConnState::Disconnected) return;
    Log lg;
    copyFixedField(lg.level, level);
    copyFixedField(lg.msg,   msg);
    // SpscRing is single-producer; many threads call log(). Spin the producer
    // side; the consumer (ApClient::pumpOnce) is the sole tail mover and is
    // unaffected. Push is short (memcpy + two atomic stores).
    bool ok;
    {
        smoap::util::SpinGuard g(g_logs_push_lock);
        ok = st.outbound_logs.push(lg);
    }
    if (!ok) {
        st.log_drops.fetch_add(1, std::memory_order_relaxed);
    }
}

}  // namespace smoap::ap
