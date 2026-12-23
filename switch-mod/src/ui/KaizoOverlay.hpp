// Kaizo mode's picture: darkness, Shadows, room banner and attempt counter.
// Drawn with ImGui between NewFrame() and Render() in ApDebugConsole.cpp.

#pragma once

#include "../game/Kaizo.hpp"

namespace smoap::ui {

void renderKaizoOverlay(const smoap::kaizo::Frame& frame);

}  // namespace smoap::ui
