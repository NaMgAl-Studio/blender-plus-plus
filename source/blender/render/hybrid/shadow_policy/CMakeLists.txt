# SPDX-FileCopyrightText: 2026 Blender++ Contributors
# SPDX-License-Identifier: GPL-2.0-or-later

# Isolated pure contract target: does not rebuild or replace the live candidate.
# Parent-renderer integration is deliberately separate and not claimed here.
cmake_minimum_required(VERSION 3.20)
project(BlenderPPShadowSampleContract LANGUAGES CXX)
enable_testing()
add_library(blenderpp_shadow_sample_contract STATIC
  hybrid_shadow_policy.cc hybrid_shadow_policy.hh)
target_compile_features(blenderpp_shadow_sample_contract PUBLIC cxx_std_20)
add_executable(blenderpp_shadow_sample_contract_test hybrid_shadow_policy_test.cc)
target_link_libraries(blenderpp_shadow_sample_contract_test PRIVATE blenderpp_shadow_sample_contract)
add_test(NAME shadow_surface_sample_composition COMMAND blenderpp_shadow_sample_contract_test)

# The actual common request/scheduler sources, not a duplicate policy model.
add_executable(blenderpp_shadow_policy_validation_test
  hybrid_shadow_policy_validation_test.cc ../hybrid_contract.cc ../hybrid_scheduler.cc)
target_compile_features(blenderpp_shadow_policy_validation_test PRIVATE cxx_std_20)
add_test(NAME explicit_shadow_policy_identity COMMAND blenderpp_shadow_policy_validation_test)
