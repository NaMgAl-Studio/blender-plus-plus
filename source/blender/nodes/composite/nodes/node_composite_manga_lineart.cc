/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/* Adapted from Mukosame/Anime2Sketch (MIT License) line-art extraction. */

#include <cstring>
#include <mutex>
#include <optional>
#include <string>
#include <vector>

#include "BLI_math_base.hh"
#include "BLI_math_vector.hh"
#include "BLI_math_vector_types.hh"
#include "BLI_path_utils.hh"

#include "BKE_appdir.hh"

#include "GPU_texture.hh"

#include "MEM_guardedalloc.h"

#include "COM_node_operation.hh"
#include "COM_utilities.hh"

#include "bpp_rust.h"

#include "node_composite_util.hh"

namespace blender::nodes::node_composite_manga_lineart_cc {

static constexpr const char *kBundledLineartSha256 =
    "2ef285d7c2fb3f47fd6de3096915cb67b383f6ec5000815acff36f5872789544";

static void node_declare(NodeDeclarationBuilder &b)
{
  b.use_custom_socket_order();
  b.allow_any_socket_order();

  b.add_input<decl::Color>("Image"_ustr)
      .default_value({1.0f, 1.0f, 1.0f, 1.0f})
      .hide_value()
      .structure_type(StructureType::Dynamic);
  b.add_output<decl::Color>("Lines"_ustr)
      .structure_type(StructureType::Dynamic)
      .align_with_previous();
  b.add_output<decl::Float>("Line Mask"_ustr).structure_type(StructureType::Dynamic);

  b.add_input<decl::Int>("Target Width"_ustr)
      .default_value(1280)
      .min(0)
      .max(4096)
      .description("Target max resolution for line extraction (0 = match input width)");
  b.add_input<decl::Bool>("Invert Lines"_ustr).default_value(false);
  b.add_input<decl::String>("Custom Model Path"_ustr)
      .description("Optional BPPNN01 model path; empty uses bundled ink_lineart.bin");
}

static BppInferenceModel *get_cached_model(const std::string &requested_path)
{
  static std::mutex model_mutex;
  static std::string cached_path;
  static BppInferenceModel *cached_model = nullptr;
  static bool attempted = false;

  std::lock_guard<std::mutex> lock(model_mutex);

  std::string resolved_path = requested_path;
  bool is_bundled = false;
  if (resolved_path.empty()) {
    const std::optional<std::string> models_dir = BKE_appdir_folder_id(BLENDER_DATAFILES, "models");
    if (models_dir.has_value()) {
      char joined[FILE_MAX];
      BLI_path_join(joined, sizeof(joined), models_dir->c_str(), "lineart", "ink_lineart.bin");
      resolved_path = joined;
      is_bundled = true;
    }
  }

  if (attempted && resolved_path == cached_path) {
    return cached_model;
  }

  if (cached_model != nullptr) {
    bpp_inference_close_model(cached_model);
    cached_model = nullptr;
  }

  cached_path = resolved_path;
  attempted = true;
  if (resolved_path.empty()) {
    return nullptr;
  }

  BppBytes path_bytes{reinterpret_cast<const uint8_t *>(resolved_path.data()),
                      resolved_path.size()};
  BppBytes sha_bytes{nullptr, 0};
  if (is_bundled) {
    sha_bytes.data = reinterpret_cast<const uint8_t *>(kBundledLineartSha256);
    sha_bytes.len = std::strlen(kBundledLineartSha256);
  }
  char error[256] = {};
  cached_model = bpp_inference_open_model(path_bytes, sha_bytes, error);
  return cached_model;
}

using namespace blender::compositor;

class MangaLineArtOperation : public NodeOperation {
 public:
  using NodeOperation::NodeOperation;

  void execute() override
  {
    const Result &input = this->get_input("Image");
    if (input.is_single_value()) {
      Result &lines = this->get_result("Lines");
      lines.allocate_single_value();
      lines.set_single_value(Color(0.0f, 0.0f, 0.0f, 1.0f));
      Result &mask = this->get_result("Line Mask");
      mask.allocate_single_value();
      mask.set_single_value(0.0f);
      return;
    }

    const Domain domain = compute_domain();
    const int width = domain.data_size.x;
    const int height = domain.data_size.y;
    const int target_width = this->get_target_width(width);
    const bool invert = this->get_invert_lines();

    std::vector<float> rgba(size_t(width) * size_t(height) * 4, 0.0f);
    if (this->context().use_gpu()) {
      float *readback = static_cast<float *>(GPU_texture_read(input, GPU_DATA_FLOAT, 0));
      if (readback != nullptr) {
        std::memcpy(rgba.data(), readback, rgba.size() * sizeof(float));
        MEM_delete(readback);
      }
    }
    else {
      for (int y = 0; y < height; y++) {
        for (int x = 0; x < width; x++) {
          const float4 px = float4(input.load_pixel<Color>(int2(x, y)));
          const size_t idx = (size_t(y) * size_t(width) + size_t(x)) * 4;
          rgba[idx + 0] = px.x;
          rgba[idx + 1] = px.y;
          rgba[idx + 2] = px.z;
          rgba[idx + 3] = px.w;
        }
      }
    }

    std::vector<float> extracted(size_t(width) * size_t(height), 0.0f);
    BppInferenceModel *model = get_cached_model(this->get_model_path());
    bpp_inference_extract_lineart(model,
                                  rgba.data(),
                                  uint32_t(width),
                                  uint32_t(height),
                                  uint32_t(target_width),
                                  extracted.data());
    if (invert) {
      for (float &v : extracted) {
        v = 1.0f - v;
      }
    }

    Result &lines_out = this->get_result("Lines");
    Result &mask_out = this->get_result("Line Mask");

    if (this->context().use_gpu()) {
      if (lines_out.should_compute()) {
        lines_out.allocate_texture(domain);
        std::vector<float> out_rgba(size_t(width) * size_t(height) * 4, 1.0f);
        for (size_t i = 0; i < extracted.size(); i++) {
          out_rgba[i * 4 + 0] = extracted[i];
          out_rgba[i * 4 + 1] = extracted[i];
          out_rgba[i * 4 + 2] = extracted[i];
        }
        GPU_texture_update(lines_out, GPU_DATA_FLOAT, out_rgba.data());
      }
      if (mask_out.should_compute()) {
        mask_out.allocate_texture(domain);
        GPU_texture_update(mask_out, GPU_DATA_FLOAT, extracted.data());
      }
    }
    else {
      if (lines_out.should_compute()) {
        lines_out.allocate_texture(domain);
        parallel_for(domain.data_size, [&](const int2 texel) {
          const float v = extracted[size_t(texel.y) * size_t(width) + size_t(texel.x)];
          lines_out.store_pixel(texel, Color(v, v, v, 1.0f));
        });
      }
      if (mask_out.should_compute()) {
        mask_out.allocate_texture(domain);
        parallel_for(domain.data_size, [&](const int2 texel) {
          const float v = extracted[size_t(texel.y) * size_t(width) + size_t(texel.x)];
          mask_out.store_pixel(texel, v);
        });
      }
    }
  }

  int get_target_width(const int image_width)
  {
    const int val = this->get_input("Target Width").get_single_value_default<int>();
    return val <= 0 ? image_width : val;
  }

  bool get_invert_lines()
  {
    return this->get_input("Invert Lines").get_single_value_default<bool>();
  }

  std::string get_model_path()
  {
    return this->get_input("Custom Model Path").get_single_value_default<std::string>();
  }
};

static NodeOperation *get_compositor_operation(Context &context, const bNode &node)
{
  return new MangaLineArtOperation(context, node);
}

static void node_register()
{
  static bke::bNodeType ntype;

  cmp_node_type_base(&ntype, "CompositorNodeMangaLineArt"_ustr);
  ntype.ui_name = "Ink Line Art";
  ntype.ui_description =
      "Extract clean ink line art using the bundled BPPNN01 model with deterministic CPU fallback";
  ntype.nclass = NODE_CLASS_OP_FILTER;
  ntype.declare = node_declare;
  ntype.flag |= NODE_PREVIEW;
  ntype.get_compositor_operation = get_compositor_operation;

  bke::node_register_type(ntype);
}
NOD_REGISTER_NODE(node_register)

}  // namespace blender::nodes::node_composite_manga_lineart_cc
