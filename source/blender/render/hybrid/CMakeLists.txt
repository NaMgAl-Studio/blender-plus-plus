# SPDX-FileCopyrightText: 2026 Blender++ Contributors
# SPDX-License-Identifier: GPL-2.0-or-later

# The exact same contract/query code can be tested before the full host build is available.
if(CMAKE_SOURCE_DIR STREQUAL CMAKE_CURRENT_SOURCE_DIR)
  cmake_minimum_required(VERSION 3.20)
  project(BlenderPPHybridContract LANGUAGES CXX)
  enable_testing()
  set(BLENDERPP_CONTRACT_STANDALONE ON)
endif()

add_library(bf_render_hybrid STATIC hybrid_contract.cc hybrid_contract.hh
  hybrid_scheduler.cc hybrid_scheduler.hh hybrid_contribution.hh hybrid_probe_publication.hh
  hybrid_volume_interval.hh)
target_include_directories(bf_render_hybrid PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
target_compile_features(bf_render_hybrid PUBLIC cxx_std_20)

if(BLENDERPP_CONTRACT_STANDALONE OR WITH_GTESTS)
  add_executable(blenderpp_hybrid_contract_test hybrid_contract_test.cc)
  target_link_libraries(blenderpp_hybrid_contract_test PRIVATE bf_render_hybrid)
  add_test(NAME blenderpp_hybrid_contract COMMAND blenderpp_hybrid_contract_test)
  add_executable(blenderpp_hybrid_scheduler_test hybrid_scheduler_test.cc)
  target_link_libraries(blenderpp_hybrid_scheduler_test PRIVATE bf_render_hybrid)
  add_test(NAME blenderpp_hybrid_scheduler COMMAND blenderpp_hybrid_scheduler_test)
  set_tests_properties(blenderpp_hybrid_scheduler PROPERTIES LABELS "HybridP1Subcheck")
  add_executable(blenderpp_hybrid_contribution_test hybrid_contribution_test.cc)
  target_link_libraries(blenderpp_hybrid_contribution_test PRIVATE bf_render_hybrid)
  add_test(NAME blenderpp_hybrid_contribution COMMAND blenderpp_hybrid_contribution_test)
  set_tests_properties(blenderpp_hybrid_contribution PROPERTIES LABELS "HybridP1OwnershipLedger")
  add_executable(blenderpp_hybrid_probe_publication_test hybrid_probe_publication_test.cc)
  target_link_libraries(blenderpp_hybrid_probe_publication_test PRIVATE bf_render_hybrid)
  add_test(NAME blenderpp_hybrid_probe_publication COMMAND blenderpp_hybrid_probe_publication_test)
  set_tests_properties(blenderpp_hybrid_probe_publication PROPERTIES LABELS "HybridP1ProbePublication")
  # CPU coefficient/phase mathematics only, never native-volume/P1 acceptance.
  add_executable(blenderpp_hybrid_volume_interval_test hybrid_volume_interval_test.cc)
  target_link_libraries(blenderpp_hybrid_volume_interval_test PRIVATE bf_render_hybrid)
  add_test(NAME blenderpp_hybrid_volume_interval COMMAND blenderpp_hybrid_volume_interval_test)
  set_tests_properties(blenderpp_hybrid_volume_interval PROPERTIES LABELS "HybridP1VolumeCore")
  add_executable(blenderpp_hybrid_probe hybrid_probe.cc)
  target_link_libraries(blenderpp_hybrid_probe PRIVATE bf_render_hybrid)
endif()
