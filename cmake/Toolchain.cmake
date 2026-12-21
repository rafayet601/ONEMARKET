# Compiler selection. Precedence: CXX/CC environment, then (macOS only) Homebrew
# LLVM, then CMake's own search. Apple clang is not usable: the SDK libc++ lacks
# <expected>. Override the LLVM location with ONEMARKET_LLVM_ROOT.
#
# The choice is cached because ninja re-runs CMake without the original
# environment.
if(NOT DEFINED ONEMARKET_CXX)
  set(_cxx "$ENV{CXX}")
  set(_cc "$ENV{CC}")
  set(_llvm "")
  if(NOT _cxx AND CMAKE_HOST_SYSTEM_NAME STREQUAL "Darwin")
    foreach(_root "$ENV{ONEMARKET_LLVM_ROOT}" /opt/homebrew/opt/llvm /usr/local/opt/llvm)
      if(_root AND EXISTS "${_root}/bin/clang++")
        set(_llvm "${_root}")
        set(_cxx "${_root}/bin/clang++")
        set(_cc "${_root}/bin/clang")
        break()
      endif()
    endforeach()
  endif()
  set(ONEMARKET_CXX "${_cxx}" CACHE STRING "C++ compiler chosen by cmake/Toolchain.cmake")
  set(ONEMARKET_CC "${_cc}" CACHE STRING "C compiler chosen by cmake/Toolchain.cmake")
  set(ONEMARKET_LLVM_PREFIX "${_llvm}" CACHE STRING "Homebrew LLVM prefix, if used")
endif()
list(APPEND CMAKE_TRY_COMPILE_PLATFORM_VARIABLES ONEMARKET_CXX ONEMARKET_CC ONEMARKET_LLVM_PREFIX)

if(ONEMARKET_CXX)
  set(CMAKE_CXX_COMPILER "${ONEMARKET_CXX}")
endif()
if(ONEMARKET_CC)
  set(CMAKE_C_COMPILER "${ONEMARKET_CC}")
endif()
# Homebrew headers must be paired with the Homebrew libc++ at link and run time.
if(ONEMARKET_LLVM_PREFIX)
  set(CMAKE_EXE_LINKER_FLAGS_INIT
      "-L${ONEMARKET_LLVM_PREFIX}/lib/c++ -Wl,-rpath,${ONEMARKET_LLVM_PREFIX}/lib/c++")
  set(CMAKE_SHARED_LINKER_FLAGS_INIT "${CMAKE_EXE_LINKER_FLAGS_INIT}")
endif()
