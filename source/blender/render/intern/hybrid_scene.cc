/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "RE_hybrid_scene.hh"

#include <algorithm>
#include <atomic>
#include <map>
#include <sstream>

#include "BKE_attribute.hh"
#include "BKE_geometry_set.hh"
#include "BKE_material.hh"
#include "BKE_object.hh"
#include "BKE_object_types.hh"
#include "BLI_serialize.hh"
#include "BLI_utildefines.h"
#include "DEG_depsgraph_query.hh"
#include "DNA_material_types.h"
#include "DNA_mesh_types.h"
#include "DNA_node_types.h"

namespace blender::render::hybrid {

using InstanceKey = std::array<uint32_t, 11>;
static_assert(MAX_DUPLI_RECUR == 8, "Update the hybrid persistent identity layout for Blender");

static uint64_t instance_hash(const InstanceKey &key)
{
  uint64_t hash = 14695981039346656037ULL;
  for (const uint32_t word : key) {
    for (int byte = 0; byte < 4; byte++) {
      hash ^= (word >> (8 * byte)) & 0xff;
      hash *= 1099511628211ULL;
    }
  }
  return hash;
}

SceneSyncResult sync_depsgraph(Depsgraph *depsgraph, const bool allow_viewport)
{
  static std::atomic<uint64_t> next_epoch{1};
  SceneSyncResult result;
  result.snapshot.epoch = next_epoch.fetch_add(1);
  if (!depsgraph || !DEG_is_fully_evaluated(depsgraph)) {
    result.errors.emplace_back("UnevaluatedDepsgraph: evaluate all updates before scene sync");
    return result;
  }
  result.snapshot.time = DEG_get_ctime(depsgraph);
  result.render_evaluation = DEG_get_mode(depsgraph) == DAG_EVAL_RENDER;
  if (!result.render_evaluation && !allow_viewport) {
    result.errors.emplace_back(
        "ViewportDepsgraph: final render geometry requires render evaluation");
    return result;
  }
  std::map<uint64_t, InstanceKey> instance_keys;
  std::map<uint32_t, uint32_t> material_indices;
  DEGObjectIterSettings settings = {depsgraph, DEG_OBJECT_ITER_FOR_RENDER_ENGINE_FLAGS};
  DEG_OBJECT_ITER_BEGIN (&settings, object) {
    const auto fail = [&](const std::string &reason) {
      result.errors.push_back(std::string(object->id.name + 2) + ": " + reason);
    };
    if (BKE_object_visibility(object, DEG_get_mode(depsgraph)) & OB_VISIBLE_PARTICLES) {
      if (!object->particlesystem.is_empty()) {
        fail("UnsupportedParticles: hair/particle geometry is not synchronized yet");
      }
    }
    if (!(BKE_object_visibility(object, DEG_get_mode(depsgraph)) & OB_VISIBLE_SELF)) {
      continue;
    }
    if (ELEM(object->type, OB_CAMERA, OB_LAMP, OB_LIGHTPROBE, OB_EMPTY, OB_ARMATURE, OB_LATTICE, OB_SPEAKER)) {
      continue;
    }
    if (object->visibility_flag != 0) {
      fail("UnsupportedRayVisibility: ray-kind visibility masks are not synchronized yet");
      continue;
    }
    if (object->type != OB_MESH) {
      fail("UnsupportedGeometry: this scene-sync increment supports evaluated mesh surfaces only");
      continue;
    }
    const bke::GeometrySet *geometry = object->runtime->geometry_set_eval;
    if (geometry && (geometry->has_curves() || geometry->has_pointcloud() ||
                     geometry->has_volume() || geometry->has_grease_pencil()))
    {
      fail("UnsupportedGeometryComponent: non-mesh components must not disappear from visibility");
      continue;
    }
    if (!DEG_object_geometry_is_evaluated(*object) || !DEG_object_transform_is_evaluated(*object))
    {
      fail("UnevaluatedObject: geometry/transform is not ready");
      continue;
    }
    const Mesh *mesh = BKE_object_get_evaluated_mesh(object);
    if (!mesh) {
      fail("MissingEvaluatedMesh");
      continue;
    }
    const DupliObject *dupli = data_.dupli_object_current;
    const Object *source = DEG_get_original(dupli ? dupli->ob : object);
    const Object *parent = dupli ? DEG_get_original(data_.dupli_parent) : nullptr;
    InstanceRecord instance = {};
    instance.object_uid = source->id.session_uid;
    instance.parent_uid = parent ? parent->id.session_uid : 0;
    instance.is_instance = dupli != nullptr;
    instance.object_name = source->id.name + 2;
    if (dupli) {
      std::copy_n(
          dupli->persistent_id, instance.persistent_id.size(), instance.persistent_id.begin());
    }
    if (!instance.object_uid || (parent && !instance.parent_uid)) {
      fail("MissingStableIdentity: temporary geometry needs an explicit identity mapping");
      continue;
    }
    InstanceKey key = {instance.object_uid, instance.parent_uid, uint32_t(instance.is_instance)};
    for (int i = 0; i < int(instance.persistent_id.size()); i++) {
      key[i + 3] = uint32_t(instance.persistent_id[i]);
    }
    instance.id = instance_hash(key);
    if (const auto found = instance_keys.find(instance.id); found != instance_keys.end()) {
      fail(found->second == key ? "DuplicateInstanceIdentity" : "InstanceHashCollision");
      continue;
    }
    instance_keys.emplace(instance.id, key);
    result.instances.push_back(instance);

    const Span<float3> positions = mesh->vert_positions();
    const Span<int> corner_verts = mesh->corner_verts();
    const Span<int3> corner_tris = mesh->corner_tris();
    const Span<int> tri_faces = mesh->corner_tri_faces();
    const bke::AttributeReader<int> face_materials = mesh->attributes().lookup_or_default<int>(
        "material_index", bke::AttrDomain::Face, 0);
    const auto &matrix = object->object_to_world();
    for (const int tri_index : corner_tris.index_range()) {
      const int face = tri_faces[tri_index];
      const int slot = face_materials.varray[face];
      const int slots = BKE_object_material_count_eval(object);
      if (slot < 0 || slot >= slots) {
        fail("InvalidMaterialSlot: no silent default material in the hybrid prototype");
        break;
      }
      const Material *material = BKE_object_material_get_eval(object, short(slot + 1));
      const char *error = nullptr;
      const bNode *output = BKE_material_hybrid_output_get(material, &error);
      if (!output) {
        fail(std::string("MaterialOutput: ") + (error ? error : "MissingOutput"));
        break;
      }
      if (material->displacement_method != MA_DISPLACEMENT_BUMP) {
        fail("UnsupportedShaderDisplacement: evaluated mesh is not the final displaced surface");
        break;
      }
      const uint32_t material_uid = DEG_get_original(material)->id.session_uid;
      if (!material_uid) {
        fail("MissingMaterialIdentity");
        break;
      }
      const auto [found, inserted] = material_indices.try_emplace(
          material_uid, uint32_t(result.snapshot.materials.size()));
      if (inserted) {
        const OutputTarget target = output->custom1 == SHD_OUTPUT_ALL   ? OutputTarget::All :
                                    output->custom1 == SHD_OUTPUT_EEVEE ? OutputTarget::Eevee :
                                                                          OutputTarget::Cycles;
        result.snapshot.materials.push_back({material_uid,
                                             Backend(material->hybrid_backend),
                                             {Status::Ready, output->identifier, target},
                                             NodeSemantics(material->hybrid_node_semantics)});
        result.material_names.emplace_back(material->id.name + 2);
      }
      const int3 corners = corner_tris[tri_index];
      Triangle triangle = {};
      triangle.instance_id = instance.id;
      triangle.primitive_id = tri_index;
      triangle.material_index = found->second;
      for (int vertex = 0; vertex < 3; vertex++) {
        const float3 local = positions[corner_verts[corners[vertex]]];
        for (int axis = 0; axis < 3; axis++) {
          triangle.vertices[vertex][axis] = double(matrix[3][axis]) +
                                            double(matrix[0][axis]) * local.x +
                                            double(matrix[1][axis]) * local.y +
                                            double(matrix[2][axis]) * local.z;
        }
      }
      result.snapshot.triangles.push_back(triangle);
      result.primitives.push_back({face, {corners[0], corners[1], corners[2]}});
      result.runtime_primitives.push_back({dupli ? dupli->ob : object,
                                           mesh,
                                           const_cast<Material *>(material),
                                           matrix});
    }
  }
  DEG_OBJECT_ITER_END;
  if (result.errors.empty()) {
    const Status status = validate_snapshot(result.snapshot);
    if (status != Status::Ready) {
      result.errors.emplace_back(status_name(status));
    }
  }
  if (!result.ok()) {
    /* Never let a caller accidentally query a plausible-looking incomplete world. */
    result.snapshot.materials.clear();
    result.snapshot.triangles.clear();
    result.instances.clear();
    result.primitives.clear();
    result.runtime_primitives.clear();
    result.material_names.clear();
  }
  return result;
}

std::string debug_depsgraph_snapshot(Depsgraph *depsgraph, const bool allow_viewport)
{
  const SceneSyncResult result = sync_depsgraph(depsgraph, allow_viewport);
  namespace json = io::serialize;
  json::DictionaryValue root;
  root.append_str("scope", "Native evaluated mesh scene sync; not shader evaluation or rendering");
  root.append_bool("ok", result.ok());
  root.append_str("mode", result.render_evaluation ? "RENDER" : "VIEWPORT");
  root.append_str("epoch", std::to_string(result.snapshot.epoch));
  root.append_double("time", result.snapshot.time);
  auto errors = root.append_array("errors");
  for (const std::string &error : result.errors) {
    errors->append_str(error);
  }
  auto instances = root.append_array("instances");
  for (const InstanceRecord &instance : result.instances) {
    auto item = instances->append_dict();
    item->append_str("id", std::to_string(instance.id));
    item->append_int("object_uid", instance.object_uid);
    item->append_int("parent_uid", instance.parent_uid);
    item->append_bool("is_instance", instance.is_instance);
    item->append_str("name", instance.object_name);
    auto persistent_id = item->append_array("persistent_id");
    for (const int id : instance.persistent_id) {
      persistent_id->append_int(id);
    }
  }
  auto materials = root.append_array("materials");
  for (size_t index = 0; index < result.snapshot.materials.size(); index++) {
    const MaterialRecord &material = result.snapshot.materials[index];
    auto item = materials->append_dict();
    item->append_str("id", std::to_string(material.id));
    item->append_str("name", result.material_names[index]);
    item->append_int("backend", int(material.backend));
    item->append_int("output_identifier", material.output.identifier);
    item->append_int("node_semantics", int(material.node_semantics));
    item->append_int("output_target", int(material.output.target));
  }
  auto triangles = root.append_array("triangles");
  for (size_t index = 0; index < result.snapshot.triangles.size(); index++) {
    const Triangle &triangle = result.snapshot.triangles[index];
    const PrimitiveBinding &binding = result.primitives[index];
    auto item = triangles->append_dict();
    item->append_str("instance_id", std::to_string(triangle.instance_id));
    item->append_str("primitive_id", std::to_string(triangle.primitive_id));
    item->append_int("material_index", triangle.material_index);
    item->append_int("face_index", binding.face_index);
    auto corners = item->append_array("corners");
    for (const int corner : binding.corners) {
      corners->append_int(corner);
    }
    auto vertices = item->append_array("vertices");
    for (const Vec3 &vertex : triangle.vertices) {
      auto position = vertices->append_array();
      for (const double component : vertex) {
        position->append_double(component);
      }
    }
  }
  std::ostringstream stream;
  json::JsonFormatter formatter;
  formatter.serialize(stream, root);
  return stream.str();
}

}  // namespace blender::render::hybrid
