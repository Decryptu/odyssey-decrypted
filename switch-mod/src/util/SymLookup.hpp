#pragma once

// Unified runtime symbol lookup for stripped NSOs (SMO 1.4.0+).
//
// hk::ro::lookupSymbol only searches ELF .dynsym tables, which are stripped
// from main.nso in SMO 1.4.0. Checking sail's compiled symbol database first
// resolves @smo:140 immediate offsets cleanly while still falling back to
// hk::ro::lookupSymbol for unstripped nnSdk dynamic exports.

#include "hk/ro/RoUtil.h"
#include "hk/sail/detail.h"
#include "hk/types.h"

namespace smoap::util {

inline ptr lookupSymbol(const char* symbol) {
    if (const ptr addr = hk::sail::lookupSymbolFromDb(symbol, /*abort=*/false); addr != 0) {
        return addr;
    }
    return hk::ro::lookupSymbol(symbol);
}

}  // namespace smoap::util
