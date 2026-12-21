# Local diagnostic only. Never installed with the simulator.
add_executable(book-probe book_probe.cpp)
target_link_libraries(book-probe PRIVATE sim_core)

add_executable(sim-load sim_load.cpp)
target_link_libraries(sim-load PRIVATE sim_core)

find_package(Python3 3.9 REQUIRED COMPONENTS Interpreter)
add_test(NAME load_probe COMMAND Python3::Interpreter
  "${PROJECT_SOURCE_DIR}/tests/chaos/load_probe.py" "$<TARGET_FILE:sim-load>"
  "${PROJECT_SOURCE_DIR}/tests/fixtures/sim")
set_tests_properties(load_probe PROPERTIES LABELS unit TIMEOUT 30)

add_executable(md-load md_load.cpp)
target_link_libraries(md-load PRIVATE md_core)
add_test(NAME md_load_probe COMMAND Python3::Interpreter
  "${PROJECT_SOURCE_DIR}/tests/chaos/md_load_probe.py" "$<TARGET_FILE:md-load>")
set_tests_properties(md_load_probe PROPERTIES LABELS unit TIMEOUT 90)
