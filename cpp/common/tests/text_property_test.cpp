// Hand-written matchers against the regular expressions of the contracts, and
// dates against a day-by-day calendar.
#include <onemarket/common/envelope.hpp>
#include <onemarket/common/prng.hpp>

#include <cstdio>
#include <regex>

#include "vectors_support.hpp"

using namespace onemarket::common;
using vectors::rounds;
using vectors::TestRandom;

namespace {

std::string mutate(TestRandom& random, std::string text, std::string_view alphabet) {
  for (std::size_t n = random.below(4); n > 0; --n) {
    const std::size_t at = random.below(text.size() + 1);
    if (random.below(3) == 0) {
      text.erase(at, 1 + random.below(3));
    } else if (random.below(2) == 0) {
      text.insert(at, 1, alphabet[random.below(alphabet.size())]);
    } else if (at < text.size()) {
      text[at] = alphabet[random.below(alphabet.size())];
    }
  }
  return text;
}

template <class Accepts>
void compare(std::uint64_t seed, const char* pattern, std::initializer_list<std::string> seeds, std::string_view alphabet,
             Accepts accepts) {
  const std::regex regex(pattern);
  TestRandom random(seed);
  std::size_t matched = 0;
  constexpr std::size_t kRounds = rounds(8'000);
  for (std::size_t i = 0; i < kRounds; ++i) {
    const std::string text = mutate(random, random.pick(std::vector<std::string>(seeds)), alphabet);
    const bool expected = std::regex_match(text, regex);
    HOLDS(text, accepts(text) == expected);
    matched += expected ? 1 : 0;
  }
  CHECK(matched > kRounds / 20);
  CHECK(matched < kRounds * 19 / 20);
}

bool leap(int year) { return year % 4 == 0 && (year % 100 != 0 || year % 400 == 0); }
int days_in(int year, int month) {
  constexpr std::array kDays = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
  return kDays[static_cast<std::size_t>(month - 1)] + (month == 2 && leap(year) ? 1 : 0);
}
std::string date_text(int year, int month, int day) {
  std::array<char, 40> buffer{};
  std::snprintf(buffer.data(), buffer.size(), "%04d-%02d-%02d", year, month, day);
  return buffer.data();
}

}  // namespace

// Patterns copied from ADR-0002, ADR-0004 and ADR-0005. Lengths are tested elsewhere.
TEST_CASE("name matchers equal their regular expressions") {
  compare(31, "[a-z][a-z0-9]*(-[a-z0-9]+)*", {"oms", "exchange-sim", "a-1-b"}, "az09-A_ .",
          [](const std::string& s) { return is_source_name(s); });
  compare(32, "onemarket\\.[a-z][a-z0-9_]*\\.[a-z][a-z0-9_]*\\.v[1-9][0-9]*",
          {"onemarket.trade.executed.v1", "onemarket.a.b.v10"}, "az09-A_.v",
          [](const std::string& s) { return is_schema_name(s); });
  compare(33, "[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
          {"01a26868-5e7b-72d9-8278-ef6a8ae92cdb", "00000000-0000-7001-b6b6-e0fb5d6be123"}, "0789abcfgA-",
          [](const std::string& s) { return UuidV7::parse(s).transform([&](UuidV7 id) { return id.to_string() == s; }).value_or(false); });
  compare(34, "[a-z0-9][a-z0-9._/=-]{0,127}", {"fixture.orders", "workload.arrivals/instrument=123", "a"}, "az09._/=- A:",
          [](const std::string& s) { return Prng::from_seed(1, s).has_value(); });
  compare(35, "[a-z][a-z0-9_]{0,63}", {"price_ticks", "a", "a1"}, "az09_-A ",
          [](const std::string& s) { return JsonObject().insert(s, Json::integer(1)).has_value(); });
}

// Within the pattern only an impossible calendar day or an int64 overflow may fail.
TEST_CASE("occurred_at accepts the schema pattern and nothing else") {
  compare(36,
          "[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]\\.[0-9]{9}Z",
          {"2026-12-12T04:00:00.123456789Z", "1999-10-31T23:59:59.000000000Z"}, "0123456789-:TZ.+",
          [](const std::string& s) {
            const auto r = parse_occurred_at(s);
            if (r) HOLDS(s, format_occurred_at(*r) == s);
            return r || r.error() == Errc::E_FIELD_CALENDAR || r.error() == Errc::E_FIELD_RANGE;
          });
}

TEST_CASE("every day from 1970 to the int64 limit, counted one at a time") {
  std::int64_t day_count = 0;
  for (int year = 1970; year <= 2262; ++year) {
    for (int month = 1; month <= 12; ++month) {
      for (int day = 1; day <= days_in(year, month); ++day, ++day_count) {
        if (day_count > 106'750 || (month != 2 && month != 12 && rounds(10) == 1)) continue;
        const std::string date = date_text(year, month, day);
        const std::int64_t ns = day_count * 86'400'000'000'000 + 3'723'000'000'004;
        HOLDS(date, parse_occurred_at(date + "T01:02:03.000000004Z") == ns);
        HOLDS(date, format_occurred_at(ns) == date + "T01:02:03.000000004Z");
      }
    }
  }
  CHECK(day_count > 106'750);
}

TEST_CASE("business_date accepts exactly the days that exist") {
  std::size_t accepted = 0;
  for (const int year : {0, 1, 4, 100, 400, 1900, 1999, 2000, 2023, 2024, 2100, 9999}) {
    for (int month = 0; month <= 13; ++month) {
      for (int day = 0; day <= 32; ++day) {
        const std::string text = date_text(year, month, day);
        const bool in_pattern = month >= 1 && month <= 12 && day >= 1 && day <= 31;
        const bool exists = year > 0 && in_pattern && day <= days_in(year, month);
        const auto date = BusinessDate::parse(text);
        HOLDS(text, date.has_value() == exists);
        if (exists) {
          ++accepted;
          HOLDS(text, date->to_string() == text);
        } else {
          HOLDS(text, date.error() == (in_pattern ? Errc::E_FIELD_CALENDAR : Errc::E_FIELD_FORMAT));
        }
      }
    }
  }
  CHECK(accepted == 11 * 365 + 4);  // leap: 4, 400, 2000, 2024
}
