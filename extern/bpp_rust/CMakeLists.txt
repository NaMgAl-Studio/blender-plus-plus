cmake_minimum_required(VERSION 3.20)

project(BppRustWorkspace LANGUAGES NONE)

find_program(CARGO_EXECUTABLE cargo REQUIRED)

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
