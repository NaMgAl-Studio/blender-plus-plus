cmake_minimum_required(VERSION 3.20)

project(BppRustWorkspace LANGUAGES NONE)

find_program(CARGO_EXECUTABLE cargo HINTS "$ENV{HOME}/.cargo/bin" REQUIRED)

if(CMAKE_RUNTIME_OUTPUT_DIRECTORY)
  set(_alloy_out_dir "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}")
elseif(EXECUTABLE_OUTPUT_PATH)
  set(_alloy_out_dir "${EXECUTABLE_OUTPUT_PATH}")
else()
  set(_alloy_out_dir "${CMAKE_BINARY_DIR}/bin")
endif()

if(CMAKE_CONFIGURATION_TYPES)
  set(_alloy_out_dir "${_alloy_out_dir}/$<CONFIG>")
endif()

set(_alloy_launcher_name "alloy-launcher${CMAKE_EXECUTABLE_SUFFIX}")
set(_alloy_blender_name "blender${CMAKE_EXECUTABLE_SUFFIX}")
set(_alloy_launcher_out "${_alloy_out_dir}/${_alloy_launcher_name}")
set(_alloy_blender_bin "${_alloy_out_dir}/${_alloy_blender_name}")

set(_alloy_cargo_profile_dir "$<IF:$<CONFIG:Debug>,debug,release>")
set(_alloy_cargo_release_flag "$<$<NOT:$<CONFIG:Debug>>:--release>")
set(_alloy_cargo_bin "${CMAKE_CURRENT_SOURCE_DIR}/target/${_alloy_cargo_profile_dir}/${_alloy_launcher_name}")

add_custom_target(
  alloy_launcher
  ALL
  COMMAND "${CMAKE_COMMAND}" -E make_directory "${_alloy_out_dir}"
  COMMAND "${CMAKE_COMMAND}" -E env
    "ALLOY_BLENDER_BIN=${_alloy_blender_bin}"
    "${CARGO_EXECUTABLE}" build -p bpp-launcher --bin alloy-launcher ${_alloy_cargo_release_flag}
  COMMAND "${CMAKE_COMMAND}" -E copy_if_different "${_alloy_cargo_bin}" "${_alloy_launcher_out}"
  WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}"
  BYPRODUCTS "${_alloy_launcher_out}"
  COMMENT "Building alloy-launcher (${CMAKE_BUILD_TYPE})"
  USES_TERMINAL
  VERBATIM
)

add_custom_target(
  bpp_rust_check
  COMMAND "${CARGO_EXECUTABLE}" check --workspace
  WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}"
  USES_TERMINAL
  VERBATIM
)

add_custom_target(
  bpp_rust_headers
  COMMAND "${CARGO_EXECUTABLE}" run -p bpp-xtask -- headers
  WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}"
  USES_TERMINAL
  VERBATIM
)
