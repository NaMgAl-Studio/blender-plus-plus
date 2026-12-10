/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/* Adapted from ashukae/ComfyUI-MangaScreen (MIT License): MangaPanel. */

#include <cmath>

#include "BLI_math_base.hh"
#include "BLI_math_vector.hh"
#include "BLI_math_vector_types.hh"

#include "UI_resources.hh"

#include "GPU_shader.hh"

#include "COM_node_operation.hh"
#include "COM_utilities.hh"

#include "node_composite_util.hh"

namespace blender::nodes::node_composite_manga_panel_cc {

enum class MangaPanelFrame {
  ORIGINAL = 0,
  SQUARE_1_1 = 1,
  PORTRAIT_3_4 = 2,
  WIDE_16_9 = 3,
  TALL_9_16 = 4,
};

enum class MangaPanelPaper {
  WHITE = 0,
  WARM = 1,
  NEWSPRINT = 2,
};

static const EnumPropertyItem frame_items[] = {
    {int(MangaPanelFrame::ORIGINAL), "ORIGINAL", 0, "Original", "Keep the original aspect ratio"},
    {int(MangaPanelFrame::SQUARE_1_1), "SQUARE_1_1", 0, "1:1 Square", "Square 1:1 panel"},
    {int(MangaPanelFrame::PORTRAIT_3_4), "PORTRAIT_3_4", 0, "3:4 Portrait", "Portrait 3:4 panel"},
    {int(MangaPanelFrame::WIDE_16_9), "WIDE_16_9", 0, "16:9 Wide", "Widescreen 16:9 panel"},
    {int(MangaPanelFrame::TALL_9_16), "TALL_9_16", 0, "9:16 Vertical", "Vertical 9:16 panel"},
    {0, nullptr, 0, nullptr, nullptr},
};

static const EnumPropertyItem paper_items[] = {
    {int(MangaPanelPaper::WHITE), "WHITE", 0, "White", "Pure white manga paper"},
    {int(MangaPanelPaper::WARM), "WARM", 0, "Warm", "Warm off-white paper"},
    {int(MangaPanelPaper::NEWSPRINT), "NEWSPRINT", 0, "Newsprint", "Cream newsprint paper"},
    {0, nullptr, 0, nullptr, nullptr},
};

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

  b.add_input<decl::Menu>("Aspect Ratio"_ustr)
      .static_items(frame_items)
      .default_value(MenuValue(int(MangaPanelFrame::ORIGINAL)))
      .optional_label();
  b.add_input<decl::Float>("Crop X"_ustr).default_value(0.5f).min(0.0f).max(1.0f);
  b.add_input<decl::Float>("Crop Y"_ustr).default_value(0.4f).min(0.0f).max(1.0f);
  b.add_input<decl::Int>("Border Width"_ustr).default_value(5).min(0).max(40);
  b.add_input<decl::Int>("Page Margin"_ustr).default_value(60).min(0).max(400);
  b.add_input<decl::Menu>("Paper Tint"_ustr)
      .static_items(paper_items)
      .default_value(MenuValue(int(MangaPanelPaper::WHITE)))
      .optional_label();
  b.add_input<decl::Float>("Ink Density"_ustr).default_value(0.5f).min(0.0f).max(1.0f);
}

using namespace blender::compositor;

static float aspect_for_frame(const MangaPanelFrame frame)
{
  switch (frame) {
    case MangaPanelFrame::SQUARE_1_1:
      return 1.0f;
    case MangaPanelFrame::PORTRAIT_3_4:
      return 3.0f / 4.0f;
    case MangaPanelFrame::WIDE_16_9:
      return 16.0f / 9.0f;
    case MangaPanelFrame::TALL_9_16:
      return 9.0f / 16.0f;
    case MangaPanelFrame::ORIGINAL:
    default:
      return 0.0f;
  }
}

static float hash21_cpu(const int2 p)
{
  uint32_t n = uint32_t(p.x) * 1597334673u ^ uint32_t(p.y) * 3812015801u;
  n = (n ^ (n >> 13)) * 1274126177u;
  return float(n & 0x00ffffffu) / float(0x01000000u);
}

class MangaPanelOperation : public NodeOperation {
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

  MangaPanelFrame get_frame()
  {
    return MangaPanelFrame(
        this->get_input("Aspect Ratio").get_single_value_default<MenuValue>().value);
  }

  MangaPanelPaper get_paper()
  {
    return MangaPanelPaper(
        this->get_input("Paper Tint").get_single_value_default<MenuValue>().value);
  }

  float get_crop_x()
  {
    return math::clamp(this->get_input("Crop X").get_single_value_default<float>(), 0.0f, 1.0f);
  }

  float get_crop_y()
  {
    return math::clamp(this->get_input("Crop Y").get_single_value_default<float>(), 0.0f, 1.0f);
  }

  int get_border(const int width)
  {
    const int base = math::clamp(
        this->get_input("Border Width").get_single_value_default<int>(), 0, 40);
    const float k = float(width) / 1024.0f;
    return int(std::round(float(base) * k));
  }

  int get_margin(const int width)
  {
    const int base = math::clamp(
        this->get_input("Page Margin").get_single_value_default<int>(), 0, 400);
    const float k = float(width) / 1024.0f;
    return int(std::round(float(base) * k));
  }

  float get_ink()
  {
    return math::clamp(
        this->get_input("Ink Density").get_single_value_default<float>(), 0.0f, 1.0f);
  }

  void execute_gpu()
  {
    const Result &input_image = get_input("Image");
    const Domain domain = compute_domain();

    gpu::Shader *shader = context().get_shader("compositor_manga_panel");
    GPU_shader_bind(shader);

    GPU_shader_uniform_1f(shader, "target_aspect", aspect_for_frame(get_frame()));
    GPU_shader_uniform_1f(shader, "crop_x", get_crop_x());
    GPU_shader_uniform_1f(shader, "crop_y", get_crop_y());
    GPU_shader_uniform_1i(shader, "border_px", get_border(domain.data_size.x));
    GPU_shader_uniform_1i(shader, "margin_px", get_margin(domain.data_size.x));
    GPU_shader_uniform_1i(shader, "paper_mode", int(get_paper()));
    GPU_shader_uniform_1f(shader, "ink_strength", get_ink());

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
    const int width = domain.data_size.x;
    const int height = domain.data_size.y;

    const float target_aspect = aspect_for_frame(get_frame());
    const float crop_x = get_crop_x();
    const float crop_y = get_crop_y();
    const int border_px = get_border(width);
    const int margin_px = get_margin(width);
    const MangaPanelPaper paper_mode = get_paper();
    const float ink_strength = get_ink();

    float3 paper_rgb(1.0f, 1.0f, 1.0f);
    float fibre = 0.0f;
    if (paper_mode == MangaPanelPaper::WARM) {
      paper_rgb = float3(251.0f, 250.0f, 247.0f) / 255.0f;
      fibre = 1.5f / 255.0f;
    }
    else if (paper_mode == MangaPanelPaper::NEWSPRINT) {
      paper_rgb = float3(246.0f, 243.0f, 236.0f) / 255.0f;
      fibre = 3.0f / 255.0f;
    }

    int cw = width;
    int ch = height;
    if (target_aspect > 0.0f) {
      const float cur_aspect = float(width) / math::max(float(height), 1.0f);
      if (cur_aspect <= target_aspect) {
        cw = width;
        ch = math::max(int(std::round(float(width) / target_aspect)), 1);
      }
      else {
        ch = height;
        cw = math::max(int(std::round(float(height) * target_aspect)), 1);
      }
      cw = math::min(cw, width);
      ch = math::min(ch, height);
    }

    const int x0 = int(std::round(float(width - cw) * crop_x));
    const int y0 = int(std::round(float(height - ch) * crop_y));
    const int inner_w = math::max(width - 2 * margin_px, 1);
    const int inner_h = math::max(height - 2 * margin_px, 1);
    const float3 ink_rgb = (float3(26.0f, 25.0f, 28.0f) / 255.0f) * ink_strength;

    Result &output = get_result("Image");
    output.allocate_texture(domain);

    parallel_for(domain.data_size, [&](const int2 texel) {
      const float3 base = paper_rgb + fibre * (hash21_cpu(texel) - 0.5f) * 2.0f;
      const bool in_margin = (texel.x < margin_px || texel.x >= width - margin_px ||
                              texel.y < margin_px || texel.y >= height - margin_px);

      float ink = 0.0f;
      float alpha = 1.0f;
      if (!in_margin) {
        const int ix = texel.x - margin_px;
        const int iy = texel.y - margin_px;
        const bool on_border = border_px > 0 &&
                               (ix < border_px || ix >= inner_w - border_px ||
                                iy < border_px || iy >= inner_h - border_px);
        if (on_border) {
          ink = 1.0f;
        }
        else {
          const int sx = math::clamp(
              x0 + int((float(ix) + 0.5f) * float(cw) / float(inner_w)), 0, width - 1);
          const int sy = math::clamp(
              y0 + int((float(iy) + 0.5f) * float(ch) / float(inner_h)), 0, height - 1);
          const float4 src = float4(input.load_pixel<Color>(int2(sx, sy)));
          const float luma = 0.299f * src.x + 0.587f * src.y + 0.114f * src.z;
          ink = luma < 0.5f ? 1.0f : 0.0f;
          alpha = src.w;
        }
      }

      if (ink_strength > 0.0f) {
        const float mottle = 1.0f - 0.05f * ink_strength * hash21_cpu(texel / 4);
        ink *= mottle;
      }

      const float3 out_rgb = math::clamp(
          math::interpolate(base, ink_rgb, ink), float3(0.0f), float3(1.0f));
      output.store_pixel(texel, Color(out_rgb.x, out_rgb.y, out_rgb.z, alpha));
    });
  }
};

static NodeOperation *get_compositor_operation(Context &context, const bNode &node)
{
  return new MangaPanelOperation(context, node);
}

static void node_register()
{
  static bke::bNodeType ntype;

  cmp_node_type_base(&ntype, "CompositorNodeMangaPanel"_ustr);
  ntype.ui_name = "Panel Border";
  ntype.ui_description =
      "Crop and frame a finished manga page with panel borders, margins, and paper/ink texture";
  ntype.nclass = NODE_CLASS_OP_FILTER;
  ntype.declare = node_declare;
  ntype.flag |= NODE_PREVIEW;
  ntype.get_compositor_operation = get_compositor_operation;

  bke::node_register_type(ntype);
}
NOD_REGISTER_NODE(node_register)

}  // namespace blender::nodes::node_composite_manga_panel_cc
