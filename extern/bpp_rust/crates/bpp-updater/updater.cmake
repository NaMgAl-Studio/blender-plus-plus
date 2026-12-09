# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

if(NOT WITH_PYTHON OR WITH_PYTHON_MODULE)
  message(FATAL_ERROR "WITH_ALLOY_UPDATER requires Blender's standalone Python-enabled application")
endif()
if(NOT CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64|amd64)$")
  message(FATAL_ERROR "WITH_ALLOY_UPDATER currently supports x86-64 builds only")
endif()
if(WIN32)
  if(MSVC)
    set(_alloy_updater_target "x86_64-pc-windows-msvc")
  else()
    set(_alloy_updater_target "x86_64-pc-windows-gnu")
  endif()
  set(_alloy_updater_destination ".")
elseif(CMAKE_SYSTEM_NAME STREQUAL "Linux")
  set(_alloy_updater_target "x86_64-unknown-linux-gnu")
  if(WITH_INSTALL_PORTABLE)
    set(_alloy_updater_destination ".")
  else()
    set(_alloy_updater_destination "bin")
  endif()
else()
  message(FATAL_ERROR "WITH_ALLOY_UPDATER supports Linux and Windows only")
endif()

find_program(ALLOY_UPDATE_CARGO NAMES cargo HINTS "$ENV{HOME}/.cargo/bin" "$ENV{USERPROFILE}/.cargo/bin" REQUIRED)
mark_as_advanced(ALLOY_UPDATE_CARGO)
set(ALLOY_UPDATE_REPOSITORY "NaMgAl-Studio/blender-plus-plus" CACHE STRING "GitHub owner/repository for Alloy updates")
set(ALLOY_UPDATE_VERSION "${BLENDER_VERSION_MAJOR}.${BLENDER_VERSION_MINOR}.${BLENDER_VERSION_PATCH}"
  CACHE STRING "Semantic release version for the Alloy updater")
set(ALLOY_UPDATE_PUBLIC_KEY "" CACHE STRING "Ed25519 release public key (32 bytes, lowercase hex)")
option(ALLOY_UPDATE_PORTABLE "Include the in-place update marker in a portable archive" OFF)

if(NOT ALLOY_UPDATE_REPOSITORY MATCHES "^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
  message(FATAL_ERROR "ALLOY_UPDATE_REPOSITORY must be a GitHub owner/repository slug")
endif()
if(NOT ALLOY_UPDATE_PUBLIC_KEY STREQUAL "")
  string(LENGTH "${ALLOY_UPDATE_PUBLIC_KEY}" _alloy_updater_key_length)
  if(NOT _alloy_updater_key_length EQUAL 64 OR NOT ALLOY_UPDATE_PUBLIC_KEY MATCHES "^[0-9a-f]+$")
    message(FATAL_ERROR "ALLOY_UPDATE_PUBLIC_KEY must be a 32-byte Ed25519 public key in lowercase hex")
  endif()
endif()
if(ALLOY_UPDATE_PORTABLE AND NOT _alloy_updater_destination STREQUAL ".")
  message(FATAL_ERROR "ALLOY_UPDATE_PORTABLE must not be used for a system installation")
endif()

set(_alloy_updater_cargo_dir "${CMAKE_BINARY_DIR}/cargo/alloy-updater")
set(_alloy_updater_name "alloy-updater${CMAKE_EXECUTABLE_SUFFIX}")
set(_alloy_updater_bin
  "${_alloy_updater_cargo_dir}/${_alloy_updater_target}/release/${_alloy_updater_name}")
add_custom_target(alloy_updater
  COMMAND "${CMAKE_COMMAND}" -E env
    "CARGO_TARGET_DIR=${_alloy_updater_cargo_dir}"
    "ALLOY_UPDATE_REPOSITORY=${ALLOY_UPDATE_REPOSITORY}"
    "ALLOY_UPDATE_VERSION=${ALLOY_UPDATE_VERSION}"
    "ALLOY_UPDATE_PUBLIC_KEY=${ALLOY_UPDATE_PUBLIC_KEY}"
    "ALLOY_UPDATE_APP=$<TARGET_FILE_NAME:blender>"
    "${ALLOY_UPDATE_CARGO}" build --locked --release -j 1 --target "${_alloy_updater_target}"
    --manifest-path "${CMAKE_CURRENT_LIST_DIR}/Cargo.toml"
  COMMAND "${CMAKE_COMMAND}" -E make_directory "$<TARGET_FILE_DIR:blender>"
  COMMAND "${CMAKE_COMMAND}" -E copy_if_different
    "${_alloy_updater_bin}" "$<TARGET_FILE_DIR:blender>/${_alloy_updater_name}"
  BYPRODUCTS "${_alloy_updater_bin}"
  COMMENT "Building the Alloy update helper"
  USES_TERMINAL
  VERBATIM
)
add_dependencies(blender alloy_updater)

install(PROGRAMS "${_alloy_updater_bin}" DESTINATION "${_alloy_updater_destination}" COMPONENT AlloyUpdater)
if(ALLOY_UPDATE_PORTABLE)
  file(GENERATE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/.alloy-portable-updater"
    CONTENT "alloy-portable-updater-v1\n${ALLOY_UPDATE_REPOSITORY}\n")
  install(FILES "${CMAKE_CURRENT_BINARY_DIR}/.alloy-portable-updater"
    DESTINATION "." COMPONENT AlloyUpdater)
endif()
