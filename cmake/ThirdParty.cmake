# Verifies every vendored file against cmake/third_party/components.json, then
# exposes it. A modified or swapped file fails configuration.
set(_components_file "${PROJECT_SOURCE_DIR}/cmake/third_party/components.json")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${_components_file}")
file(READ "${_components_file}" _components)
string(JSON _count LENGTH "${_components}" components)
math(EXPR _last "${_count} - 1")
foreach(_i RANGE ${_last})
  string(JSON _file GET "${_components}" components ${_i} file)
  string(JSON _want GET "${_components}" components ${_i} sha256)
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${PROJECT_SOURCE_DIR}/${_file}")
  file(SHA256 "${PROJECT_SOURCE_DIR}/${_file}" _got)
  if(NOT _got STREQUAL _want)
    message(FATAL_ERROR "Vendored file ${_file} has sha256 ${_got}, expected ${_want}")
  endif()
endforeach()

add_library(onemarket_doctest INTERFACE)
target_include_directories(onemarket_doctest SYSTEM INTERFACE "${PROJECT_SOURCE_DIR}/cmake/third_party/doctest")
