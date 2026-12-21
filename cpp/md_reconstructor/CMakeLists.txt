add_library(md_core STATIC book.cpp)
target_include_directories(md_core PUBLIC .)
target_link_libraries(md_core PUBLIC onemarket_common)
add_executable(md-reconstructor main.cpp)
target_link_libraries(md-reconstructor PRIVATE md_core)
install(TARGETS md-reconstructor RUNTIME DESTINATION bin)

onemarket_add_test(md_unit LABEL unit SOURCES book_test.cpp LIBS md_core)
target_compile_definitions(md_unit PRIVATE FIXTURES="${PROJECT_SOURCE_DIR}/tests/fixtures")
find_package(Python3 3.9 REQUIRED COMPONENTS Interpreter)
add_test(NAME md_replay COMMAND Python3::Interpreter
  "${PROJECT_SOURCE_DIR}/tests/chaos/market_data.py" "$<TARGET_FILE_DIR:md-reconstructor>/..")
set_tests_properties(md_replay PROPERTIES LABELS property TIMEOUT 180)
