/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "hybrid_volume_interval.hh"

#include <iomanip>
#include <iostream>
#include <limits>
#include <string>

using namespace blender::render::hybrid;
namespace {
int checks = 0, failures = 0;
void check(const char *name, bool passed)
{
  checks++;
  if (!passed) {
    failures++;
    std::cerr << "FAILED " << name << '\n';
  }
}
bool near(double a, double b, double tolerance = 2e-13)
{
  return std::abs(a - b) <= tolerance * std::max({1.0, std::abs(a), std::abs(b)});
}
VolumeMediumInterval medium(uint64_t id, Backend backend, double enter, double leave)
{
  VolumeMediumInterval result;
  result.medium_id = id;
  result.backend = backend;
  result.epoch = 31;
  result.time = 24.001;
  result.enter = enter;
  result.leave = leave;
  return result;
}
void failed_cleanly(const char *name, const VolumeIntervalResult &result,
                    VolumeIntervalStatus expected)
{
  check(name, result.status == expected && result.segments.empty() &&
                  result.transmittance == Vec3{1, 1, 1} &&
                  result.integrated_emission == Vec3{});
}
}  // namespace

int main()
{
  const VolumeIntervalContext context{31, 7, UINT64_C(18446744073709551601), 24.001, 0, 2};
  auto a = medium(UINT64_C(18446744073709551599), Backend::Eevee, 0, 2);
  a.sigma_a = {0.2, 0.5, 1};
  auto b = medium(UINT64_C(9007199254740993), Backend::Cycles, 0.5, 1.5);
  b.sigma_a = {0.1, 0.25, 0.5};
  {
    const auto result = integrate_volume_intervals(context, std::array{a});
    check("single_ready_exact_context", result.status == VolumeIntervalStatus::Ready &&
          result.context.path_id == context.path_id && result.context.time == context.time);
    for (int c = 0; c < 3; c++) {
      check("single_Beer_L2", near(result.transmittance[c], std::exp(-2 * a.sigma_a[c])));
    }
    check("single_no_emission", result.integrated_emission == Vec3{});
  }
  {
    const auto result = integrate_volume_intervals(context, std::array{a, b});
    check("overlap_three_exact_intervals", result.status == VolumeIntervalStatus::Ready &&
          result.segments.size() == 3 && result.segments[0].start == 0 &&
          result.segments[0].end == 0.5 && result.segments[1].start == 0.5 &&
          result.segments[1].end == 1.5 && result.segments[2].end == 2);
    check("lossless_uint64_and_both_backends", result.segments[1].components[0].medium_id ==
          b.medium_id && result.segments[1].components[1].medium_id == a.medium_id &&
          result.segments[1].components[0].backend == Backend::Cycles &&
          result.segments[1].components[1].backend == Backend::Eevee);
    for (int c = 0; c < 3; c++) {
      check("overlap_Beer_component_sum", near(result.transmittance[c],
            std::exp(-2 * a.sigma_a[c] - b.sigma_a[c])));
    }
    const auto reverse = integrate_volume_intervals(context, std::array{b, a});
    check("input_order_bit_invariant", result.transmittance == reverse.transmittance &&
          result.integrated_emission == reverse.integrated_emission);
  }
  {
    auto clipped = a;
    clipped.enter = -10;
    clipped.leave = 10;
    const auto result = integrate_volume_intervals(context, std::array{clipped});
    check("clip_not_full_box_double_integration", result.segments.size() == 1 &&
          near(result.transmittance[0], std::exp(-0.4)));
    const auto vacuum = integrate_volume_intervals(context, {});
    check("explicit_complete_vacuum_segment", vacuum.status == VolumeIntervalStatus::Ready &&
          vacuum.segments.size() == 1 && vacuum.segments[0].start == 0 &&
          vacuum.segments[0].end == 2 && vacuum.segments[0].components.empty() &&
          vacuum.transmittance == Vec3{1, 1, 1});
    auto narrow = b;
    narrow.leave = std::nextafter(narrow.enter, 1.0);
    const auto fine = integrate_volume_intervals(context, std::array{narrow});
    check("no_epsilon_dropped_boundary", fine.status == VolumeIntervalStatus::Ready &&
          fine.segments.size() == 3 && fine.segments[1].start == narrow.enter &&
          fine.segments[1].end == narrow.leave && fine.segments[1].components.size() == 1);
  }
  {
    auto c = a, d = b;
    c.emission = {0.4, 0.8, 1.2};
    d.emission = {0.1, 0.2, 0.3};
    const auto result = integrate_volume_intervals(context, std::array{c, d});
    for (int channel = 0; channel < 3; channel++) {
      const double sa = c.sigma_a[channel], sb = d.sigma_a[channel];
      const double ja = c.emission[channel], jb = d.emission[channel];
      const double first = ja * (-std::expm1(-sa * 0.5)) / sa;
      const double middle = (ja + jb) * (-std::expm1(-(sa + sb))) / (sa + sb);
      const double last = first;
      const double expected = first + std::exp(-sa * 0.5) * middle +
                              std::exp(-sa * 1.5 - sb) * last;
      check("emission_actual_attenuation_no_post_overlay", near(result.integrated_emission[channel], expected));
    }
    c.sigma_a = {};
    const auto zero = integrate_volume_intervals(context, std::array{c});
    check("zero_extinction_emission_limit", near(zero.integrated_emission[0], 0.8));
    c.sigma_a = {1e-18, 1e-18, 1e-18};
    const auto small = integrate_volume_intervals(context, std::array{c});
    check("expm1_not_cancellation_zero", near(small.integrated_emission[0], 0.8));
    c.sigma_a = {1e-308, 1e-308, 1e-308};
    auto tiny_context = context;
    tiny_context.end = 1e-308;
    c.leave = tiny_context.end;
    const auto tiny = integrate_volume_intervals(tiny_context, std::array{c});
    check("optical_depth_underflow_uses_distance_limit", tiny.integrated_emission[0] > 0 &&
          near(tiny.integrated_emission[0] / 1e-308, 0.4));
  }
  {
    const auto expect_medium_error = [&](VolumeMediumInterval c, VolumeIntervalStatus status) {
      failed_cleanly("typed_failure_no_partial_commit", integrate_volume_intervals(context, std::array{a, c}), status);
    };
    auto c = b;
    c.epoch++;
    expect_medium_error(c, VolumeIntervalStatus::StaleEpoch);
    c = b; c.time = std::nextafter(context.time, 25.0);
    expect_medium_error(c, VolumeIntervalStatus::TimeMismatch);
    c = b; c.homogeneous = false;
    expect_medium_error(c, VolumeIntervalStatus::UnsupportedDensityField);
    c = b; c.medium_id = a.medium_id;
    expect_medium_error(c, VolumeIntervalStatus::DuplicateActiveMedium);
    c = b; c.sigma_a[0] = -0.1;
    expect_medium_error(c, VolumeIntervalStatus::InvalidMedium);
    c = b; c.sigma_s[0] = std::numeric_limits<double>::quiet_NaN();
    expect_medium_error(c, VolumeIntervalStatus::InvalidMedium);
    c = b; c.backend = Backend::Unassigned;
    expect_medium_error(c, VolumeIntervalStatus::InvalidMedium);
    c = b; c.anisotropy = 1;
    expect_medium_error(c, VolumeIntervalStatus::InvalidMedium);
    c = b; c.enter = c.leave;
    expect_medium_error(c, VolumeIntervalStatus::InvalidInterval);
    c = b; c.sigma_a = {1e308, 1e308, 1e308};
    auto huge = a; huge.sigma_a = c.sigma_a;
    failed_cleanly("overflow_no_partial_accepted_segments", integrate_volume_intervals(context, std::array{huge, c}), VolumeIntervalStatus::NonFiniteResult);
    auto invalid = context; invalid.generation = 0;
    failed_cleanly("generation_required", integrate_volume_intervals(invalid, std::array{a}), VolumeIntervalStatus::InvalidContext);
    invalid = context; invalid.end = -1;
    failed_cleanly("distance_invalid", integrate_volume_intervals(invalid, std::array{a}), VolumeIntervalStatus::InvalidInterval);
  }
  const std::array<VolumePhaseComponent, 2> phases = {{
      {a.medium_id, Backend::Eevee, {0.3, 0.1, 0.0}, -0.3},
      {b.medium_id, Backend::Cycles, {0.1, 0.2, 0.4}, 0.7}}};
  {
    const double wa = 0.4 / 1.1, wb = 0.7 / 1.1;
    for (double cosine : {-1., -0.9, -0.3, 0., 0.3, 0.9, 1.}) {
      const auto value = evaluate_volume_phase(phases, cosine);
      const double pa = volume_hg_phase(cosine, -0.3), pb = volume_hg_phase(cosine, 0.7);
      check("two_HG_pdf_not_average_g", value.status == VolumeIntervalStatus::Ready &&
            near(value.pdf, wa * pa + wb * pb));
      for (int c = 0; c < 3; c++) {
        check("RGB_individual_phase_weights", near(value.scattering_density[c],
              phases[0].sigma_s[c] * pa + phases[1].sigma_s[c] * pb));
      }
    }
    const double mixed = evaluate_volume_phase(phases, 0.9).pdf;
    const double wrong = volume_hg_phase(0.9, wa * (-0.3) + wb * 0.7);
    check("average_g_negative_control_discriminates", std::abs(mixed - wrong) > 0.05);
    double norm = 0, mean = 0;
    constexpr int count = 200000;
    for (int i = 0; i < count; i++) {
      const double cosine = -1 + 2 * (i + 0.5) / count;
      const double weight = evaluate_volume_phase(phases, cosine).pdf *
                            4 * std::numbers::pi / count;
      norm += weight;
      mean += weight * cosine;
    }
    check("whole_sphere_pdf_normalized", near(norm, 1, 5e-9));
    check("whole_sphere_mean_preserves_components", near(mean, wa * (-0.3) + wb * 0.7, 5e-9));
  }
  {
    for (double select : {0., 0.1, 0.4, std::nextafter(1., 0.)}) {
      for (double polar : {0., 0.25, 0.5, std::nextafter(1., 0.)}) {
        const auto sample = sample_volume_phase(phases, select, polar, 0.75);
        const auto evaluation = evaluate_volume_phase(phases, sample.cosine);
        check("sample_full_mixture_pdf_not_selected_lobe", sample.status == VolumeIntervalStatus::Ready &&
              near(sample.pdf, evaluation.pdf) && sample.cosine >= -1 && sample.cosine <= 1 &&
              near(sample.azimuth, 1.5 * std::numbers::pi));
        check("sample_retains_backend_id", select < 0.4 / 1.1 ?
              sample.selected_medium_id == a.medium_id && sample.selected_backend == Backend::Eevee :
              sample.selected_medium_id == b.medium_id && sample.selected_backend == Backend::Cycles);
        for (int c = 0; c < 3; c++) {
          check("sample_unbiased_RGB_weight", near(sample.weight[c] * sample.pdf,
                sample.scattering_density[c]));
        }
      }
    }
    for (double g : {-0.7, -0.3, -1e-10, 0., 1e-10, 0.3, 0.7}) {
      const std::array<VolumePhaseComponent, 1> one = {{{7, Backend::Cycles, {1,1,1}, g}}};
      double mean = 0;
      constexpr int count = 10000;
      for (int i = 0; i < count; i++) {
        mean += sample_volume_phase(one, 0.5, (i + 0.5) / count, 0.).cosine / count;
      }
      check("inverse_CDF_mean_each_original_g", near(mean, g, 1e-7));
    }
    for (double g : {std::nextafter(-1., 0.), std::nextafter(1., 0.)}) {
      const std::array<VolumePhaseComponent, 1> one = {{{7, Backend::Cycles, {1,1,1}, g}}};
      for (double polar : {0., 0.5, std::nextafter(1., 0.)}) {
        check("valid_extreme_g_finite", sample_volume_phase(one, 0.5, polar, 0.).status == VolumeIntervalStatus::Ready);
      }
    }
    check("no_fake_scattering_in_vacuum", evaluate_volume_phase({}, 0).status == VolumeIntervalStatus::NoScattering &&
          sample_volume_phase({}, 0.5, 0.5, 0.5).status == VolumeIntervalStatus::NoScattering);
    check("invalid_cosine_rejected", evaluate_volume_phase(phases, 1.1).status == VolumeIntervalStatus::InvalidPhaseSample);
    check("invalid_rng_no_clamping", sample_volume_phase(phases, 1., 0.5, 0.5).status == VolumeIntervalStatus::InvalidPhaseSample);
    auto duplicate = phases; duplicate[1].medium_id = duplicate[0].medium_id;
    check("duplicate_phase_rejected", evaluate_volume_phase(duplicate, 0).status == VolumeIntervalStatus::InvalidPhaseSample);
  }
  std::cout << "TOTAL " << checks << " FAILED " << failures
            << " SCOPE homogeneous_interval_and_multicomponent_phase_CPU_only_not_native_volume_or_P1\n";
  return failures ? 1 : 0;
}
