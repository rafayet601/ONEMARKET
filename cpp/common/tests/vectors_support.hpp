// Row types of the generated vectors.hpp, and conversions that do not depend on
// the library under test.
#pragma once

#include <doctest/doctest.h>

#include <array>
#include <charconv>
#include <cstddef>
#include <cstdint>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace vectors {

using Text = std::string_view;

struct CurrencyRow { Text text, error; };
struct RoundError { Text n, d, mode, error; };
struct DurableMark { Text seq, chain, hex; };
struct MarkReject { Text name, defect, hex; };
struct JsonAccept { Text name, input_hex, input, canonical_hex, canonical, sha256; };
struct JsonReject { Text name, input_hex, error; };
struct NotionalRow { Text price_ticks, qty_units, tick_value_minor, int128, int64; };
struct RoundingRow { Text n, d; std::array<Text, 6> results; };  // in kRoundingModes order
struct DecimalRow { Text text, minor_exponent, minor; };
struct TicksRow { Text text, minor_exponent, tick_value_minor, price_ticks; };
struct Distribution {
  Text call, seed, purpose;
  std::array<Text, 4> args;
  std::size_t nargs;
  std::array<Text, 8> values;
  std::size_t count;
  Text draws;
};
struct DistributionError { Text call; std::array<Text, 4> args; std::size_t nargs; Text error; };
struct PrngStream { Text master_seed, purpose; std::array<Text, 4> state_hex; std::array<Text, 5> outputs; };
struct PrngBounded { Text master_seed, purpose, n; std::array<Text, 8> values; Text draws_consumed; };
struct PrngShuffle { Text master_seed, purpose, n; std::array<Text, 10> result; };
struct UuidRow { Text domain, source, seq, logical_time_ns, uuid; };
struct JournalRecord { Text record_type, local_seq, logical_time_ns, writer_epoch, payload, payload_len, crc32c, record_sha256; };
struct JournalSegment { Text capacity, used_in_last, journal_hash, file, sha256, prefix_hex; };
struct HashedText { Text text, hash; };
struct Sample { Text file, expect, rejected_by, error, sha256, bytes; };

// The whole text must be one integer of type T.
template <class T>
T number(Text text, int base = 10) {
  T out{};
  const auto [end, error] = std::from_chars(text.data(), text.data() + text.size(), out, base);
  CAPTURE(text);
  REQUIRE(error == std::errc{});
  REQUIRE(end == text.data() + text.size());
  return out;
}
inline std::int64_t i64(Text text) { return number<std::int64_t>(text); }
inline std::uint64_t u64(Text text) { return number<std::uint64_t>(text); }

inline std::string unhex(Text hex) {
  REQUIRE(hex.size() % 2 == 0);
  std::string out;
  for (std::size_t i = 0; i < hex.size(); i += 2) {
    out.push_back(static_cast<char>(number<unsigned>(hex.substr(i, 2), 16)));
  }
  return out;
}

inline std::vector<std::uint8_t> bytes(Text text) { return {text.begin(), text.end()}; }

// Iterations of a property loop. gcc's ASan checks stack use after return by
// default, which makes calls about 100 times slower, so it gets a tenth.
consteval std::size_t rounds(std::size_t full) {
#if defined(__SANITIZE_ADDRESS__) && !defined(__clang__)
  return full / 10;
#else
  return full;
#endif
}

// REQUIRE for property loops: free when it holds. `context` is evaluated only on
// failure.
#define HOLDS(context, ...)                                     \
  do {                                                          \
    if (!(__VA_ARGS__)) FAIL(#__VA_ARGS__ " for " << (context)); \
  } while (false)

// splitmix64: a generator for test data that shares nothing with Prng.
class TestRandom {
 public:
  explicit TestRandom(std::uint64_t seed) : state_(seed) {}
  std::uint64_t next() {
    std::uint64_t z = (state_ += 0x9e3779b97f4a7c15);
    z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9;
    z = (z ^ (z >> 27)) * 0x94d049bb133111eb;
    return z ^ (z >> 31);
  }
  // In [0, n). The slight bias does not matter here.
  std::size_t below(std::size_t n) { return static_cast<std::size_t>(next() % n); }
  template <class C>
  auto pick(const C& items) { return items[below(std::size(items))]; }

 private:
  std::uint64_t state_;
};

}  // namespace vectors
