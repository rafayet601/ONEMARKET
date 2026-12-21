add_library(onemarket_common STATIC
  src/envelope.cpp
  src/fixed_point.cpp
  src/json.cpp
  src/prng.cpp
  src/sha256.cpp
  src/time.cpp
  src/uuid.cpp)
target_include_directories(onemarket_common PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}/include")
target_link_libraries(onemarket_common PUBLIC onemarket_options)

# Expectations come from contracts/events, copied verbatim into a header that is
# rebuilt whenever one of those files changes.
find_package(Python3 3.9 REQUIRED COMPONENTS Interpreter)
set(_events "${PROJECT_SOURCE_DIR}/contracts/events")
set(_generator "${CMAKE_CURRENT_SOURCE_DIR}/tests/gen_vectors.py")
set(_vectors "${CMAKE_CURRENT_BINARY_DIR}/vectors/vectors.hpp")
file(MAKE_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/vectors")
file(GLOB _contract_files CONFIGURE_DEPENDS "${_events}/test-vectors/*.json" "${_events}/samples/*.json")
add_custom_command(
  OUTPUT "${_vectors}"
  COMMAND Python3::Interpreter "${_generator}" "${_events}" --header "${_vectors}"
  DEPENDS "${_generator}" ${_contract_files}
  COMMENT "Transcribing contract vectors"
  VERBATIM)
add_custom_target(onemarket_vectors_header DEPENDS "${_vectors}")
add_library(onemarket_vectors INTERFACE)
add_dependencies(onemarket_vectors onemarket_vectors_header)
target_include_directories(onemarket_vectors INTERFACE
  "${CMAKE_CURRENT_SOURCE_DIR}/tests" "${CMAKE_CURRENT_BINARY_DIR}/vectors")

onemarket_add_test(common_environment_test LABEL unit
  SOURCES tests/environment_test.cpp
  LIBS onemarket_common)
foreach(_name IN ITEMS envelope fixed_point hash json prng uuid)
  onemarket_add_test(common_${_name}_test LABEL unit
    SOURCES tests/${_name}_test.cpp
    LIBS onemarket_common onemarket_vectors)
endforeach()
foreach(_name IN ITEMS fixed_point json prng text)
  onemarket_add_test(common_${_name}_property_test LABEL property
    SOURCES tests/${_name}_property_test.cpp
    LIBS onemarket_common onemarket_vectors)
endforeach()

# Needs a clang that ships libFuzzer. Combine with ONEMARKET_SANITIZE=ON.
option(ONEMARKET_FUZZ "Build libFuzzer targets" OFF)
if(ONEMARKET_FUZZ)
  add_executable(common_json_fuzz fuzz/json_fuzz.cpp)
  target_compile_options(common_json_fuzz PRIVATE -fsanitize=fuzzer)
  target_link_options(common_json_fuzz PRIVATE -fsanitize=fuzzer)
  target_compile_options(onemarket_common PRIVATE -fsanitize=fuzzer-no-link)
  target_link_libraries(common_json_fuzz PRIVATE onemarket_common)
  add_custom_target(common_json_fuzz_corpus
    COMMAND Python3::Interpreter "${_generator}" "${_events}" --corpus "${CMAKE_CURRENT_BINARY_DIR}/corpus"
    VERBATIM)
  add_dependencies(common_json_fuzz common_json_fuzz_corpus)
endif()
