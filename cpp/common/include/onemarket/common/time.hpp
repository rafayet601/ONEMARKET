// Text forms of business_date and occurred_at (ADR-0002 section 1). Nothing here
// reads a clock.
#pragma once

#include <chrono>
#include <cstdint>
#include <expected>
#include <string>
#include <string_view>

#include <onemarket/common/error.hpp>

namespace onemarket::common {

// An existing proleptic Gregorian date, year 0001 to 9999.
class BusinessDate {
 public:
  // E_FIELD_FORMAT if not YYYY-MM-DD, E_FIELD_CALENDAR if there is no such day.
  [[nodiscard]] static std::expected<BusinessDate, Errc> parse(std::string_view text) noexcept;
  [[nodiscard]] std::string to_string() const;
  friend auto operator<=>(const BusinessDate&, const BusinessDate&) noexcept = default;

 private:
  explicit BusinessDate(std::chrono::year_month_day date) noexcept : date_(date) {}
  std::chrono::year_month_day date_;
};

// Nanoseconds since 1970-01-01T00:00:00Z to and from
// YYYY-MM-DDTHH:MM:SS.nnnnnnnnnZ. Times before 1970 or beyond int64 are
// E_FIELD_RANGE.
[[nodiscard]] std::expected<std::int64_t, Errc> parse_occurred_at(std::string_view text) noexcept;
[[nodiscard]] std::expected<std::string, Errc> format_occurred_at(std::int64_t logical_time_ns);

}  // namespace onemarket::common
