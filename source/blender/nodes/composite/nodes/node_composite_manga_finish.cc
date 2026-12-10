/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/* Adapted from ashukae/ComfyUI-MangaScreen (MIT License): MangaFinish
 * and Mukosame/Anime2Sketch (MIT License) line-art extraction. */

#include <cmath>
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

#include "GPU_shader.hh"
#include "GPU_texture.hh"

#include "MEM_guardedalloc.h"

#include "COM_node_operation.hh"
#include "COM_utilities.hh"

#include "bpp_rust.h"

#include "node_composite_util.hh"

namespace blender::nodes::node_composite_manga_finish_cc {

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
  b.add_input<decl::Color>("Ink Lines"_ustr)
      .default_value({0.0f, 0.0f, 0.0f, 1.0f})
      .hide_value()
      .structure_type(StructureType::Dynamic);
  b.add_output<decl::Color>("Image"_ustr)
      .structure_type(StructureType::Dynamic)
      .align_with_previous();

  b.add_input<decl::Bool>("Auto Tone Levels"_ustr).default_value(false);
  b.add_input<decl::Bool>("Limit Working Resolution"_ustr).default_value(true);
  b.add_input<decl::Float>("Working Megapixels"_ustr)
      .default_value(2.0f)
      .min(0.1f)
      .max(16.0f);

  b.add_input<decl::Int>("Halftone Frequency"_ustr).default_value(250).min(40).max(600);
  b.add_input<decl::Float>("Highlight Cutoff"_ustr).default_value(0.8f).min(0.1f).max(1.0f);
  b.add_input<decl::Float>("Shadow Cutoff"_ustr).default_value(0.3f).min(0.0f).max(0.9f);
  b.add_input<decl::Float>("Light Screentone"_ustr).default_value(0.18f).min(0.0f).max(1.0f);
  b.add_input<decl::Float>("Dark Screentone"_ustr).default_value(0.42f).min(0.0f).max(1.0f);
  b.add_input<decl::Float>("Tone Contrast"_ustr).default_value(1.0f).min(0.0f).max(1.0f);
  b.add_input<decl::Float>("Ink Threshold"_ustr).default_value(0.3f).min(0.0f).max(1.0f);
  b.add_input<decl::Float>("White Highlights"_ustr).default_value(0.4f).min(0.0f).max(1.0f);
}

static BppInferenceModel *get_bundled_model()
{
  static std::mutex model_mutex;
  static BppInferenceModel *cached_model = nullptr;
  static bool attempted = false;

  std::lock_guard<std::mutex> lock(model_mutex);
  if (attempted) {
    return cached_model;
  }
  attempted = true;

  const std::optional<std::string> models_dir = BKE_appdir_folder_id(BLENDER_DATAFILES, "models");
  if (!models_dir.has_value()) {
    return nullptr;
  }
  char joined[FILE_MAX];
  BLI_path_join(joined, sizeof(joined), models_dir->c_str(), "lineart", "ink_lineart.bin");

  BppBytes path_bytes{reinterpret_cast<const uint8_t *>(joined), std::strlen(joined)};
  BppBytes sha_bytes{reinterpret_cast<const uint8_t *>(kBundledLineartSha256),
                     std::strlen(kBundledLineartSha256)};
  char error[256] = {};
  cached_model = bpp_inference_open_model(path_bytes, sha_bytes, error);
  return cached_model;
}

using namespace blender::compositor;

class MangaFinishOperation : public NodeOperation {
 public:
  using NodeOperation::NodeOperation;

  void execute() override
  {
    const Result &input = this->get_input("Image");
    if (input.is_single_value()) {
      Result &output = this->get_result("Image");
      output.share_data(input);
      return;
    }

    if (this->context().use_gpu()) {
      this->execute_gpu();
    }
    else {
      this->execute_cpu();
    }
  }

  bool ink_lines_connected() const
  {
    const bNodeSocket *socket = this->node().input_by_identifier("Ink Lines"_ustr);
    return socket != nullptr && socket->is_logically_linked();
  }

  bool get_auto_tone_levels()
  {
    return this->get_input("Auto Tone Levels").get_single_value_default<bool>();
  }

  int get_halftone_frequency()
  {
    return math::clamp(
        this->get_input("Halftone Frequency").get_single_value_default<int>(), 40, 600);
  }

  float get_highlight_cutoff()
  {
    return math::clamp(
        this->get_input("Highlight Cutoff").get_single_value_default<float>(), 0.1f, 1.0f);
  }

  float get_shadow_cutoff()
  {
    return math::clamp(
        this->get_input("Shadow Cutoff").get_single_value_default<float>(), 0.0f, 0.9f);
  }

  float get_light_screentone()
  {
    return math::clamp(
        this->get_input("Light Screentone").get_single_value_default<float>(), 0.0f, 1.0f);
  }

  float get_dark_screentone()
  {
    return math::clamp(
        this->get_input("Dark Screentone").get_single_value_default<float>(), 0.0f, 1.0f);
  }

  float get_tone_contrast()
  {
    return math::clamp(
        this->get_input("Tone Contrast").get_single_value_default<float>(), 0.0f, 1.0f);
  }

  float get_ink_threshold()
  {
    return math::clamp(
        this->get_input("Ink Threshold").get_single_value_default<float>(), 0.0f, 1.0f);
  }

  float get_white_highlights()
  {
    return math::clamp(
        this->get_input("White Highlights").get_single_value_default<float>(), 0.0f, 1.0f);
  }

  void execute_gpu()
  {
    const Result &input_image = get_input("Image");
    const Domain domain = compute_domain();
    const int width = domain.data_size.x;
    const int height = domain.data_size.y;

    const bool has_linked_pen = ink_lines_connected();
    Result generated_pen = context().create_result(ResultType::Color);
    if (!has_linked_pen) {
      float *readback = static_cast<float *>(GPU_texture_read(input_image, GPU_DATA_FLOAT, 0));
      std::vector<float> lines(size_t(width) * size_t(height), 0.0f);
      if (readback != nullptr) {
        BppInferenceModel *model = get_bundled_model();
        bpp_inference_extract_lineart(model,
                                      readback,
                                      uint32_t(width),
                                      uint32_t(height),
                                      uint32_t(math::min(width, 1280)),
                                      lines.data());
        MEM_delete(readback);
      }
      generated_pen.allocate_texture(domain);
      std::vector<float> rgba(size_t(width) * size_t(height) * 4, 1.0f);
      for (size_t i = 0; i < lines.size(); i++) {
        rgba[i * 4 + 0] = lines[i];
        rgba[i * 4 + 1] = lines[i];
        rgba[i * 4 + 2] = lines[i];
      }
      GPU_texture_update(generated_pen, GPU_DATA_FLOAT, rgba.data());
    }

    gpu::Shader *shader = context().get_shader("compositor_manga_finish");
    GPU_shader_bind(shader);

    GPU_shader_uniform_1i(shader, "auto_tone_levels", get_auto_tone_levels() ? 1 : 0);
    GPU_shader_uniform_1f(shader, "halftone_frequency", float(get_halftone_frequency()));
    GPU_shader_uniform_1f(shader, "highlight_cutoff", get_highlight_cutoff());
    GPU_shader_uniform_1f(shader, "shadow_cutoff", get_shadow_cutoff());
    GPU_shader_uniform_1f(shader, "light_screentone", get_light_screentone());
    GPU_shader_uniform_1f(shader, "dark_screentone", get_dark_screentone());
    GPU_shader_uniform_1f(shader, "tone_contrast", get_tone_contrast());
    GPU_shader_uniform_1f(shader, "ink_threshold", get_ink_threshold());
    GPU_shader_uniform_1f(shader, "white_highlights", get_white_highlights());
    GPU_shader_uniform_1i(shader, "has_ink_lines", 1);

    input_image.bind_as_texture(shader, "input_tx");
    const Result &pen_image = has_linked_pen ? get_input("Ink Lines") : generated_pen;
    pen_image.bind_as_texture(shader, "pen_tx");

    Result &output_image = get_result("Image");
    output_image.allocate_texture(domain);
    output_image.bind_as_image(shader, "output_img");

    compute_dispatch_threads_at_least(shader, domain.data_size);

    GPU_shader_unbind();
    output_image.unbind_as_image();
    pen_image.unbind_as_texture();
    input_image.unbind_as_texture();
    generated_pen.release();
  }

  void execute_cpu()
  {
    const Result &input = get_input("Image");
    const Domain domain = compute_domain();
    const int width = domain.data_size.x;
    const int height = domain.data_size.y;

    const bool auto_tone_levels = get_auto_tone_levels();
    const float halftone_frequency = float(get_halftone_frequency());
    const float highlight_cutoff = get_highlight_cutoff();
    const float shadow_cutoff = get_shadow_cutoff();
    const float light_screentone = get_light_screentone();
    const float dark_screentone = get_dark_screentone();
    const float tone_contrast = get_tone_contrast();
    const float ink_threshold = get_ink_threshold();
    const float white_highlights = get_white_highlights();
    const bool has_linked_pen = ink_lines_connected();

    std::vector<float> inferred_lines;
    if (!has_linked_pen) {
      std::vector<float> rgba(size_t(width) * size_t(height) * 4, 0.0f);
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
      inferred_lines.resize(size_t(width) * size_t(height), 0.0f);
      BppInferenceModel *model = get_bundled_model();
      bpp_inference_extract_lineart(model,
                                    rgba.data(),
                                    uint32_t(width),
                                    uint32_t(height),
                                    uint32_t(math::min(width, 1280)),
                                    inferred_lines.data());
    }

    auto manga_luma = [&](const float3 &rgb) -> float {
      const float y = math::max(0.299f * rgb.x + 0.587f * rgb.y + 0.114f * rgb.z, 0.0f);
      if (auto_tone_levels) {
        const float soft = y / (1.0f + y);
        const float normed = math::clamp((soft - 0.2f) / 0.5f, 0.0f, 1.0f);
        return std::pow(normed, 1.0f / 1.3f);
      }
      return math::clamp(y, 0.0f, 1.0f);
    };

    Result &output = get_result("Image");
    output.allocate_texture(domain);

    const Result *pen_result = has_linked_pen ? &get_input("Ink Lines") : nullptr;
    const float pitch = math::max(float(width) / math::max(halftone_frequency, 1.0f), 1.0f);
    const float cos45 = 0.70710678f;
    const float sin45 = 0.70710678f;
    const float two_pi = 6.2831853f;
    const float split = 0.5f * (highlight_cutoff + shadow_cutoff);

    parallel_for(domain.data_size, [&](const int2 texel) {
      const float4 src = float4(input.load_pixel<Color>(texel));
      const float L = manga_luma(src.xyz());

      float sum_local = 0.0f;
      float sum_sq = 0.0f;
      for (int dy = -2; dy <= 2; dy++) {
        for (int dx = -2; dx <= 2; dx++) {
          const float nl = manga_luma(
              float4(input.load_pixel_extended<Color>(texel + int2(dx, dy))).xyz());
          sum_local += nl;
          sum_sq += nl * nl;
        }
      }
      const float V = sum_local / 25.0f;
      const float std_v = std::sqrt(math::max(sum_sq / 25.0f - V * V, 0.0f));

      const bool solid = V < 0.22f;
      bool stroke = (L < V - 0.07f) && (L < 0.65f);
      const float pen = pen_result != nullptr ?
                            float4(pen_result->load_pixel_extended<Color>(texel)).x :
                            inferred_lines[size_t(texel.y) * size_t(width) + size_t(texel.x)];
      if (pen > ink_threshold) {
        stroke = true;
      }

      float cover = 0.0f;
      int level = 0;
      if (V <= shadow_cutoff) {
        level = 3;
        cover = 1.0f;
      }
      else if (V <= split) {
        level = 2;
        cover = dark_screentone;
      }
      else if (V <= highlight_cutoff) {
        level = 1;
        cover = light_screentone;
      }

      if (tone_contrast > 0.0f && level > 0 && level < 3) {
        const float a = math::clamp((std_v - 0.03f) / 0.05f, 0.0f, 1.0f) * tone_contrast;
        const float ramp = math::clamp(
            (highlight_cutoff - V) / math::max(highlight_cutoff - shadow_cutoff, 1e-3f),
            0.0f,
            1.0f);
        cover = math::interpolate(cover, ramp, a);
      }

      float hits = 0.0f;
      for (int sy = 0; sy < 3; sy++) {
        for (int sx = 0; sx < 3; sx++) {
          const float px = float(texel.x) + (float(sx) + 0.5f) / 3.0f;
          const float py = float(texel.y) + (float(sy) + 0.5f) / 3.0f;
          const float u = (px * cos45 + py * sin45) / pitch;
          const float v = (-px * sin45 + py * cos45) / pitch;
          const float spot = 1.0f - (std::cos(two_pi * u) + std::cos(two_pi * v) + 2.0f) * 0.25f;
          if (spot < cover) {
            hits += 1.0f;
          }
        }
      }
      const bool dot_ink = (hits / 9.0f) > 0.5f;
      bool page_ink = dot_ink || solid || stroke;

      if (white_highlights > 0.0f && level == 3) {
        if (pen > (1.0f - white_highlights)) {
          page_ink = false;
        }
      }

      const float out_val = page_ink ? 0.0f : 1.0f;
      output.store_pixel(texel, Color(out_val, out_val, out_val, src.w));
    });
  }
};

static NodeOperation *get_compositor_operation(Context &context, const bNode &node)
{
  return new MangaFinishOperation(context, node);
}

static void node_register()
{
  static bke::bNodeType ntype;

  cmp_node_type_base(&ntype, "CompositorNodeMangaFinish"_ustr);
  ntype.ui_name = "Screentone & Ink";
  ntype.ui_description =
      "Stylize an image into a monochrome manga page with flat tones, 45-degree halftone "
      "screentones, and crisp ink lines";
  ntype.nclass = NODE_CLASS_OP_FILTER;
  ntype.declare = node_declare;
  ntype.flag |= NODE_PREVIEW;
  ntype.get_compositor_operation = get_compositor_operation;

  bke::node_register_type(ntype);
}
NOD_REGISTER_NODE(node_register)

}  // namespace blender::nodes::node_composite_manga_finish_cc
