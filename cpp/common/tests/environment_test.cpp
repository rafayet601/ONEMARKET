#include <doctest/doctest.h>

#include <onemarket/common/environment.hpp>

using onemarket::common::Environment;
using onemarket::common::EnvironmentError;
using onemarket::common::parse_environment;

static_assert(__cplusplus >= 202302L, "C++23 is required");

TEST_CASE("DEV and SIM are accepted") {
  CHECK(parse_environment("DEV").value() == Environment::Dev);
  CHECK(parse_environment("SIM").value() == Environment::Sim);
}

TEST_CASE("an empty value is missing, not defaulted") {
  CHECK(parse_environment("").error() == EnvironmentError::Missing);
}

TEST_CASE("everything above the ceiling, and near misses, are rejected") {
  for (const char* value :
       {"VENDOR-CERT", "BROKER-PILOT", "PREPROD", "PROD", "sim", "Dev", " SIM", "SIM ", "SIM\n"}) {
    CAPTURE(value);
    CHECK(parse_environment(value).error() == EnvironmentError::NotPermitted);
  }
}
