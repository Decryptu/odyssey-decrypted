// DeathHook public surface.
//
// install() is called from exl_main. synthKillMario() is the inbound-DeathLink
// apply path: ApState calls this from the frame thread with the live
// PlayerHitPointData* from currentHitPointData(), and we
// re-enter PlayerHitPointData::kill via the trampoline's Orig pointer (which
// skips our Callback, so the synthetic death doesn't echo back out as a fresh
// outbound DeathLink).

#pragma once

class PlayerHitPointData;

namespace smoap::hooks {

void installDeathHook();

// Hit point data of the save file in use, read through the GameDataHolder so
// it is valid before Mario's first death and after a stage or save reload.
// Null when game_data_holder is null or the symbol failed to resolve.
PlayerHitPointData* currentHitPointData(void* game_data_holder);

// Kill Mario from outside the hook path by invoking the un-hooked original.
// Caller must ensure hp != nullptr and that suppressing the outbound report
// is desired (set ApState::synthetic_death_this_frame before calling).
void synthKillMario(PlayerHitPointData* hp);

// Kill Mario as if the game did it: the death is reported to DeathLink.
void killMario(PlayerHitPointData* hp);

}  // namespace smoap::hooks
