add_executable(risk-gateway main.cpp)
target_link_libraries(risk-gateway PRIVATE onemarket_common)
install(TARGETS risk-gateway RUNTIME DESTINATION bin)
