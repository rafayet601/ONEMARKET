// Environment ceiling for this phase: DEV or SIM, nothing else.
// Same accept/reject behaviour as go/internal/runenv and tools/scripts/check_env.py.
#pragma once

#include <expected>
#include <string_view>

#ifdef __FAST_MATH__
#error "-ffast-math is forbidden in OneMarket"
#endif

namespace onemarket::common {

enum class Environment { Dev, Sim };

enum class EnvironmentError { Missing, NotPermitted };

// Exact, case-sensitive match. A missing value is an error, not a default.
[[nodiscard]] constexpr std::expected<Environment, EnvironmentError>
parse_environment(std::string_view value) noexcept {
  if (value == "DEV") {
    return Environment::Dev;
  }
  if (value == "SIM") {
    return Environment::Sim;
  }
  return std::unexpected(value.empty() ? EnvironmentError::Missing
                                       : EnvironmentError::NotPermitted);
}

}  // namespace onemarket::common
