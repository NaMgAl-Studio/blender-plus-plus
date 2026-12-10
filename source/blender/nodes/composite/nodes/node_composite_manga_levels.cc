/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/* Adapted from ashukae/ComfyUI-MangaScreen (MIT License): MangaLevels. */

#include <cmath>

#include "BLI_math_base.hh"
#include "BLI_math_vector.hh"
#include "BLI_math_vector_types.hh"

#include "GPU_shader.hh"

#include "COM_node_operation.hh"
#include "COM_utilities.hh"

#include "node_composite_util.hh"

namespace blender::nodes::node_composite_manga_levels_cc {

static void node_declare(NodeDeclarationBuilder &b)
{
  b.use_custom_socket_order();
  b.allow_any_socket_order();

  b.add_input<decl::Color>("Image"_ustr)
      .default_value({1.0f, 1.0f, 1.0f, 1.0f})
      .hide_value()
      .structure_type(StructureType::Dynamic);
  b.add_output<decl::Color>("Image"_ustr)
      .structure_type(StructureType::Dynamic)
      .align_with_previous();

  b.add_input<decl::Float>("Shadow Cutoff"_ustr).default_value(0.2f).min(0.0f).max(0.95f);
  b.add_input<decl::Float>("Highlight Cutoff"_ustr).default_value(0.7f).min(0.05f).max(1.0f);
  b.add_input<decl::Float>("Gamma"_ustr).default_value(1.3f).min(0.2f).max(3.0f);
  b.add_input<decl::Bool>("HDR Highlight Roll-Off"_ustr).default_value(true);
}

using namespace blender::compositor;

class MangaLevelsOperation : public NodeOperation {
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

  float get_shadow_cutoff()
  {
    return math::clamp(
        this->get_input("Shadow Cutoff").get_single_value_default<float>(), 0.0f, 0.95f);
  }

  float get_highlight_cutoff()
  {
    return math::clamp(
        this->get_input("Highlight Cutoff").get_single_value_default<float>(), 0.05f, 1.0f);
  }

  float get_gamma()
  {
    return math::clamp(this->get_input("Gamma").get_single_value_default<float>(), 0.2f, 3.0f);
  }

  bool get_hdr_rolloff()
  {
    return this->get_input("HDR Highlight Roll-Off").get_single_value_default<bool>();
  }

  void execute_gpu()
  {
    const Result &input_image = get_input("Image");
    const Domain domain = compute_domain();

    gpu::Shader *shader = context().get_shader("compositor_manga_levels");
    GPU_shader_bind(shader);

    GPU_shader_uniform_1f(shader, "shadow_cutoff", get_shadow_cutoff());
    GPU_shader_uniform_1f(shader, "highlight_cutoff", get_highlight_cutoff());
    GPU_shader_uniform_1f(shader, "gamma_val", get_gamma());
    GPU_shader_uniform_1i(shader, "hdr_rolloff", get_hdr_rolloff() ? 1 : 0);

    input_image.bind_as_texture(shader, "input_tx");

    Result &output_image = get_result("Image");
    output_image.allocate_texture(domain);
    output_image.bind_as_image(shader, "output_img");

    compute_dispatch_threads_at_least(shader, domain.data_size);

    GPU_shader_unbind();
    output_image.unbind_as_image();
    input_image.unbind_as_texture();
  }

  void execute_cpu()
  {
    const Result &input = get_input("Image");
    const Domain domain = compute_domain();

    const float shadow_cutoff = get_shadow_cutoff();
    const float highlight_cutoff = get_highlight_cutoff();
    const float gamma_val = get_gamma();
    const bool hdr_rolloff = get_hdr_rolloff();
    const float denom = math::max(highlight_cutoff - shadow_cutoff, 1e-3f);
    const float inv_gamma = 1.0f / math::max(gamma_val, 0.1f);

    Result &output = get_result("Image");
    output.allocate_texture(domain);

    parallel_for(domain.data_size, [&](const int2 texel) {
      const float4 src = float4(input.load_pixel<Color>(texel));
      float y = math::max(0.299f * src.x + 0.587f * src.y + 0.114f * src.z, 0.0f);
      if (hdr_rolloff) {
        y = y / (1.0f + y);
      }
      const float normed = math::clamp((y - shadow_cutoff) / denom, 0.0f, 1.0f);
      const float out_v = std::pow(normed, inv_gamma);
      output.store_pixel(texel, Color(out_v, out_v, out_v, src.w));
    });
  }
};

static NodeOperation *get_compositor_operation(Context &context, const bNode &node)
{
  return new MangaLevelsOperation(context, node);
}

static void node_register()
{
  static bke::bNodeType ntype;

  cmp_node_type_base(&ntype, "CompositorNodeMangaLevels"_ustr);
  ntype.ui_name = "Tone Levels";
  ntype.ui_description =
      "Convert to grayscale with optional HDR highlight roll-off and shadow/highlight cutoff";
  ntype.nclass = NODE_CLASS_OP_FILTER;
  ntype.declare = node_declare;
  ntype.flag |= NODE_PREVIEW;
  ntype.get_compositor_operation = get_compositor_operation;

  bke::node_register_type(ntype);
}
NOD_REGISTER_NODE(node_register)

}  // namespace blender::nodes::node_composite_manga_levels_cc
