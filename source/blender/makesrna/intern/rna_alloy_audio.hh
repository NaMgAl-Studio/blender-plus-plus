/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

#include "RNA_define.hh"

namespace blender {

inline void rna_def_alloy_audio_role(StructRNA *srna)
{
  static const EnumPropertyItem roles[] = {
      {0, "UNASSIGNED", 0, "Unassigned", "Do not label this source for interchange"},
      {1, "DIALOGUE", 0, "Dialogue", ""},
      {2, "FOLEY", 0, "Foley", ""},
      {3, "SFX", 0, "SFX", ""},
      {4, "SCORE", 0, "Score", ""},
      {5, "AMBIENCE", 0, "Ambience", ""},
      {0, nullptr, 0, nullptr, nullptr},
  };

  PropertyRNA *prop = RNA_def_property(srna, "alloy_audio_role", PROP_ENUM, PROP_NONE);
  RNA_def_property_flag(prop, PROP_IDPROPERTY);
  RNA_def_property_clear_flag(prop, PROP_ANIMATABLE);
  RNA_def_property_override_flag(prop, PROPOVERRIDE_OVERRIDABLE_LIBRARY);
  RNA_def_property_enum_items(prop, roles);
  RNA_def_property_enum_default(prop, 0);
  RNA_def_property_ui_text(prop, "Audio Role", "Identify this source when exchanging audio edits");

  prop = RNA_def_property(srna, "alloy_audio_subrole", PROP_STRING, PROP_NONE);
  RNA_def_property_flag(prop, PROP_IDPROPERTY);
  RNA_def_property_clear_flag(prop, PROP_ANIMATABLE);
  RNA_def_property_override_flag(prop, PROPOVERRIDE_OVERRIDABLE_LIBRARY);
  RNA_def_property_string_maxlength(prop, 64);
  RNA_def_property_ui_text(prop, "Audio Subrole", "Optional role subdivision for interchange");
}

}  // namespace blender
