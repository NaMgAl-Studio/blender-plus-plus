/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

#include "BKE_sound.hh"

#include <sequence/Sequence.h>

namespace blender {

struct Object;
struct Speaker;

namespace bke {

AUD_Sequence alloy_audio_scene_create(aud::Specs specs, float fps, bool muted);
void alloy_audio_scene_begin(Scene &scene);
void alloy_audio_scene_submit(Scene &scene);
void alloy_audio_scene_shutdown(const AUD_Sequence &sequence);
const char *alloy_audio_scene_status(const AUD_Sequence &sequence);
AUD_Sound alloy_audio_speaker_sound(Depsgraph &depsgraph,
                                    Scene &scene,
                                    const Object &object,
                                    const Speaker &speaker,
                                    const AUD_Sound &sound,
                                    bool &spatial);

}  // namespace bke
}  // namespace blender
