/* SPDX-FileCopyrightText: 2009 Blender Authors, 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "RNA_define.hh"
#include "rna_internal.hh"

#ifdef RNA_RUNTIME
#  include "BKE_material.hh"
#  include "BKE_report.hh"
#  include "DNA_material_types.h"
#  include "DNA_node_types.h"
#  include "RNA_access.hh"
#  include "RNA_prototypes.hh"

namespace blender {
static PointerRNA rna_Material_hybrid_output_node(Material *material, ReportList *reports)
{
  const char *error = nullptr;
  bNode *output = BKE_material_hybrid_output_get(material, &error);
  if (error) {
    BKE_reportf(reports, RPT_ERROR, "Blender++ material '%s': %s", material->id.name + 2, error);
  }
  return output ? RNA_pointer_create_discrete(&material->nodetree->id, RNA_Node, output) :
                  PointerRNA_NULL;
}
}  // namespace blender

#else
namespace blender {
void RNA_api_material(StructRNA *srna)
{
  FunctionRNA *func = RNA_def_function(
      srna, "hybrid_output_node", "rna_Material_hybrid_output_node");
  RNA_def_function_flag(func, FUNC_USE_REPORTS);
  RNA_def_function_ui_description(
      func, "Resolve the explicitly assigned Blender++ output without changing the node graph");
  PropertyRNA *parm = RNA_def_pointer(
      func, "node", "Node", "Output Node", "Resolved material output");
  RNA_def_parameter_flags(parm, PropertyFlag(0), PARM_RNAPTR);
  RNA_def_function_return(func, parm);
}
}  // namespace blender
#endif
