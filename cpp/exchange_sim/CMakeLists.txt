add_library(sim_core STATIC src/order_book.cpp src/router.cpp src/journal.cpp)
target_include_directories(sim_core PUBLIC src)
target_link_libraries(sim_core PUBLIC onemarket_common)
add_executable(exchange-sim src/main.cpp)
target_link_libraries(exchange-sim PRIVATE sim_core)
install(TARGETS exchange-sim RUNTIME DESTINATION bin)

onemarket_add_test(router_unit LABEL unit SOURCES src/router_test.cpp LIBS sim_core)
onemarket_add_test(book_unit LABEL unit SOURCES src/book_test.cpp LIBS sim_core)
onemarket_add_test(book_property LABEL property
  SOURCES "${PROJECT_SOURCE_DIR}/tests/property/order_book_properties.cpp" LIBS sim_core)
# Never install process-kill hooks in the simulator.
add_executable(sim-fault-test src/main.cpp)
target_link_libraries(sim-fault-test PRIVATE sim_core)
target_compile_definitions(sim-fault-test PRIVATE SIM_TEST_FAULTS)
find_package(Python3 3.9 REQUIRED COMPONENTS Interpreter)
add_test(NAME exchange_recovery COMMAND Python3::Interpreter
  "${PROJECT_SOURCE_DIR}/tests/chaos/simulator.py"
  "$<TARGET_FILE:exchange-sim>" "$<TARGET_FILE:sim-fault-test>" "${PROJECT_SOURCE_DIR}/tests/fixtures/sim")
set_tests_properties(exchange_recovery PROPERTIES LABELS unit TIMEOUT 180)
# Controller-only SIM worker. No listener or independent acceptance authority.
add_executable(continuous-book src/continuous.cpp)
target_link_libraries(continuous-book PRIVATE sim_core)
add_test(NAME continuous_session COMMAND Python3::Interpreter
  "${PROJECT_SOURCE_DIR}/tests/chaos/continuous.py"
  "$<TARGET_FILE:continuous-book>" "${PROJECT_SOURCE_DIR}/tests/fixtures/sim")
set_tests_properties(continuous_session PROPERTIES LABELS unit TIMEOUT 60)
