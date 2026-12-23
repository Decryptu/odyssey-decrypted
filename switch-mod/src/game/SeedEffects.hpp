// Per-frame work for the slot options the bridge sends in `seed_rules`, and
// for `effect` messages: filler and traps, coin sharing, shop checks, and
// opening both branches of a kingdom fork.

#pragma once

namespace smoap::game {

void installSeedEffectSymbols();

// Query persisted world unlocks from the current GameDataHolder.
bool isGameWorldUnlocked(void* holder, int world_id);

// Frame thread only. Does nothing until Mario is in live gameplay.
void tickSeedEffects();

// Frame thread only. Tells the player, once the redirected flight has landed,
// which pass they were missing. `kingdom` must have static storage.
void notifyMissingPass(const char* kingdom);

}  // namespace smoap::game
