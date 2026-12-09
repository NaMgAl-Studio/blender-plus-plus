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
  COMMAND "${CARGO_EXECUTABLE}" run --locked -j 1 -p bpp-xtask -- headers
  WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}"
  USES_TERMINAL
  VERBATIM
)

if(WITH_ALLOY_STUDIO)
  if(NOT WITH_PYTHON OR WITH_PYTHON_MODULE)
    message(FATAL_ERROR "WITH_ALLOY_STUDIO requires the Python-enabled standalone Blender build")
  endif()
  if(CMAKE_CROSSCOMPILING)
    message(FATAL_ERROR "WITH_ALLOY_STUDIO requires a native Rust toolchain for the Blender target")
  endif()
  set(_studio_cargo_dir "${CMAKE_BINARY_DIR}/cargo/alloy-studio")
  if(MSVC)
    set(_studio_archive "${_studio_cargo_dir}/release/bpp_ffi.lib")
  else()
    set(_studio_archive "${_studio_cargo_dir}/release/libbpp_ffi.a")
  endif()
  add_custom_target(bpp_studio_rust
    COMMAND "${CARGO_EXECUTABLE}" build --locked --release -j 1
      --manifest-path "${CMAKE_CURRENT_SOURCE_DIR}/Cargo.toml"
      --target-dir "${_studio_cargo_dir}" -p bpp-ffi --lib
    BYPRODUCTS "${_studio_archive}"
    COMMENT "Building the Alloy Studio native ABI"
    USES_TERMINAL
    VERBATIM
  )
  add_library(bpp_studio_ffi STATIC IMPORTED GLOBAL)
  set_target_properties(bpp_studio_ffi PROPERTIES
    IMPORTED_LOCATION "${_studio_archive}"
    INTERFACE_INCLUDE_DIRECTORIES "${CMAKE_CURRENT_SOURCE_DIR}/include"
  )
  add_dependencies(bpp_studio_ffi bpp_studio_rust)
  if(WIN32)
    target_link_libraries(bpp_studio_ffi INTERFACE bcrypt ntdll ws2_32 userenv advapi32)
  endif()
endif()
