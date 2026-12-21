# Shared compile policy and target helpers.
include(CheckCXXSourceCompiles)

# Value-changing math optimisation is forbidden: it breaks determinism.
# tools/scripts/build.sh repeats this check on compile_commands.json, which also
# covers flags added per target.
string(TOUPPER "${CMAKE_BUILD_TYPE}" _build_type)
set(_all_flags "${CMAKE_CXX_FLAGS} ${CMAKE_CXX_FLAGS_${_build_type}} ${CMAKE_C_FLAGS}")
if(_all_flags MATCHES "-ffast-math|-Ofast|-funsafe-math-optimizations|-ffinite-math-only|-fassociative-math")
  message(FATAL_ERROR "Forbidden math flag '${CMAKE_MATCH_0}' in compiler flags")
endif()

set(CMAKE_REQUIRED_FLAGS "-std=c++23")
check_cxx_source_compiles(
  "#include <expected>
   int main() { std::expected<int, int> e{0}; return *e; }"
  ONEMARKET_HAS_EXPECTED)
unset(CMAKE_REQUIRED_FLAGS)
if(NOT ONEMARKET_HAS_EXPECTED)
  message(FATAL_ERROR
    "${CMAKE_CXX_COMPILER} has no usable C++23 <expected>. Use gcc 13+, clang 19+ with "
    "libstdc++, clang 17+ with libc++, or Homebrew LLVM on macOS. Set CXX to override.")
endif()

option(ONEMARKET_SANITIZE "Build with ASan and UBSan" OFF)

add_library(onemarket_options INTERFACE)
target_compile_features(onemarket_options INTERFACE cxx_std_23)
target_compile_options(onemarket_options INTERFACE
  -Wall -Wextra -Wpedantic -Werror
  -Wconversion -Wsign-conversion -Wshadow -Wold-style-cast
  -Wnon-virtual-dtor -Woverloaded-virtual -Wdouble-promotion -Wfloat-equal
  "-ffile-prefix-map=${PROJECT_SOURCE_DIR}=.")
if(ONEMARKET_SANITIZE)
  set(_san -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
  target_compile_options(onemarket_options INTERFACE ${_san})
  target_link_options(onemarket_options INTERFACE ${_san})
endif()

# onemarket_add_test(<name> LABEL unit|property SOURCES ... [LIBS ...])
# One doctest executable per call. An executable containing no test cases fails.
function(onemarket_add_test name)
  cmake_parse_arguments(PARSE_ARGV 1 ARG "" "LABEL" "SOURCES;LIBS")
  if(NOT ARG_LABEL MATCHES "^(unit|property)$")
    message(FATAL_ERROR "onemarket_add_test(${name}): LABEL must be unit or property")
  endif()
  add_executable(${name} ${ARG_SOURCES} "${PROJECT_SOURCE_DIR}/cmake/third_party/doctest/main.cpp")
  target_link_libraries(${name} PRIVATE onemarket_options onemarket_doctest ${ARG_LIBS})
  add_test(NAME ${name} COMMAND ${name})
  set_tests_properties(${name} PROPERTIES
    LABELS ${ARG_LABEL}
    TIMEOUT 120
    FAIL_REGULAR_EXPRESSION "test cases: +0 "
    ENVIRONMENT "UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1")
endfunction()
