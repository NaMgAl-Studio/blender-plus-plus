# SPDX-FileCopyrightText: 2011-2023 Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

# Use '--write-blend=/tmp/test.blend' to view output

set(TEST_SRC_DIR ${CMAKE_SOURCE_DIR}/tests/files)
set(TEST_PYTHON_DIR ${CMAKE_SOURCE_DIR}/tests/python)
set(TEST_OUT_DIR ${CMAKE_BINARY_DIR}/tests)

# ugh, any better way to do this on testing only?
file(MAKE_DIRECTORY ${TEST_OUT_DIR})
file(MAKE_DIRECTORY ${TEST_OUT_DIR}/io_tests)
file(MAKE_DIRECTORY ${TEST_OUT_DIR}/blendfile_io)

# Check which tests can be enabled.
if(IS_DIRECTORY ${TEST_SRC_DIR}/render)
  set(TEST_SRC_DIR_EXISTS TRUE)

  if(OPENIMAGEIO_TOOL)
    set(TEST_OPENIMAGEIO_TOOL_EXISTS TRUE)
  else()
    set(TEST_OPENIMAGEIO_TOOL_EXISTS FALSE)
    message(STATUS "Tests: Disabling render tests, missing oiiotool")
  endif()
else()
  set(TEST_SRC_DIR_EXISTS FALSE)
  message(STATUS "Tests: Disabling most tests, no test data in ${TEST_SRC_DIR}")
endif()

if(WITH_SYSTEM_PYTHON_TESTS)
  if(NOT EXISTS "${TEST_SYSTEM_PYTHON_EXE}")
    message(STATUS
      "Tests: Disabling 'System Python', no valid system python path, set TEST_SYSTEM_PYTHON_EXE."
    )
    set(WITH_SYSTEM_PYTHON_TESTS OFF)
  endif()
endif()

# Run Blender command with parameters.
function(add_blender_test_impl testname envvars_list exe)
  add_test(
    NAME ${testname}
    COMMAND ${exe} ${ARGN}
  )
  blender_test_set_envvars("${testname}" "${envvars_list}")
endfunction()

function(add_blender_test testname)
  add_blender_test_impl(
    "${testname}"
    ""
    "${TEST_BLENDER_EXE}"
    ${TEST_BLENDER_EXE_PARAMS}
    "${TEST_BLENDER_EXE_PARAMS_NO_THUMB}"
    ${ARGN}
  )
endfunction()

function(add_blender_test_allow_error testname)
  # Remove `--debug-exit-on-error` since errors are printed on e.g. meshes with
  # invalid data or failed image loading, but sometimes we want to test those.
  set(EXE_PARAMS ${TEST_BLENDER_EXE_PARAMS})
  list(REMOVE_ITEM EXE_PARAMS --debug-exit-on-error)
  add_blender_test_impl(
    "${testname}"
    ""
    "${TEST_BLENDER_EXE}"
    ${EXE_PARAMS}
    "${TEST_BLENDER_EXE_PARAMS_NO_THUMB}"
    ${ARGN}
  )
endfunction()

if(WITH_UI_TESTS)
  set(_blender_headless_env_vars "BLENDER_BIN=${TEST_BLENDER_EXE}")
  if(WITH_UI_TESTS_HEADLESS)

    # Currently only WAYLAND is supported, support for others may be added later.
    # In this case none of the WESTON environment variables will be used.
    if(WITH_GHOST_WAYLAND)
      set(_weston_bin_in_libdir OFF)
      if(DEFINED LIBDIR)
        set(_weston_bin_default "${LIBDIR}/wayland_weston/bin/weston")
      else()
        set(_weston_bin_default "weston")
      endif()
      set(WESTON_BIN "${_weston_bin_default}" CACHE STRING "\
  The location of weston, leave blank for the default location."
      )
      mark_as_advanced(WESTON_BIN)
      if((DEFINED LIBDIR) AND ("${WESTON_BIN}" STREQUAL "${_weston_bin_default}"))
        set(_weston_bin_in_libdir ON)
      endif()

      list(APPEND _blender_headless_env_vars
        "WESTON_BIN=${WESTON_BIN}"
      )

      if(_weston_bin_in_libdir)
        list(APPEND _blender_headless_env_vars
          "WAYLAND_ROOT_DIR=${LIBDIR}/wayland"
          "WESTON_ROOT_DIR=${LIBDIR}/wayland_weston"
        )
      endif()
    endif()
  else()
    list(APPEND _blender_headless_env_vars
      "PASS_THROUGH=1"
    )
  endif()
  function(add_blender_test_ui_backend testname backend)
    # Remove `--background`
    set(EXE_PARAMS ${TEST_BLENDER_EXE_PARAMS})
    list(REMOVE_ITEM EXE_PARAMS --background)
    add_blender_test_impl(
      "${testname}"
      "${_blender_headless_env_vars}"
      "${TEST_PYTHON_EXE}"
      "${CMAKE_SOURCE_DIR}/tests/utils/blender_headless.py"
      # NOTE: attempting to maximize the window causes problems with a headless `weston`,
      # while this could be investigated, use windowed mode instead.
      # Use a window size that balances software GPU rendering with enough room to use the UI.
      --factory-startup
      # Workaround for https://projects.blender.org/blender/blender/issues/154770.
      --no-native-pixels
      # No need for window frame with tests.
      --no-window-frame
      -p 0 0 800 600
      --gpu-backend ${backend}
      # Log operator calls at a debug level so it is easier to debug runs on the buildbot that fail
      --log "operator" --log-level "debug"
      "${EXE_PARAMS}"
      "${TEST_BLENDER_EXE_PARAMS_NO_THUMB}"
      "${ARGN}"
    )
  endfunction()
  function(add_blender_test_ui testname)
    if(WITH_OPENGL_BACKEND)
      add_blender_test_ui_backend(
        "ui_opengl_${testname}"
        "opengl"
        "${ARGN}"
      )
    endif()
    if(WITH_METAL_BACKEND)
      add_blender_test_ui_backend(
        "ui_metal_${testname}"
        "metal"
        "${ARGN}"
      )
    endif()
    if(WITH_VULKAN_BACKEND AND WITH_GPU_RENDER_TESTS_VULKAN AND WITH_UI_TESTS_VULKAN)
      add_blender_test_ui_backend(
        "ui_vulkan_${testname}"
        "vulkan"
        "${ARGN}"
      )
    endif()
  endfunction()
endif()

# Run Python script outside Blender.
function(add_python_test testname testscript)
  if(NOT TEST_PYTHON_EXE)
    message(FATAL_ERROR "No Python configured for running tests, set TEST_PYTHON_EXE.")
  endif()

  add_test(
    NAME ${testname}
    COMMAND ${TEST_PYTHON_EXE} ${TEST_PYTHON_EXE_EXTRA_ARGS} ${testscript} ${ARGN}
    WORKING_DIRECTORY $<TARGET_FILE_DIR:blender>
  )
  blender_test_set_envvars("${testname}" "")
endfunction()

# Run Python render test.
function(add_render_test testname testscript)
  if(TEST_OPENIMAGEIO_TOOL_EXISTS)
    set(_args ${ARGN} --blender "${TEST_BLENDER_EXE}" --oiiotool "${OPENIMAGEIO_TOOL}")
    if(WITH_TESTS_BATCHED)
      list(APPEND _args --batch)
    endif()
    add_python_test(${testname} ${testscript} ${_args})
  endif()
endfunction()

# Run Python script outside Blender, using system default Python3 interpreter,
# NOT the one specified in `TEST_PYTHON_EXE`.
function(add_system_python_test testname testscript)
  if(NOT WITH_SYSTEM_PYTHON_TESTS)
    return()
  endif()

  add_test(
    NAME ${testname}
    COMMAND ${TEST_SYSTEM_PYTHON_EXE} ${testscript} ${ARGN}
    WORKING_DIRECTORY $<TARGET_FILE_DIR:blender>
  )
  blender_test_set_envvars("${testname}" "")
endfunction()

# ------------------------------------------------------------------------------
# TESTS USING SYSTEM PYTHON
# ------------------------------------------------------------------------------

add_system_python_test(
  script_validate_on_system_python
  ${CMAKE_CURRENT_LIST_DIR}/system_python/load_tool_scripts.py
  --root-dir ${CMAKE_SOURCE_DIR}
)

# ------------------------------------------------------------------------------
# GENERAL PYTHON CORRECTNESS TESTS
# ------------------------------------------------------------------------------

# Host-only guards for the formal P1 manifest/quality protocol. These never
# certify rendering or replace any of the24 original HybridP1Subcheck tests.
add_python_test(
  hybrid_p1_unified_runner_guards
  ${CMAKE_CURRENT_LIST_DIR}/test_hybrid_render_tests.py
  --out-root ${TEST_OUT_DIR}/hybrid_p1_unified_runner_guards
)
set_tests_properties(hybrid_p1_unified_runner_guards PROPERTIES LABELS "HybridP1ProtocolGuard")

# Full named shadow-sample identities and lossless large-capture streaming.
# Synthetic guards only; keep every original rendering test unchanged.
add_python_test(
  hybrid_p1_shadow_sample_identity_guards
  ${CMAKE_CURRENT_LIST_DIR}/test_hybrid_shadow_sample_identity.py
  --out-root ${TEST_OUT_DIR}/hybrid_p1_shadow_sample_identity_guards
)
set_tests_properties(hybrid_p1_shadow_sample_identity_guards PROPERTIES LABELS "HybridP1ProtocolGuard")


# Canonical inventory and fixture input checks are not image/render acceptance.
# Keep them outside HybridP1Subcheck so the original GPU suite remains intact.
add_python_test(
  hybrid_p1_interaction_catalog_guards
  ${CMAKE_CURRENT_LIST_DIR}/test_hybrid_p1_interactions.py
  --out-root ${TEST_OUT_DIR}/hybrid_p1_interaction_catalog_guards
)
set_tests_properties(hybrid_p1_interaction_catalog_guards PROPERTIES LABELS "HybridP1ProtocolGuard")

add_blender_test(
  hybrid_p1_canonical_fixture_inputs
  --disable-autoexec --debug-memory --python-exit-code 17
  --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_interactions_fixture_audit.py
  -- --out-root ${TEST_OUT_DIR}/hybrid_p1_canonical_fixture_inputs
)
set_tests_properties(hybrid_p1_canonical_fixture_inputs PROPERTIES LABELS "HybridP1FixtureInput")

# Synthetic, portable volume/input/identity guards. These do not run a renderer
# and do not require developer-local validation captures.
foreach(guard_test IN ITEMS volume_spec source_negative_dependency capture_identity)
  add_python_test(
    hybrid_p1_${guard_test}_guards
    ${CMAKE_CURRENT_LIST_DIR}/test_hybrid_p1_${guard_test}.py
    --out-root ${TEST_OUT_DIR}/hybrid_p1_${guard_test}_guards
  )
  set_tests_properties(hybrid_p1_${guard_test}_guards PROPERTIES LABELS "HybridP1ProtocolGuard")
endforeach()

add_blender_test(
  script_load_keymap
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_keymap_completeness.py
)

add_blender_test(
  script_validate_keymap
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_keymap_validate.py
  -- --relaxed  # Disable minor things that should not cause tests to break.
)

add_blender_test(
  script_load_addons
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_load_addons.py
)

add_blender_test(
  script_load_modules
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_load_py_modules.py
)

add_blender_test(
  script_bundled_modules
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_bundled_modules.py -- --inside-blender
)

add_blender_test(
  script_http_downloader
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_http_downloader.py
)

add_blender_test(
  script_disk_file_hash_service_test
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_disk_file_hash_service_test.py
)

add_blender_test(hybrid_p1_backend_animation
  --disable-autoexec --python-exit-code 17
  --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_backend_animation.py
  -- --out-root ${TEST_OUT_DIR}/hybrid_p1_backend_animation)
set_tests_properties(hybrid_p1_backend_animation PROPERTIES LABELS "HybridP1Subcheck")

# Native CY volume coefficient observer is its own category, never an extra
# original24/GPU subcheck or evidence of mixed volume / P1 acceptance.
if(WITH_CYCLES AND WITH_CYCLES_OSL)
  add_blender_test(hybrid_p1_native_volume_coefficients
    --disable-autoexec --debug-memory --python-exit-code 17
    --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_native_volume_coefficients_v4.py
    -- --out-root ${TEST_OUT_DIR}/hybrid_p1_native_volume_coefficients)
  set_tests_properties(hybrid_p1_native_volume_coefficients PROPERTIES LABELS "HybridP1NativeVolumeService")
endif()

# A finite ORIGINAL native-froxel observer capture, not a point/mixed-volume
# acceptance test and never an extra original24 HybridP1Subcheck.
if(WITH_GPU_RENDER_TESTS)
  add_blender_test(hybrid_p1_native_eevee_volume_observer
    --disable-autoexec --debug-memory --python-exit-code 17
    --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_native_eevee_volume_observer_v5.py
    -- --out-root ${TEST_OUT_DIR}/hybrid_p1_native_eevee_volume_observer
    --mode on --case overlap_outside --variant two_phase --samples 256 --capacity 1)
  set_tests_properties(hybrid_p1_native_eevee_volume_observer PROPERTIES
    LABELS "HybridP1NativeEVVolumeObserverCapture")
endif()

# Independent reference stays explicit even when GPU tests are disabled.
set(BLENDERPP_P1_CAMERA_REFERENCE "" CACHE FILEPATH
  "Frozen camera Position reference rendered by the unmodified Cycles executable")
set(BLENDERPP_P1_SHADOW_REFERENCES "" CACHE PATH
  "Directory of frozen native-light-shadow references from unmodified Cycles")
set(BLENDERPP_P1_EV_LIGHTING_REFERENCES "" CACHE PATH
  "Directory of independent original EV forward-lighting point references")
set(BLENDERPP_P1_BYTE_COLOR_REFERENCE "" CACHE FILEPATH
  "Independent upstream CPU byte conversion and original OCIO Film matrix reference")
set(BLENDERPP_P1_SOURCE_VIEW_REFERENCE "" CACHE FILEPATH
  "Independent unmodified EV auxiliary-view original Boolean/attribute component references")
set(BLENDERPP_P1_SOURCE_CAMERA_SEQUENCE "" CACHE FILEPATH
  "Independent original complete camera64 sequence for offscreen geometry")
set(BLENDERPP_P1_SOURCE_VISIBLE_CAMERA_SEQUENCE "" CACHE FILEPATH
  "Independent original complete camera64 sequence with target primary occlusions")
set(BLENDERPP_P1_SOURCE_SEQUENCE_REFERENCE "" CACHE FILEPATH
  "Original64-view Boolean controls, not rounded/fitted per-sample oracle")
set(BLENDERPP_P1_SOURCE_RAW_REFERENCE "" CACHE FILEPATH
  "Read-only original GPU exact sample references, full64 renderer unchanged")
set(BLENDERPP_P1_SOURCE_GEOMETRY_REFERENCE "" CACHE FILEPATH
  "Original GPU binary32 Raycast geometry reference, not quantized Film mean")
# CPU-only node service is not an EV GPU/replay or full P1 acceptance test.
if(WITH_CYCLES AND EXISTS "${BLENDERPP_P1_CAMERA_REFERENCE}" AND
   EXISTS "${BLENDERPP_P1_BYTE_COLOR_REFERENCE}")
  add_blender_test_allow_error(hybrid_p1_raycast_service
    --disable-autoexec --python-exit-code 17
    --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_raycast_service.py
    -- --out-root ${TEST_OUT_DIR}/hybrid_p1_raycast_service
    --camera-reference ${BLENDERPP_P1_CAMERA_REFERENCE}
    --byte-color-reference ${BLENDERPP_P1_BYTE_COLOR_REFERENCE})
  set_tests_properties(hybrid_p1_raycast_service PROPERTIES LABELS "HybridP1Subcheck")
endif()
# Alloy native EV query subchecks. They do not certify P1 or mixed Beauty rendering.
if(WITH_GPU_RENDER_TESTS)
  add_blender_test_allow_error(hybrid_p1_node_semantics
    --disable-autoexec --python-exit-code 17
    --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_node_semantics.py
    -- --out-root ${TEST_OUT_DIR}/hybrid_p1_node_semantics)
  set_tests_properties(hybrid_p1_node_semantics PROPERTIES LABELS "GPU;HybridP1Subcheck")
  add_blender_test_allow_error(hybrid_p1_eevee_native_lighting
    --disable-autoexec --python-exit-code 17
    --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_eevee_lighting.py
    -- --out-root ${TEST_OUT_DIR}/hybrid_p1_eevee_native_lighting
    --references "${BLENDERPP_P1_EV_LIGHTING_REFERENCES}")
  set_tests_properties(hybrid_p1_eevee_native_lighting PROPERTIES LABELS "GPU;HybridP1Subcheck")
  add_blender_test_allow_error(hybrid_p1_eevee_shadow_samples
    --disable-autoexec --python-exit-code 17
    --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_eevee_shadow_samples.py
    -- --out-root ${TEST_OUT_DIR}/hybrid_p1_eevee_shadow_samples
    --references "${BLENDERPP_P1_EV_LIGHTING_REFERENCES}")
  set_tests_properties(hybrid_p1_eevee_shadow_samples PROPERTIES LABELS "GPU;HybridP1Subcheck")
  add_blender_test_allow_error(
    hybrid_p1_eevee_gpu_query
    --disable-autoexec
    --python-exit-code 17
    --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_eevee_query.py
    -- --out-root ${TEST_OUT_DIR}/hybrid_p1_eevee_gpu_query
  )
  set_tests_properties(hybrid_p1_eevee_gpu_query PROPERTIES LABELS "GPU;HybridP1Subcheck")
  if(WITH_CYCLES)
    # Actual original GPU graph, not the CPU-only Raycast service or full P1.
    if(EXISTS "${BLENDERPP_P1_CAMERA_REFERENCE}" AND EXISTS "${BLENDERPP_P1_BYTE_COLOR_REFERENCE}")
      add_blender_test_allow_error(hybrid_p1_raycast_gpu
        --disable-autoexec --python-exit-code 17
        --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_raycast_gpu.py
        -- --out-root ${TEST_OUT_DIR}/hybrid_p1_raycast_gpu
        --camera-reference "${BLENDERPP_P1_CAMERA_REFERENCE}"
        --byte-color-reference "${BLENDERPP_P1_BYTE_COLOR_REFERENCE}")
      set_tests_properties(hybrid_p1_raycast_gpu PROPERTIES LABELS "GPU;HybridP1Subcheck")
    endif()
    if(EXISTS "${BLENDERPP_P1_CAMERA_REFERENCE}" AND EXISTS "${BLENDERPP_P1_SOURCE_VIEW_REFERENCE}" AND
       EXISTS "${BLENDERPP_P1_SOURCE_CAMERA_SEQUENCE}" AND EXISTS "${BLENDERPP_P1_SOURCE_VISIBLE_CAMERA_SEQUENCE}" AND
       EXISTS "${BLENDERPP_P1_SOURCE_SEQUENCE_REFERENCE}" AND EXISTS "${BLENDERPP_P1_SOURCE_RAW_REFERENCE}" AND
       EXISTS "${BLENDERPP_P1_SOURCE_GEOMETRY_REFERENCE}")
      add_blender_test_allow_error(hybrid_p1_source_view
        --disable-autoexec --python-exit-code 17
        --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_source_view.py
        -- --out-root ${TEST_OUT_DIR}/hybrid_p1_source_view
        --camera-reference "${BLENDERPP_P1_CAMERA_REFERENCE}"
        --source-reference "${BLENDERPP_P1_SOURCE_VIEW_REFERENCE}"
        --camera-sequence "${BLENDERPP_P1_SOURCE_CAMERA_SEQUENCE}"
        --visible-camera-sequence "${BLENDERPP_P1_SOURCE_VISIBLE_CAMERA_SEQUENCE}"
        --source-sequence-reference "${BLENDERPP_P1_SOURCE_SEQUENCE_REFERENCE}"
        --source-raw-reference "${BLENDERPP_P1_SOURCE_RAW_REFERENCE}"
        --source-geometry-reference "${BLENDERPP_P1_SOURCE_GEOMETRY_REFERENCE}")
      set_tests_properties(hybrid_p1_source_view PROPERTIES LABELS "GPU;HybridP1Subcheck")
      add_blender_test_allow_error(hybrid_p1_source_cycles_view
        --disable-autoexec --python-exit-code 17
        --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_source_cycles_view.py
        -- --out-root ${TEST_OUT_DIR}/hybrid_p1_source_cycles_view
        --camera-reference "${BLENDERPP_P1_CAMERA_REFERENCE}"
        --geometry-reference "${BLENDERPP_P1_SOURCE_GEOMETRY_REFERENCE}")
      set_tests_properties(hybrid_p1_source_cycles_view PROPERTIES LABELS "GPU;HybridP1Subcheck")
      foreach(identity_mode controlled natural)
        add_blender_test_allow_error(hybrid_p1_source_identity_${identity_mode}
          --disable-autoexec --python-exit-code 17
          --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_source_identity.py
          -- --out-root ${TEST_OUT_DIR}/hybrid_p1_source_identity_${identity_mode}
          --mode ${identity_mode})
        set_tests_properties(hybrid_p1_source_identity_${identity_mode} PROPERTIES LABELS "GPU;HybridP1Subcheck")
      endforeach()
    endif()
    # Native EV/CY slot exclusion and complete directional bounds, not full P1.
    foreach(slot_test native_ev_slot_resources native_cy_shadow_bounds)
      add_blender_test_allow_error(hybrid_p1_${slot_test}
        --disable-autoexec --python-exit-code 17
        --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_${slot_test}.py
        -- --out-root ${TEST_OUT_DIR}/hybrid_p1_${slot_test})
      set_tests_properties(hybrid_p1_${slot_test} PROPERTIES LABELS "GPU;HybridP1Subcheck")
    endforeach()
    add_blender_test_allow_error(hybrid_p1_source_index_boundaries
      --disable-autoexec --python-exit-code 17
      --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_source_index_boundaries.py
      -- --out-root ${TEST_OUT_DIR}/hybrid_p1_source_index_boundaries)
    set_tests_properties(hybrid_p1_source_index_boundaries PROPERTIES LABELS "GPU;HybridP1Subcheck")
    add_blender_test_allow_error(hybrid_p1_source_hit_identity
      --disable-autoexec --python-exit-code 17
      --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_source_hit_identity.py
      -- --out-root ${TEST_OUT_DIR}/hybrid_p1_source_hit_identity)
    set_tests_properties(hybrid_p1_source_hit_identity PROPERTIES LABELS "GPU;HybridP1Subcheck")
    add_blender_test_allow_error(hybrid_p1_source_primitives
      --disable-autoexec --python-exit-code 17
      --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_source_primitives.py
      -- --out-root ${TEST_OUT_DIR}/hybrid_p1_source_primitives)
    set_tests_properties(hybrid_p1_source_primitives PROPERTIES LABELS "GPU;HybridP1Subcheck")
    add_blender_test_allow_error(hybrid_p1_raycast_lighting
      --disable-autoexec --python-exit-code 17
      --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_raycast_lighting.py
      -- --out-root ${TEST_OUT_DIR}/hybrid_p1_raycast_lighting)
    set_tests_properties(hybrid_p1_raycast_lighting PROPERTIES LABELS "GPU;HybridP1Subcheck")
    add_blender_test_allow_error(hybrid_p1_native_node_semantics
      --disable-autoexec --python-exit-code 17
      --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_native_node_semantics.py
      -- --out-root ${TEST_OUT_DIR}/hybrid_p1_native_node_semantics)
    set_tests_properties(hybrid_p1_native_node_semantics PROPERTIES LABELS "GPU;HybridP1Subcheck")
    add_blender_test_allow_error(hybrid_p1_surface_segments
      --disable-autoexec --python-exit-code 17
      --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_surface_segments.py
      -- --out-root ${TEST_OUT_DIR}/hybrid_p1_surface_segments)
    set_tests_properties(hybrid_p1_surface_segments PROPERTIES LABELS "GPU;HybridP1Subcheck")
    add_blender_test_allow_error(hybrid_p1_native_paths
      --disable-autoexec --python-exit-code 17
      --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_native_paths.py
      -- --out-root ${TEST_OUT_DIR}/hybrid_p1_native_paths
      --camera-reference "${BLENDERPP_P1_CAMERA_REFERENCE}")
    set_tests_properties(hybrid_p1_native_paths PROPERTIES LABELS "GPU;HybridP1Subcheck")
    add_blender_test_allow_error(hybrid_p1_native_shadows
      --disable-autoexec --python-exit-code 17
      --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_native_shadows.py
      -- --out-root ${TEST_OUT_DIR}/hybrid_p1_native_shadows
      --references "${BLENDERPP_P1_SHADOW_REFERENCES}")
    set_tests_properties(hybrid_p1_native_shadows PROPERTIES LABELS "GPU;HybridP1Subcheck")
    add_blender_test_allow_error(hybrid_p1_joint_shadows
      --disable-autoexec --python-exit-code 17
      --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_joint_shadows.py
      -- --out-root ${TEST_OUT_DIR}/hybrid_p1_joint_shadows)
    set_tests_properties(hybrid_p1_joint_shadows PROPERTIES LABELS "GPU;HybridP1Subcheck")
    add_blender_test_allow_error(hybrid_p1_waiting_geometry
      --disable-autoexec --python-exit-code 17
      --python ${CMAKE_CURRENT_LIST_DIR}/hybrid_p1_waiting_geometry.py
      -- --out-root ${TEST_OUT_DIR}/hybrid_p1_waiting_geometry)
    set_tests_properties(hybrid_p1_waiting_geometry PROPERTIES LABELS "GPU;HybridP1Subcheck")
  endif()
endif()

# test running operators doesn't segfault under various conditions
if(WITH_TESTS_EXPERIMENTAL)
  add_blender_test(
    script_run_operators
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_run_operators.py
  )
endif()

# ------------------------------------------------------------------------------
# PY API TESTS
# ------------------------------------------------------------------------------

add_blender_test(
  script_pyapi_bpy_app
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_bpy_app.py
)

if(WITH_ALLOY_UPDATER)
  add_blender_test_allow_error(
    script_alloy_updater
    --offline-mode
    --python ${CMAKE_CURRENT_LIST_DIR}/alloy_updater.py
  )
endif()

if(WITH_ALLOY_STUDIO)
  add_blender_test(
    script_alloy_studio_host
    --python ${CMAKE_CURRENT_LIST_DIR}/alloy_studio_host.py
  )
  add_blender_test(
    script_alloy_deform
    --python ${CMAKE_CURRENT_LIST_DIR}/alloy_deform.py
  )
  add_blender_test(
    script_alloy_bridge
    --python ${CMAKE_CURRENT_LIST_DIR}/alloy_bridge.py
  )
  add_blender_test(
    script_alloy_paint
    --python ${CMAKE_CURRENT_LIST_DIR}/alloy_paint.py
  )
  add_blender_test(
    script_alloy_material
    --python ${CMAKE_CURRENT_LIST_DIR}/alloy_material.py
  )
  add_blender_test(
    script_alloy_font
    --python ${CMAKE_CURRENT_LIST_DIR}/alloy_font.py
  )
  add_blender_test(
    script_alloy_vse
    --python ${CMAKE_CURRENT_LIST_DIR}/alloy_vse.py
  )
  add_blender_test(
    script_alloy_audio
    --python ${CMAKE_CURRENT_LIST_DIR}/alloy_audio.py
  )
  add_blender_test(
    script_alloy_manga_compositor
    --python ${CMAKE_CURRENT_LIST_DIR}/alloy_manga_compositor.py
  )
endif()

if(WITH_GPU_BACKEND_TESTS)
  if(WITH_OPENGL_BACKEND)
    add_blender_test(
      script_pyapi_gpu_opengl
      --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_gpu.py
      --gpu-backend opengl
    )
  endif()

  if(WITH_METAL_BACKEND)
    add_blender_test(
      script_pyapi_gpu_metal
      --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_gpu.py
      --gpu-backend metal
    )
  endif()

  if(WITH_VULKAN_BACKEND)
    add_blender_test(
      script_pyapi_gpu_vulkan
      --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_gpu.py
      --gpu-backend vulkan
    )
  endif()
endif()

add_blender_test(
  script_pyapi_bpy_app_tempdir
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_bpy_app_tempdir.py
)

add_blender_test(
  script_pyapi_bpy_path
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_bpy_path.py
)

add_blender_test(
  script_pyapi_bpy_utils_units
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_bpy_utils_units.py
)

add_blender_test(
  script_pyapi_mathutils
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_mathutils.py
)

add_blender_test(
  script_pyapi_bpy_driver_secure_eval
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_bpy_driver_secure_eval.py
)

add_blender_test(
  script_pyapi_idprop
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_idprop.py
)

add_blender_test(
  script_pyapi_idprop_datablock
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_idprop_datablock.py
)

add_blender_test(
  script_pyapi_prop
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_prop.py
)

add_blender_test(
  script_pyapi_prop_array
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_prop_array.py
)

add_blender_test(
  script_pyapi_text
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_text.py
)

add_blender_test(
  script_pyapi_bmesh
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_bmesh.py
)

add_blender_test(
  imbuf_py_api
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_imbuf_py_api.py
)

add_blender_test(
  operator_function_py_api
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_operator_function_py_api.py
)

add_blender_test(
  operator_wrap_py_api
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_operator_wrap_py_api.py
)

add_blender_test(
  script_pyapi_grease_pencil
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_grease_pencil.py
)

add_blender_test(
  script_pyapi_annotations
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_annotations.py
)

add_blender_test(
  script_pyapi_blf_buffer
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_blf.py
  --
  --mode=BUFFER
)

# TODO: investigate if this can be supported, as the GPU can be used for rendering.
# Requires `gpu.init()`, not available for the build-bots for the default environment.
if(FALSE)
  add_blender_test(
    script_pyapi_blf_gpu
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_blf.py
    --
    --mode=GPU
  )
endif()

add_blender_test(
  script_pyapi_blf_vfont
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_blf.py
  --
  --mode=VFONT
  # Use Workbench render instead of simple GPU rasterization.
  # Most build-bots systems fail with `gpu.init()` otherwise this could be avoided.
  # Ideally it could be removed eventually as it's slower.
  --use-vfont-render
)


# Build RST documentation & PYI stubs (without building the full HTML docs).
# See the `bl_pyapi_doc_gen.py` doc-string for details.
add_blender_test(
  script_pyapi_doc_gen
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_pyapi_doc_gen.py --
)

# ------------------------------------------------------------------------------
# DATA MANAGEMENT TESTS
# ------------------------------------------------------------------------------

add_blender_test(
  id_management
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_id_management.py
)

add_blender_test(
  bl_rna_paths
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_rna_paths.py
)

add_blender_test(
  bl_rna_accessors
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_rna_accessors.py
)

# ------------------------------------------------------------------------------
# BLEND IO & LINKING
# ------------------------------------------------------------------------------

add_blender_test(
  blendfile_io
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_blendfile_io.py --
  --output-dir ${TEST_OUT_DIR}/blendfile_io/
)

add_blender_test(
  blendfile_autosave
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_blendfile_autosave.py --
  --src-test-dir ${TEST_SRC_DIR}/io_tests/blend_autosave/
  --output-dir ${TEST_OUT_DIR}/blendfile_autosave/
)

# This test can be extremely long, especially in debug builds.
# Generate BLENDFILE_VERSIONING_SPLIT_RANGE instances of the test,
# each processing their own subset of the whole set of blendfiles.
if(TEST_SRC_DIR_EXISTS)
  set(BLENDFILE_VERSIONING_SPLIT_RANGE 128)
  math(EXPR BLENDFILE_VERSIONING_SPLIT_RANGE_CMAKE "${BLENDFILE_VERSIONING_SPLIT_RANGE} - 1")
  foreach(idx RANGE ${BLENDFILE_VERSIONING_SPLIT_RANGE_CMAKE})
    add_blender_test(
      "blendfile_versioning_${idx}_over_${BLENDFILE_VERSIONING_SPLIT_RANGE}"
      --log "*blendfile*"
      --debug-memory
      --debug
      --python ${CMAKE_CURRENT_LIST_DIR}/bl_blendfile_versioning.py --
      --src-test-dir ${TEST_SRC_DIR}/
      --output-dir ${TEST_OUT_DIR}/blendfile_io/
      --slice-range ${BLENDFILE_VERSIONING_SPLIT_RANGE}
      --slice-index ${idx}
    )
  endforeach()

  add_blender_test(
    blendfile_liblink
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_blendfile_liblink.py --
    --src-test-dir ${TEST_SRC_DIR}/
    --output-dir ${TEST_OUT_DIR}/blendfile_io/
  )

  add_blender_test(
    blendfile_relationships
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_blendfile_relationships.py --
    --src-test-dir ${TEST_SRC_DIR}/
    --output-dir ${TEST_OUT_DIR}/blendfile_io/
  )

  add_blender_test(
    blendfile_library_overrides
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_blendfile_library_overrides.py --
    --output-dir ${TEST_OUT_DIR}/blendfile_io/
    --test-dir "${TEST_SRC_DIR}/libraries_and_linking"
  )

  add_blender_test(
    blendfile_header
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_blendfile_header.py --
    --testdir "${TEST_SRC_DIR}/io_tests/blend_parsing"
  )
endif()

# ------------------------------------------------------------------------------
# GLOBAL UNDO TESTS
# ------------------------------------------------------------------------------

add_blender_test(
  global_undo
  --log "*undo*"
  --log-level debug
  --debug-memory
  --debug
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_global_undo.py --
  --src-test-dir ${TEST_SRC_DIR}/
  --output-dir ${TEST_OUT_DIR}/global_undo/
)

# ------------------------------------------------------------------------------
# MODELING TESTS
# ------------------------------------------------------------------------------

if(TEST_SRC_DIR_EXISTS)
  add_blender_test(
    bmesh_bevel
    ${TEST_SRC_DIR}/modeling/bevel_regression.blend
    --python ${TEST_PYTHON_DIR}/bevel_operator.py
    --
    --run-all-tests
  )

  add_blender_test(
    bmesh_boolean
    ${TEST_SRC_DIR}/modeling/bool_regression.blend
    --python ${TEST_PYTHON_DIR}/boolean_operator.py
    --
    --run-all-tests
  )

  add_blender_test(
    bmesh_split_faces
    ${TEST_SRC_DIR}/modeling/split_faces_test.blend
    --python-text run_tests
  )

  add_blender_test(
    curve_to_mesh
    ${TEST_SRC_DIR}/modeling/curve_to_mesh.blend
    --python ${TEST_PYTHON_DIR}/curve_to_mesh.py
    --
    --run-all-tests
  )

  add_blender_test(
    curves_extrude
    ${TEST_SRC_DIR}/modeling/curves_extrude.blend
    --python ${TEST_PYTHON_DIR}/curves_extrude.py
    --
    --run-all-tests
  )

  add_blender_test(
    mesh_join
    --python ${TEST_PYTHON_DIR}/mesh_join.py
  )

  add_blender_test_allow_error(
    mesh_validate
    --python ${TEST_PYTHON_DIR}/mesh_validate.py
    --
    --testdir "${TEST_SRC_DIR}"
  )

  add_blender_test(
    object_edit
    --python ${TEST_PYTHON_DIR}/object_edit.py
  )

  add_blender_test(
    object_conversion
    ${TEST_SRC_DIR}/modeling/object_conversion.blend
    --python ${TEST_PYTHON_DIR}/object_conversion.py
    --
    --run-all-tests
  )

  add_blender_test(
    object_api
    --python ${TEST_PYTHON_DIR}/bl_object.py
  )

  add_blender_test(
    node_tools
    --python ${TEST_PYTHON_DIR}/bl_node_tool.py
  )
endif()

add_blender_test(
  geometry_attributes
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_geometry_attributes.py
)

add_blender_test(
  geo_node_file_reporting
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_geo_node_file_reporting.py
  --
  --testdir "${TEST_SRC_DIR}"
)

# ------------------------------------------------------------------------------
# MODIFIERS TESTS
# ------------------------------------------------------------------------------

if(TEST_SRC_DIR_EXISTS)
  add_blender_test(
    object_modifier_array
    ${TEST_SRC_DIR}/modifier_stack/array_test.blend
    --python-text run_tests.py
  )

  add_blender_test(
    modifiers
    ${TEST_SRC_DIR}/modeling/modifiers/modifiers.blend
    --python ${TEST_PYTHON_DIR}/modeling/modifiers/modifiers.py
  )

  add_blender_test(
    modifiers_multires
    ${TEST_SRC_DIR}/modeling/modifiers/multires_modifier.blend
    --python ${TEST_PYTHON_DIR}/modeling/modifiers/multires_modifier.py
  )

  add_blender_test(
    modifiers_armature
    ${TEST_SRC_DIR}/modeling/modifiers/armature_modifier.blend
    --python ${TEST_PYTHON_DIR}/modeling/modifiers/armature_modifier.py
  )

  add_blender_test(
    physics_cloth
    ${TEST_SRC_DIR}/physics/cloth_test.blend
    --python ${TEST_PYTHON_DIR}/physics_cloth.py
    --
    --run-all-tests
  )

  add_blender_test(
    physics_softbody
    ${TEST_SRC_DIR}/physics/softbody_test.blend
    --python ${TEST_PYTHON_DIR}/physics_softbody.py
    --
    --run-all-tests
  )

  add_blender_test(
    physics_dynamic_paint
    ${TEST_SRC_DIR}/physics/dynamic_paint_test.blend
    --python ${TEST_PYTHON_DIR}/physics_dynamic_paint.py
    --
    --run-all-tests
  )

  add_blender_test(
    deform_modifiers
    ${TEST_SRC_DIR}/modeling/deform_modifiers.blend
    --python ${TEST_PYTHON_DIR}/deform_modifiers.py
    --
    --run-all-tests
  )

  if(WITH_MOD_OCEANSIM)
    add_blender_test(
      physics_ocean
      ${TEST_SRC_DIR}/physics/ocean_test.blend
      --python ${TEST_PYTHON_DIR}/physics_ocean.py
      --
      --run-all-tests
    )
  endif()

  add_blender_test(
    physics_particle_system
    ${TEST_SRC_DIR}/physics/physics_particle_test.blend
    --python ${TEST_PYTHON_DIR}/physics_particle_system.py
    --
    --run-all-tests
  )

  add_blender_test(
    physics_particle_instance
    ${TEST_SRC_DIR}/physics/physics_particle_instance.blend
    --python ${TEST_PYTHON_DIR}/physics_particle_instance.py
    --
    --run-all-tests
  )

  add_blender_test(
    constraints
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_constraints.py
    --
    --testdir "${TEST_SRC_DIR}/constraints"
  )
endif()

# ------------------------------------------------------------------------------
# OPERATORS TESTS
# ------------------------------------------------------------------------------

if(TEST_SRC_DIR_EXISTS)
  add_blender_test(
    operators
    ${TEST_SRC_DIR}/modeling/operators.blend
    --python ${TEST_PYTHON_DIR}/operators.py
    --
    --run-all-tests
  )
endif()

# ------------------------------------------------------------------------------
# ANIMATION TESTS
# ------------------------------------------------------------------------------

add_blender_test(
  bl_animation_armature
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_animation_armature.py
  --
  --testdir "${TEST_SRC_DIR}/animation"
)

add_blender_test(
  bl_animation_bake
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_animation_bake.py
)

add_blender_test(
  bl_animation_rename
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_animation_rename.py
)

add_blender_test(
  bl_animation_nla_strip
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_animation_nla_strip.py
)

add_blender_test(
  bl_animation_pose_slide
  --python ${CMAKE_CURRENT_LIST_DIR}/bl_animation_pose_slide.py
)

if(TEST_SRC_DIR_EXISTS)
  add_blender_test(
    bl_animation_drivers
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_animation_drivers.py
    --
    --testdir "${TEST_SRC_DIR}/animation"
  )

  add_blender_test(
    bl_animation_shapekey
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_animation_shapekey.py
    --
    --testdir "${TEST_SRC_DIR}/animation"
  )

  add_blender_test(
    bl_animation_fcurves
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_animation_fcurves.py
    --
    --testdir "${TEST_SRC_DIR}/animation"
  )

  add_blender_test(
    bl_animation_action
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_animation_action.py
    --
    --testdir "${TEST_SRC_DIR}/animation"
    --output-dir "${TEST_OUT_DIR}/bl_animation_action"
  )

  add_blender_test(
    bl_animation_keyframing
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_animation_keyframing.py
    --
    --testdir "${TEST_SRC_DIR}/animation"
  )

  add_blender_test(
    bl_animation_motion_path
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_animation_motion_path.py
    --
    --testdir "${TEST_SRC_DIR}/animation"
  )

  add_blender_test(
    bl_pose_assets
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_pose_assets.py
    --
    --testdir "${TEST_SRC_DIR}/animation"
  )

  add_blender_test(
    bl_rigging_symmetrize
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_rigging_symmetrize.py
    --
    --testdir "${TEST_SRC_DIR}/animation"
  )

  add_blender_test(
    vertex_group_painting
    --python ${CMAKE_CURRENT_LIST_DIR}/vertex_group_painting.py
    --
    --testdir "${TEST_SRC_DIR}/animation"
  )
endif()

# ------------------------------------------------------------------------------
# BRUSH TESTS
add_blender_test(
  bl_brush
  --python ${CMAKE_CURRENT_LIST_DIR}/sculpt_paint/brush_asset_test.py
)

# ------------------------------------------------------------------------------
# NODE GROUP TESTS
# ------------------------------------------------------------------------------

if(TEST_SRC_DIR_EXISTS)
  add_blender_test(
    bl_node_structure_type_inference
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_node_structure_type_inference.py
    --
    --testdir "${TEST_SRC_DIR}/node_group"
  )

  add_blender_test(
    bl_node_socket_usage_inference
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_node_socket_usage_inference.py
    --
    --testdir "${TEST_SRC_DIR}/node_group"
  )

  add_blender_test(
    bl_node_group_compat
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_node_group_compat.py
    --
    --testdir "${TEST_SRC_DIR}/node_group"
  )

  add_blender_test(
    bl_node_group_interface
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_node_group_interface.py
    --
    --testdir "${TEST_SRC_DIR}/node_group"
  )

  add_blender_test(
    bl_node_copy_operators
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_node_copy_operators.py
    --
    --testdir "${TEST_SRC_DIR}/node_group"
  )

  add_blender_test(
    bl_node_link_drag
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_node_link_drag.py
    --
    --testdir "${TEST_SRC_DIR}/node_group"
  )
endif()

# ------------------------------------------------------------------------------
# SVG TESTS
# ------------------------------------------------------------------------------

if(TEST_SRC_DIR_EXISTS)
  set(_svg_render_tests complex path)

  foreach(render_test ${_svg_render_tests})
    add_render_test(
      io_curve_svg_${render_test}
      ${CMAKE_CURRENT_LIST_DIR}/bl_io_curve_svg_test.py
      --testdir "${TEST_SRC_DIR}/io_tests/svg/${render_test}"
      --outdir "${TEST_OUT_DIR}/io_curve_svg"
    )
  endforeach()

  unset(_svg_render_tests)
endif()

# ------------------------------------------------------------------------------
# RENDER TESTS
# ------------------------------------------------------------------------------

if((WITH_CYCLES OR WITH_GPU_RENDER_TESTS) AND TEST_SRC_DIR_EXISTS)
  set(render_tests
    attributes
    camera
    colorspace
    bsdf
    gsplat
    hair
    image_colorspace
    image_data_types
    image_mapping
    image_mipmap
    image_texture_limit
    integrator
    light
    light_group
    light_linking
    lightprobe
    mesh
    node_inlining
    pointcloud
    principled_bsdf
    raycast
    shader
    shadow
    shadow_catcher
    sss
    texture
    transparency
  )

  set(workbench_tests
    workbench
    camera
    colorspace
    hair
    image_colorspace
    image_data_types
    image_mapping
    image_texture_limit
    mesh
    pointcloud
    texture
  )

  if(WITH_OPENSUBDIV)
    list(APPEND render_tests displacement)
  endif()

  if(WITH_FREESTYLE)
    list(APPEND render_tests render_layer)
    list(APPEND workbench_tests render_layer)
  endif()

  if(WITH_MOD_FLUID)
    list(APPEND render_tests motion_blur reports volume)
    list(APPEND workbench_tests volume)
  endif()

  if(WITH_OPENVDB AND WITH_MOD_FLUID)
    # Some tests in the OpenVDB folder make use of fluid simulations to generate smoke
    list(APPEND render_tests openvdb)
    list(APPEND workbench_tests openvdb)
    # Some tests in the instancing folder make use of OpenVDB volumes
    list(APPEND render_tests instancing)
    list(APPEND workbench_tests instancing)
  endif()

  if(WITH_OPENIMAGEDENOISE)
    list(APPEND render_tests denoise denoise_animation)
  endif()

  # Disabled until new OpenPGL version with deterministic results.
  # if(WITH_CYCLES_PATH_GUIDING)
  #   list(APPEND render_tests guiding)
  # endif()

  if(WITH_GPU_RENDER_TESTS)
    list(APPEND render_tests grease_pencil)
    list(APPEND workbench_tests grease_pencil)
  endif()

  set(gpu_render_tests ${render_tests})
  # Remove cycles specific tests.
  list(FILTER gpu_render_tests EXCLUDE REGEX light_group|shadow_catcher|denoise|guiding|reports)

  # Add EEVEE specific tests.
  set(eevee_tests ${gpu_render_tests};lighting_nodes)

  list(SORT render_tests)
  list(SORT gpu_render_tests)
  list(SORT eevee_tests)
  list(SORT workbench_tests)

  # Cycles
  if(WITH_CYCLES)
    set(_cycles_all_test_devices CPU CUDA OPTIX HIP HIP-RT METAL METAL-RT ONEAPI ONEAPI-RT)
    set(_cycles_osl_test_devices CPU OPTIX)
    foreach(_cycles_device ${CYCLES_TEST_DEVICES})
      if(NOT ${_cycles_device} IN_LIST _cycles_all_test_devices)
        message(FATAL_ERROR "Unknown Cycles test device ${_cycles_device}."
            "Supported devices are: ${_cycles_all_test_devices}")
      endif()
      string(TOLOWER "${_cycles_device}" _cycles_device_lower)
      set(_cycles_render_tests bake;bake_raytrace;${render_tests};osl;updates)

      set(_cycles_osl_test_type none)
      if(WITH_CYCLES_OSL)
        # If the render device is CPU, or a GPU WITH_CYCLES_TEST_OSL enabled,
        # then enable the limited OSL tests (Tests OSL camera with OSL shading turned off).
        # This specific configuration is chosen to avoid long test times on the GPU due to
        # OSL JIT compilation, unless the developer explicitly enables OSL tests.
        if(("${_cycles_device_lower}" STREQUAL "cpu") OR (WITH_CYCLES_TEST_OSL AND ${_cycles_device} IN_LIST _cycles_osl_test_devices))
          set(_cycles_osl_test_type limited)
        endif()
      endif()

      foreach(render_test ${_cycles_render_tests})
        set(_cycles_test_name "cycles_${render_test}_${_cycles_device_lower}")
        if(NOT(WITH_CYCLES_TEST_OSL AND WITH_CYCLES_OSL AND ("${render_test}" STREQUAL "osl")))
          # Only run OSL specific tests during this phase if WITH_CYCLES_TEST_OSL isn't enabled
          add_render_test(
            ${_cycles_test_name}
            ${CMAKE_CURRENT_LIST_DIR}/cycles_render_tests.py
            --testdir "${TEST_SRC_DIR}/render/${render_test}"
            --outdir "${TEST_OUT_DIR}/cycles"
            --device ${_cycles_device}
            --osl "${_cycles_osl_test_type}"
          )
          if(NOT ("${_cycles_device_lower}" STREQUAL "cpu"))
            set_tests_properties(${_cycles_test_name} PROPERTIES RUN_SERIAL TRUE)
          endif()
        endif()

        # OSL variations of every test if WITH_CYCLES_TEST_OSL is set.
        if(WITH_CYCLES_TEST_OSL AND NOT "${_cycles_osl_test_type}" STREQUAL "none")
          add_render_test(
            ${_cycles_test_name}_osl
            ${CMAKE_CURRENT_LIST_DIR}/cycles_render_tests.py
            --testdir "${TEST_SRC_DIR}/render/${render_test}"
            --outdir "${TEST_OUT_DIR}/cycles_osl"
            --device ${_cycles_device}
            --osl "all"
          )
          if(NOT ("${_cycles_device_lower}" STREQUAL "cpu"))
            set_tests_properties(${_cycles_test_name}_osl PROPERTIES RUN_SERIAL TRUE)
          endif()
        endif()

        unset(_cycles_test_name)
      endforeach()
      unset(_cycles_osl_test_type)
    endforeach()
    unset(_cycles_osl_test_devices)
    unset(_cycles_all_test_devices)
  endif()

  if(WITH_GPU_RENDER_TESTS)
    function(add_gpu_render_tests name script render_tests)
      if(WITH_OPENGL_BACKEND)
        foreach(render_test ${render_tests})
          add_render_test(
            ${name}_opengl_${render_test}
            ${CMAKE_CURRENT_LIST_DIR}/${script}
            --testdir "${TEST_SRC_DIR}/render/${render_test}"
            --outdir "${TEST_OUT_DIR}/${name}_opengl"
            --gpu-backend opengl
            ${ARGN}
          )
        endforeach()
      endif()

      if(WITH_METAL_BACKEND)
        foreach(render_test ${render_tests})
          add_render_test(
            ${name}_metal_${render_test}
            ${CMAKE_CURRENT_LIST_DIR}/${script}
            --testdir "${TEST_SRC_DIR}/render/${render_test}"
            --outdir "${TEST_OUT_DIR}/${name}_metal"
            --gpu-backend metal
            ${ARGN}
          )
        endforeach()
      endif()

      if(WITH_VULKAN_BACKEND
          AND (NOT (name STREQUAL "storm_hydra" OR name STREQUAL "storm_usd") OR WITH_STORM_TESTS_VULKAN))
        foreach(render_test ${render_tests})
          add_render_test(
            ${name}_vulkan_${render_test}
            ${CMAKE_CURRENT_LIST_DIR}/${script}
            --testdir "${TEST_SRC_DIR}/render/${render_test}"
            --outdir "${TEST_OUT_DIR}/${name}_vulkan"
            --gpu-backend vulkan
            ${ARGN}
          )
        endforeach()
      endif()
    endfunction()

    add_gpu_render_tests(eevee "eevee_render_tests.py" "${eevee_tests}")
    add_gpu_render_tests(workbench "workbench_render_tests.py" "${workbench_tests}")
    if(WITH_GPU_RENDER_TESTS_HEADED)
      add_gpu_render_tests(overlay "overlay_render_tests.py" "overlay")
    endif()
    if(WITH_HYDRA)
      add_gpu_render_tests(storm_hydra "storm_render_tests.py" "${gpu_render_tests}" --export_method "HYDRA")
    endif()
    if(WITH_HYDRA)
      add_gpu_render_tests(storm_usd "storm_render_tests.py" "${gpu_render_tests}" --export_method "USD")
    endif()
  endif()
endif()

if(WITH_CYCLES AND WITH_CYCLES_OSL)
  add_blender_test(
    cycles_osl_compile_test
    --python ${CMAKE_CURRENT_LIST_DIR}/cycles_osl_compile_test.py
    --
    --testdir "${TEST_SRC_DIR}/render"
  )
endif()

# ------------------------------------------------------------------------------
# COMPOSITOR TESTS
# ------------------------------------------------------------------------------

if(TEST_SRC_DIR_EXISTS)
  set(compositor_tests
    input
    output
    color
    filter
    texture
    utilities
    vector
    group

    pixel_nodes
    multiple_node_setups
  )

  if(WITH_LIBMV)
    list(APPEND compositor_tests keying mask tracking transform anisotropic_filtering)
  endif()

  foreach(comp_test ${compositor_tests})
    add_render_test(
      compositor_cpu_${comp_test}
      ${CMAKE_CURRENT_LIST_DIR}/compositor_render_tests.py
      --testdir "${TEST_SRC_DIR}/compositor/${comp_test}"
      --outdir "${TEST_OUT_DIR}/compositor_cpu"
    )
  endforeach()

  add_blender_test(
    compositor_cpu_file_output
    --python ${CMAKE_CURRENT_LIST_DIR}/compositor_file_output_tests.py
    --
    --testdir "${TEST_SRC_DIR}/compositor/file_output/"
    --outdir "${TEST_OUT_DIR}/compositor_cpu/file_output"
    --device "CPU"
  )

  add_blender_test(
    compositor_effect_users
    --python ${CMAKE_CURRENT_LIST_DIR}/compositor_effect_users.py
  )
endif()

if(WITH_GPU_COMPOSITOR_TESTS AND TEST_SRC_DIR_EXISTS)
  set(compositor_tests
    input
    output
    color
    filter
    texture
    utilities
    vector
    group

    pixel_nodes
    multiple_node_setups
  )

  if(WITH_LIBMV)
    list(APPEND compositor_tests keying mask tracking transform)
  endif()

  if(WITH_OPENGL_BACKEND)
    foreach(comp_test ${compositor_tests})
      add_render_test(
        compositor_opengl_${comp_test}
        ${CMAKE_CURRENT_LIST_DIR}/compositor_render_tests.py
        --testdir "${TEST_SRC_DIR}/compositor/${comp_test}"
        --outdir "${TEST_OUT_DIR}/compositor_opengl"
        --gpu-backend opengl
      )
    endforeach()
    add_blender_test(
      compositor_opengl_file_output
      --gpu-backend opengl
      --python ${CMAKE_CURRENT_LIST_DIR}/compositor_file_output_tests.py
      --
      --testdir "${TEST_SRC_DIR}/compositor/file_output/"
      --outdir "${TEST_OUT_DIR}/compositor_opengl/file_output"
      --device "GPU"
    )
  endif()
  if(WITH_METAL_BACKEND)
    foreach(comp_test ${compositor_tests})
      add_render_test(
        compositor_metal_${comp_test}
        ${CMAKE_CURRENT_LIST_DIR}/compositor_render_tests.py
        --testdir "${TEST_SRC_DIR}/compositor/${comp_test}"
        --outdir "${TEST_OUT_DIR}/compositor_metal"
        --gpu-backend metal
      )
    endforeach()
    add_blender_test(
      compositor_metal_file_output
      --gpu-backend metal
      --python ${CMAKE_CURRENT_LIST_DIR}/compositor_file_output_tests.py
      --
      --testdir "${TEST_SRC_DIR}/compositor/file_output/"
      --outdir "${TEST_OUT_DIR}/compositor_metal/file_output"
      --device "GPU"
    )
  endif()
  if(WITH_VULKAN_BACKEND AND WITH_GPU_RENDER_TESTS_VULKAN)
    foreach(comp_test ${compositor_tests})
      add_render_test(
        compositor_vulkan_${comp_test}
        ${CMAKE_CURRENT_LIST_DIR}/compositor_render_tests.py
        --testdir "${TEST_SRC_DIR}/compositor/${comp_test}"
        --outdir "${TEST_OUT_DIR}/compositor_vulkan"
        --gpu-backend vulkan
      )
    endforeach()
    add_blender_test(
      compositor_vulkan_file_output
      --gpu-backend vulkan
      --python ${CMAKE_CURRENT_LIST_DIR}/compositor_file_output_tests.py
      --
      --testdir "${TEST_SRC_DIR}/compositor/file_output/"
      --outdir "${TEST_OUT_DIR}/compositor_vulkan/file_output"
      --device "GPU"
    )
  endif()
endif()

add_blender_test(
  compositing_node_group
  --python ${CMAKE_CURRENT_LIST_DIR}/compositing_node_group.py
)

# ------------------------------------------------------------------------------
# GEOMETRY NODE TESTS
# ------------------------------------------------------------------------------

if(TEST_SRC_DIR_EXISTS)
  set(geo_node_tests
    attributes
    closure
    curve_primitives
    curves
    curves/interpolate_curves
    empty_object
    essentials
    foreach_geometry_element_zone
    geometry
    grease_pencil
    import
    instance
    list
    repeat_zone
    mesh_primitives
    mesh
    mesh/bevel
    mesh/extrude
    mesh/split_edges
    mesh/triangulate
    points
    texture
    utilities
    vector
  )

  if(WITH_GMP)
    list(APPEND geo_node_tests mesh/boolean)
  endif()

  if(WITH_OPENVDB)
    list(APPEND geo_node_tests volume)
  endif()

  if(WITH_OPENSUBDIV)
    list(APPEND geo_node_tests mesh/subdivision)
  endif()

  foreach(geo_node_test ${geo_node_tests})
    file(GLOB files "${TEST_SRC_DIR}/modeling/geometry_nodes/${geo_node_test}/*.blend")
    foreach(file ${files})
      get_filename_component(filename ${file} NAME_WE)
      add_blender_test(
        geo_node_${geo_node_test}_${filename}
        ${file}
        --python ${TEST_PYTHON_DIR}/geo_node_test.py
      )
    endforeach()
  endforeach()

  file(GLOB files "${TEST_SRC_DIR}/modeling/geometry_nodes/simulation/*.blend")
  foreach(file ${files})
    get_filename_component(filename ${file} NAME_WE)
    add_blender_test(
      geo_node_simulation_test_${filename}
      ${file}
      --python ${TEST_PYTHON_DIR}/geo_node_sim_test.py
    )
  endforeach()
endif()

# ------------------------------------------------------------------------------
# SCREENSHOT TESTS
# ------------------------------------------------------------------------------

if(WITH_GPU_RENDER_TESTS AND TEST_SRC_DIR_EXISTS)
  set(render_tests
  )

  if(WITH_TESTS_EXPERIMENTAL)
    # The viewport tests are flaky and difficult to keep up to date for use
    # in a CI environment due to constantly changing UI, but may still be helpful
    # for local development.
    #
    # Additionally, they do not currently succeed in an ASAN build. (2025-01-29)
    list(APPEND render_tests viewport)
  endif()

  foreach(render_test ${render_tests})
    add_render_test(
      screenshot_${render_test}
      ${CMAKE_CURRENT_LIST_DIR}/ui_screenshot_tests.py
      --testdir "${TEST_SRC_DIR}/screenshot/${render_test}"
      --outdir "${TEST_OUT_DIR}/screenshot"
    )
  endforeach()
endif()

# ------------------------------------------------------------------------------
# I/O TESTS
# ------------------------------------------------------------------------------

if(WITH_ALEMBIC AND TEST_SRC_DIR_EXISTS)
  find_package_wrapper(Alembic)
  if(NOT ALEMBIC_FOUND)
    message(FATAL_ERROR "Alembic is enabled but cannot be found")
  endif()
  get_filename_component(real_include_dir ${ALEMBIC_INCLUDE_DIR} REALPATH)
  get_filename_component(ALEMBIC_ROOT_DIR ${real_include_dir} DIRECTORY)

  add_python_test(
    io_alembic_export_tests
    ${CMAKE_CURRENT_LIST_DIR}/alembic_export_tests.py
    --blender "${TEST_BLENDER_EXE}"
    --testdir "${TEST_SRC_DIR}/alembic"
    --alembic-root "${ALEMBIC_ROOT_DIR}"
  )

  add_blender_test(
    script_alembic_io
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_alembic_io_test.py
    --
    --testdir "${TEST_SRC_DIR}/alembic"
    --outdir "${TEST_OUT_DIR}/io_alembic"
  )
endif()

if(WITH_USD AND TEST_SRC_DIR_EXISTS)
  add_blender_test(
    io_usd_export
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_usd_export_test.py
    --
    --testdir "${TEST_SRC_DIR}/usd"
  )
  add_blender_test(
    io_usd_import
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_usd_import_test.py
    --
    --testdir "${TEST_SRC_DIR}/usd"
    --outdir "${TEST_OUT_DIR}/io_usd"
  )
endif()

if(TEST_SRC_DIR_EXISTS)
  add_blender_test_allow_error(
    io_fbx_import
    --python ${CMAKE_CURRENT_LIST_DIR}/io_fbx_import_test.py
    --
    --testdir "${TEST_SRC_DIR}/io_tests/fbx"
    --outdir "${TEST_OUT_DIR}/io_fbx"
  )
endif()

if(TEST_SRC_DIR_EXISTS)
  add_blender_test_allow_error(
    io_gltf_import
    --python ${CMAKE_CURRENT_LIST_DIR}/io_gltf_import_test.py
    --
    --testdir "${TEST_SRC_DIR}/io_tests/gltf/import"
    --outdir "${TEST_OUT_DIR}/io_gltf_import"
  )
endif()

if(TEST_SRC_DIR_EXISTS)
  add_blender_test_allow_error(
    io_gltf_roundtrip
    --python ${CMAKE_CURRENT_LIST_DIR}/io_gltf_roundtrip_test.py
    --
    --testdir "${TEST_SRC_DIR}/io_tests/gltf/roundtrip"
    --outdir "${TEST_OUT_DIR}/io_gltf_roundtrip"
  )
endif()

if(TEST_SRC_DIR_EXISTS)
  add_blender_test_allow_error(
    io_gltf_export
    --python ${CMAKE_CURRENT_LIST_DIR}/io_gltf_export_test.py
    --
    --testdir "${TEST_SRC_DIR}/io_tests/gltf/export"
    --outdir "${TEST_OUT_DIR}/io_gltf_export"
  )
endif()

if(WITH_IO_WAVEFRONT_OBJ AND TEST_SRC_DIR_EXISTS)
  add_blender_test_allow_error(
    io_obj_import
    --python ${CMAKE_CURRENT_LIST_DIR}/io_obj_import_test.py
    --
    --testdir "${TEST_SRC_DIR}/io_tests/obj"
    --outdir "${TEST_OUT_DIR}/io_obj"
  )
endif()

if(WITH_IO_PLY AND TEST_SRC_DIR_EXISTS)
  add_blender_test_allow_error(
    io_ply_import
    --python ${CMAKE_CURRENT_LIST_DIR}/io_ply_import_test.py
    --
    --testdir "${TEST_SRC_DIR}/io_tests/ply"
    --outdir "${TEST_OUT_DIR}/io_ply"
  )
endif()

if(WITH_IO_SPZ)
  add_blender_test_allow_error(
    io_spz_pointcloud_import
    --python ${CMAKE_CURRENT_LIST_DIR}/io_spz_import_test.py
  )
endif()

if(WITH_IO_STL AND TEST_SRC_DIR_EXISTS)
  add_blender_test_allow_error(
    io_stl_import
    --python ${CMAKE_CURRENT_LIST_DIR}/io_stl_import_test.py
    --
    --testdir "${TEST_SRC_DIR}/io_tests/stl"
    --outdir "${TEST_OUT_DIR}/io_stl"
  )
endif()

if(WITH_CODEC_FFMPEG AND TEST_SRC_DIR_EXISTS)
  add_python_test(
    ffmpeg
    ${CMAKE_CURRENT_LIST_DIR}/ffmpeg_tests.py
    --blender "${TEST_BLENDER_EXE}"
    --testdir "${TEST_SRC_DIR}/ffmpeg"
  )
endif()

if(TEST_SRC_DIR_EXISTS AND TEST_OPENIMAGEIO_TOOL_EXISTS)
  set(OPTIONAL_FORMATS "")
  if(WITH_IMAGE_CINEON)
    set(OPTIONAL_FORMATS "${OPTIONAL_FORMATS} CINEON")
  endif()
  if(WITH_IMAGE_OPENJPEG)
    set(OPTIONAL_FORMATS "${OPTIONAL_FORMATS} OPENJPEG")
  endif()
  if(WITH_IMAGE_WEBP)
    set(OPTIONAL_FORMATS "${OPTIONAL_FORMATS} WEBP")
  endif()

  add_blender_test(
    imbuf_save
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_imbuf_save.py
    --
    -test_dir "${TEST_SRC_DIR}/imbuf_io"
    -output_dir "${TEST_OUT_DIR}/imbuf_io/save"
    -oiiotool "${OPENIMAGEIO_TOOL}"
    -optional_formats "${OPTIONAL_FORMATS}"
  )

  add_blender_test_allow_error(
    imbuf_load
    --python ${CMAKE_CURRENT_LIST_DIR}/bl_imbuf_load.py
    --
    -test_dir "${TEST_SRC_DIR}/imbuf_io"
    -output_dir "${TEST_OUT_DIR}/imbuf_io/load"
    -oiiotool "${OPENIMAGEIO_TOOL}"
    -optional_formats "${OPTIONAL_FORMATS}"
  )
endif()

# ------------------------------------------------------------------------------
# SEQUENCER RENDER TESTS
# ------------------------------------------------------------------------------

if(TEST_SRC_DIR_EXISTS)
  set(render_tests
    filter
    transform
    blend_modes_byte
    blend_modes_float
    colorspace
  )
  set(video_output_tests "")

  if(WITH_LIBMV)
    list(APPEND render_tests effects)
  endif()

  if(WITH_CODEC_FFMPEG)
    list(APPEND render_tests ffmpeg)
    list(APPEND video_output_tests video_output)
  endif()

  foreach(render_test ${render_tests})
    add_render_test(
      sequencer_cpu_${render_test}
      ${CMAKE_CURRENT_LIST_DIR}/sequencer_render_tests.py
      --testdir "${TEST_SRC_DIR}/sequence_editing/${render_test}"
      --outdir "${TEST_OUT_DIR}/sequencer_cpu"
    )
  endforeach()

  foreach(video_output_test ${video_output_tests})
    add_render_test(
      sequencer_cpu_${video_output_test}
      ${CMAKE_CURRENT_LIST_DIR}/sequencer_video_output_tests.py
      --testdir "${TEST_SRC_DIR}/sequence_editing/${video_output_test}"
      --outdir "${TEST_OUT_DIR}/sequencer_cpu"
    )
  endforeach()

  add_blender_test(
    sequencer_input_colorspace
    --python ${CMAKE_CURRENT_LIST_DIR}/sequencer_input_colorspace.py
    --
    --testdir "${TEST_SRC_DIR}/sequence_editing"
  )

  add_blender_test(
    sequencer_strip_naming
    --python ${CMAKE_CURRENT_LIST_DIR}/sequencer_strip_naming.py
  )

  add_blender_test(
    sequencer_overlap
    --python ${CMAKE_CURRENT_LIST_DIR}/sequencer_overlap.py
  )

  add_blender_test(
    sequencer_load_meta_stack
    ${TEST_SRC_DIR}/sequence_editing/vse_load_meta_stack.blend
    --python ${TEST_PYTHON_DIR}/sequencer_load_meta_stack.py
  )

  if(WITH_GPU_COMPOSITOR_TESTS)
    if(WITH_OPENGL_BACKEND)
      foreach(render_test ${render_tests})
        add_render_test(
                sequencer_opengl_${render_test}
                ${CMAKE_CURRENT_LIST_DIR}/sequencer_render_tests.py
                --testdir "${TEST_SRC_DIR}/sequence_editing/${render_test}"
                --outdir "${TEST_OUT_DIR}/sequencer_opengl"
                --gpu-backend opengl
        )
      endforeach()
    endif()
    if(WITH_METAL_BACKEND)
      foreach(render_test ${render_tests})
        add_render_test(
                sequencer_metal_${render_test}
                ${CMAKE_CURRENT_LIST_DIR}/sequencer_render_tests.py
                --testdir "${TEST_SRC_DIR}/sequence_editing/${render_test}"
                --outdir "${TEST_OUT_DIR}/sequencer_metal"
                --gpu-backend metal
        )
      endforeach()
    endif()
    if(WITH_VULKAN_BACKEND AND WITH_GPU_RENDER_TESTS_VULKAN)
      foreach(render_test ${render_tests})
        add_render_test(
                sequencer_vulkan_${render_test}
                ${CMAKE_CURRENT_LIST_DIR}/sequencer_render_tests.py
                --testdir "${TEST_SRC_DIR}/sequence_editing/${render_test}"
                --outdir "${TEST_OUT_DIR}/sequencer_vulkan"
                --gpu-backend vulkan
        )
      endforeach()
    endif()
  endif()
endif()

# ------------------------------------------------------------------------------
# SCULPTING & PAINTING TESTS
# ------------------------------------------------------------------------------

if(TEST_SRC_DIR_EXISTS)
  add_blender_test(
    bl_voxel_remesh
    --python ${CMAKE_CURRENT_LIST_DIR}/sculpt_paint/voxel_remesh_test.py
  )

  add_blender_test(
    bl_voxel_remesh_compare
    ${TEST_SRC_DIR}/sculpting/voxel_remesh_compare.blend
    --python ${CMAKE_CURRENT_LIST_DIR}/sculpt_paint/voxel_remesh_compare_test.py
  )

  add_blender_test(
    bl_sculpt_mask
    --python ${CMAKE_CURRENT_LIST_DIR}/sculpt_paint/mask_test.py
    --
    --testdir "${TEST_SRC_DIR}/sculpting"
  )

  add_blender_test(
    bl_sculpt_face_set
    --python ${CMAKE_CURRENT_LIST_DIR}/sculpt_paint/face_set_test.py
    --
    --testdir "${TEST_SRC_DIR}/sculpting"
  )

  add_blender_test(
    bl_multires
    --python ${CMAKE_CURRENT_LIST_DIR}/sculpt_paint/multires_operators_test.py
    --
    --testdir "${TEST_SRC_DIR}/sculpting"
  )

  add_blender_test(
    bl_sculpt_mesh_filter
    --python ${CMAKE_CURRENT_LIST_DIR}/sculpt_paint/mesh_filter_test.py
    --
    --testdir "${TEST_SRC_DIR}/sculpting"
  )

  add_blender_test(
    bl_sculpt_automasking
    --python ${CMAKE_CURRENT_LIST_DIR}/sculpt_paint/automask_test.py
    --
    --testdir "${TEST_SRC_DIR}/sculpting"
  )

  add_blender_test(
    bl_sculpt_brushes
    --python ${CMAKE_CURRENT_LIST_DIR}/sculpt_paint/sculpt_brushes_test.py
    --
    --testdir "${TEST_SRC_DIR}/mesh_paint"
  )

  add_blender_test(
    bl_vertex_paint_brushes
    --python ${CMAKE_CURRENT_LIST_DIR}/sculpt_paint/vertex_paint_brushes_test.py
    --
    --testdir "${TEST_SRC_DIR}/mesh_paint"
  )

  add_blender_test(
    bl_weight_paint_brushes
    --python ${CMAKE_CURRENT_LIST_DIR}/sculpt_paint/weight_paint_brushes_test.py
    --
    --testdir "${TEST_SRC_DIR}/mesh_paint"
  )

  add_blender_test(
    bl_texture_paint_brushes
    --python ${CMAKE_CURRENT_LIST_DIR}/sculpt_paint/texture_paint_brushes_test.py
    --
    --testdir "${TEST_SRC_DIR}/mesh_paint"
  )

  add_blender_test(
    bl_sculpt_brush_curve_presets
    --python ${CMAKE_CURRENT_LIST_DIR}/sculpt_paint/brush_strength_curves_test.py
    --
    --testdir "${TEST_SRC_DIR}/sculpting"
  )
endif()

if(WITH_GPU_MESH_PAINT_TESTS AND TEST_SRC_DIR_EXISTS)
  set(render_tests
    brushes
  )

  foreach(render_test ${render_tests})
    add_render_test(
      sculpt_render_${render_test}
      ${CMAKE_CURRENT_LIST_DIR}/sculpt_brush_render_tests.py
      --testdir "${TEST_SRC_DIR}/sculpting/${render_test}"
      --outdir "${TEST_OUT_DIR}/sculpting"
    )
  endforeach()
endif()


# ------------------------------------------------------------------------------
# Headless GUI Tests
# ------------------------------------------------------------------------------

if(WITH_UI_TESTS)
  # This could be generated with:
  # `"${TEST_PYTHON_EXE}" "${CMAKE_CURRENT_LIST_DIR}/ui_simulate/run.py" --list-tests`
  # list explicitly so changes bisecting/updated are sure to re-run CMake.
  set(_ui_tests
    test_sculpt.asset_shelf_brush_selection
    test_sculpt.face_set_expand
    test_sculpt.face_set_gestures
    test_sculpt.hide_gestures
    test_sculpt.mask_expand_and_invert
    test_sculpt.mask_gestures
    test_sculpt.trim_gestures
    test_sculpt.primitive_tool_add
    test_tools.sculpt_mode_toolbar
    test_undo.compositor_make_group
    test_undo.text_editor_edit_mode_mix
    test_undo.text_editor_simple
    test_undo.view3d_edit_mode_multi_window
    test_undo.view3d_font_edit_mode_simple
    test_undo.view3d_mesh_edit_separate
    test_undo.view3d_mesh_particle_edit_mode_simple
    test_undo.view3d_multi_mode_multi_window
    test_undo.view3d_multi_mode_select
    test_undo.view3d_particle_edit_undo_from_texture_paint
    test_undo.view3d_sculpt_dyntopo_and_edit
    test_undo.view3d_sculpt_dyntopo_simple
    test_undo.view3d_sculpt_dyntopo_stroke_toggle
    test_undo.view3d_sculpt_with_memfile_step
    test_undo.view3d_sculpt_trim
    test_undo.view3d_simple
    test_undo.view3d_texture_paint_complex
    test_undo.view3d_texture_paint_simple
    test_workspace.sanity_check_general
    test_workspace.sanity_check_2d_animation
    test_workspace.sanity_check_sculpting
    test_workspace.sanity_check_storyboarding
    test_workspace.sanity_check_vfx
    test_workspace.sanity_check_video_editing
    test_fullscreen.wm_toggle_fullscreen
    test_fullscreen.wm_toggle_stacked_fullscreen_file_browser
    test_fullscreen.wm_toggle_stacked_fullscreens
    test_quick_effects.add_quick_fur
    test_quick_effects.add_quick_smoke
    test_quick_effects.add_quick_liquid
    test_quick_effects.add_quick_explode
    test_render.interactive_rendering_cycles
    test_render.interactive_rendering_eevee
    test_render.animation_rendering_and_player
    test_bpy_types.unregister_referenced_type
  )
  foreach(ui_test ${_ui_tests})
    add_blender_test_ui(
      "${ui_test}"
      --enable-event-simulate
      --python "${CMAKE_CURRENT_LIST_DIR}/ui_simulate/run_blender_setup.py"
      --
      --tests "${ui_test}"
    )
  endforeach()
  unset(_ui_tests)
endif()


# ------------------------------------------------------------------------------
# VIEW LAYER Tests
# ------------------------------------------------------------------------------

if(TEST_SRC_DIR_EXISTS)
  # TODO: disabled for now after collection unification
  # add_subdirectory(view_layer)
endif()

# ------------------------------------------------------------------------------
# Remote Asset Library tests
# ------------------------------------------------------------------------------
if(TEST_SRC_DIR_EXISTS)
  add_subdirectory(assets)
endif()



# ------------------------------------------------------------------------------
# Linux Release sanity checks
# ------------------------------------------------------------------------------

if(WITH_LINUX_OFFICIAL_RELEASE_TESTS)
  get_filename_component(release_root_folder ${TEST_BLENDER_EXE} DIRECTORY)
  set(extra_args "")
  if(WITH_COMPILER_ASAN)
    set(extra_args
      ${extra_args}
      --sanitizer-build
    )
  endif()
  add_python_test(
    linux_release_sanity_checks
    ${CMAKE_SOURCE_DIR}/tools/check_blender_release/check_release.py
    -- --directory "${release_root_folder}" ${extra_args}
  )
  unset(extra_args)
  unset(release_root_folder)
endif()
