#include <onemarket/common/time.hpp>

#include "ascii.hpp"

namespace onemarket::common {
namespace {

constexpr std::int64_t kNsPerSecond = 1'000'000'000;
constexpr std::int64_t kSecondsPerDay = 86'400;

// '0' in the layout stands for any digit; every other character is literal.
bool matches_layout(std::string_view text, std::string_view layout) noexcept {
  if (text.size() != layout.size()) {
    return false;
  }
  for (std::size_t i = 0; i < text.size(); ++i) {
    if (layout[i] == '0' ? !is_digit(text[i]) : text[i] != layout[i]) {
      return false;
    }
  }
  return true;
}

// At most nine digits, already checked.
int number(std::string_view digits) noexcept {
  int value = 0;
  for (const char c : digits) {
    value = value * 10 + (c - '0');
  }
  return value;
}

void append_padded(std::string& out, std::int64_t value, std::size_t width) {
  const std::string digits = std::to_string(value);
  out.append(width > digits.size() ? width - digits.size() : 0, '0');
  out += digits;
}

void append_date(std::string& out, std::chrono::year_month_day date) {
  append_padded(out, static_cast<int>(date.year()), 4);
  out += '-';
  append_padded(out, static_cast<unsigned>(date.month()), 2);
  out += '-';
  append_padded(out, static_cast<unsigned>(date.day()), 2);
}

std::expected<std::chrono::year_month_day, Errc> parse_date(std::string_view text) noexcept {
  if (!matches_layout(text, "0000-00-00")) {
    return std::unexpected(Errc::E_FIELD_FORMAT);
  }
  const int month = number(text.substr(5, 2));
  const int day = number(text.substr(8, 2));
  if (month < 1 || month > 12 || day < 1 || day > 31) {
    return std::unexpected(Errc::E_FIELD_FORMAT);
  }
  const std::chrono::year_month_day date{std::chrono::year(number(text.substr(0, 4))),
                                         std::chrono::month(static_cast<unsigned>(month)),
                                         std::chrono::day(static_cast<unsigned>(day))};
  if (!date.ok() || date.year() == std::chrono::year{0}) {
    return std::unexpected(Errc::E_FIELD_CALENDAR);
  }
  return date;
}

}  // namespace

std::expected<BusinessDate, Errc> BusinessDate::parse(std::string_view text) noexcept {
  return parse_date(text).transform([](std::chrono::year_month_day date) { return BusinessDate(date); });
}

std::string BusinessDate::to_string() const {
  std::string out;
  append_date(out, date_);
  return out;
}

std::expected<std::int64_t, Errc> parse_occurred_at(std::string_view text) noexcept {
  if (!matches_layout(text, "0000-00-00T00:00:00.000000000Z")) {
    return std::unexpected(Errc::E_FIELD_FORMAT);
  }
  const int hour = number(text.substr(11, 2));
  const int minute = number(text.substr(14, 2));
  const int second = number(text.substr(17, 2));
  if (hour > 23 || minute > 59 || second > 59) {
    return std::unexpected(Errc::E_FIELD_FORMAT);
  }
  const auto date = parse_date(text.substr(0, 10));
  if (!date) {
    return std::unexpected(date.error());
  }
  const std::int64_t days = std::chrono::sys_days(*date).time_since_epoch().count();
  std::int64_t ns = days * kSecondsPerDay + hour * 3600 + minute * 60 + second;  // below 2^38
  if (ns < 0 || __builtin_mul_overflow(ns, kNsPerSecond, &ns) ||
      __builtin_add_overflow(ns, std::int64_t{number(text.substr(20, 9))}, &ns)) {
    return std::unexpected(Errc::E_FIELD_RANGE);
  }
  return ns;
}

std::expected<std::string, Errc> format_occurred_at(std::int64_t logical_time_ns) {
  if (logical_time_ns < 0) {
    return std::unexpected(Errc::E_FIELD_RANGE);
  }
  const std::int64_t seconds = logical_time_ns / kNsPerSecond;
  const std::int64_t of_day = seconds % kSecondsPerDay;
  const std::chrono::sys_days day{std::chrono::days(static_cast<int>(seconds / kSecondsPerDay))};

  std::string out;
  append_date(out, std::chrono::year_month_day(day));
  out += 'T';
  append_padded(out, of_day / 3600, 2);
  out += ':';
  append_padded(out, of_day / 60 % 60, 2);
  out += ':';
  append_padded(out, of_day % 60, 2);
  out += '.';
  append_padded(out, logical_time_ns % kNsPerSecond, 9);
  out += 'Z';
  return out;
}

}  // namespace onemarket::common
