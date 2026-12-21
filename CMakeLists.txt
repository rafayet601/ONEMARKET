cmake_minimum_required(VERSION 3.28)
project(onemarket VERSION 0.0.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_CXX_SCAN_FOR_MODULES OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

include(cmake/OneMarket.cmake)
include(cmake/ThirdParty.cmake)

enable_testing()
add_subdirectory(cpp)
