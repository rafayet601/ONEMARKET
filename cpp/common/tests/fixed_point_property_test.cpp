// Int128, rounding and notional against the Wide oracle.
#include <onemarket/common/fixed_point.hpp>

#include "vectors_support.hpp"
#include "wide_oracle.hpp"

using namespace onemarket::common;
using vectors::rounds;
using vectors::TestRandom;

namespace {

const Wide kLow = -Wide::power_of_two(127);
const Wide kHigh = Wide::power_of_two(127) - Wide::parse("1");

// What a checked operation must return for an exact result.
std::string in_range(const Wide& exact) {
  return kLow <= exact && exact <= kHigh ? exact.to_string() : "E_FP_OVERFLOW";
}
std::string show(const std::expected<Int128, Errc>& r) { return r ? r->to_string() : std::string(error_name(r.error())); }

Int128 parse(const Wide& value) {
  const std::string text = value.to_string();
  return Int128::from_digits(std::string_view(text).substr(value.negative() ? 1 : 0), value.negative()).value();
}

const Wide& power(std::size_t exponent) {
  static const std::vector<Wide> table = [] {
    std::vector<Wide> out{Wide::parse("1")};
    while (out.size() <= 128) out.push_back(out.back() + out.back());
    return out;
  }();
  return table[exponent];
}

// A random bit width, often a power of two, give or take one, and any sign.
Wide operand(TestRandom& random) {
  const std::size_t bits = random.below(128);
  Wide out = power(bits);
  if (random.below(3) != 0) {
    Wide low;
    for (std::size_t done = 0; done < bits;) {
      const std::size_t take = std::min<std::size_t>(32, bits - done);
      low = low * power(take) + Wide::parse(std::to_string(random.next() >> (64 - take)));
      done += take;
    }
    out = out + low;
  }
  out = out + Wide::parse(std::to_string(random.below(3))) - Wide::parse("1");
  if (random.below(2) == 0) out = -out;
  return out < kLow ? kLow : kHigh < out ? kHigh : out;
}

// The definition of each mode: where x * d may lie relative to n.
bool rounds_correctly(RoundingMode mode, const Wide& n, const Wide& d, const Wide& x) {
  const Wide product = x * d;
  const Wide distance = (n - product).abs();
  const Wide twice = distance + distance;
  const bool exact = product == n;
  if (d <= distance) return false;
  switch (mode) {
    case RoundingMode::Down: return product.abs() <= n.abs();
    case RoundingMode::Up: return n.abs() <= product.abs();
    case RoundingMode::Floor: return product <= n;
    case RoundingMode::Ceiling: return n <= product;
    case RoundingMode::HalfUp: return exact || twice < d || (twice == d && n.abs() < product.abs());
    case RoundingMode::HalfEven: return exact || twice < d || (twice == d && !x.odd());
  }
  return false;
}

constexpr std::array kModes = {RoundingMode::Down,    RoundingMode::Up,     RoundingMode::Floor,
                               RoundingMode::Ceiling, RoundingMode::HalfUp, RoundingMode::HalfEven};

}  // namespace

TEST_CASE("the oracle reproduces published constants") {
  CHECK(Wide::power_of_two(127).to_string() == "170141183460469231731687303715884105728");
  CHECK((kLow * kLow).to_string() == "28948022309329048855892746252171976963317496166410141009864396001978282409984");
  CHECK((Wide::parse("-1000000000") + Wide::parse("1")).to_string() == "-999999999");
}

TEST_CASE("int128 add, subtract, multiply, compare and text match the oracle") {
  TestRandom random(1);
  std::size_t overflows = 0;
  for (std::size_t i = 0; i < rounds(20'000); ++i) {
    const Wide a = operand(random);
    const Wide b = operand(random);
    const Int128 x = parse(a);
    const Int128 y = parse(b);
    const auto at = [&] { return a.to_string() + " and " + b.to_string(); };
    HOLDS(at(), x.to_string() == a.to_string());
    HOLDS(at(), x.negative() == a.negative());
    HOLDS(at(), x.odd() == a.odd());
    HOLDS(at(), show(checked_add(x, y)) == in_range(a + b));
    HOLDS(at(), show(checked_sub(x, y)) == in_range(a - b));
    HOLDS(at(), show(checked_mul(x, y)) == in_range(a * b));
    HOLDS(at(), (x < y) == (a < b));
    HOLDS(at(), (x == y) == (a == b));
    if (!checked_mul(x, y)) ++overflows;
  }
  CHECK(overflows > rounds(2'000));
  CHECK(overflows < rounds(18'000));
}

TEST_CASE("text parsing overflows exactly outside int128") {
  TestRandom random(2);
  for (std::size_t i = 0; i < rounds(5'000); ++i) {
    Wide value = operand(random) * Wide::parse(std::to_string(1 + random.below(3)));
    const std::string text = value.to_string();
    HOLDS(text, show(Int128::from_digits(std::string_view(text).substr(value.negative() ? 1 : 0), value.negative())) ==
            in_range(value));
  }
}

TEST_CASE("division: n == q * d + r, abs(r) < d, r has the sign of n") {
  TestRandom random(3);
  for (std::size_t i = 0; i < rounds(10'000); ++i) {
    const Wide n = operand(random);
    Wide d = operand(random).abs();
    if (d == Wide() || kHigh < d) d = Wide::parse("1");
    const auto at = [&] { return n.to_string() + " / " + d.to_string(); };
    const auto result = divide(parse(n), parse(d));
    HOLDS(at(), result);
    const Wide q = Wide::parse(result->quotient.to_string());
    const Wide r = Wide::parse(result->remainder.to_string());
    HOLDS(at(), q * d + r == n);
    HOLDS(at(), r.abs() < d);
    HOLDS(at(), (r == Wide() || r.negative() == n.negative()));
  }
}

TEST_CASE("rounding meets the definition of each mode") {
  TestRandom random(4);
  std::size_t ties = 0;
  for (std::size_t i = 0; i < rounds(12'000); ++i) {
    Wide n = operand(random);
    Wide d = operand(random).abs();
    if (i % 2 == 0) {  // small values reach ties and exact results
      n = Wide::parse(std::to_string(random.below(201))) - Wide::parse("100");
      d = Wide::parse(std::to_string(1 + random.below(12)));
    } else if (i % 4 == 1) {  // ties at full width: d even, n an odd multiple of d / 2
      const Wide half = power(random.below(120));
      d = half + half;
      n = half * Wide::parse(std::to_string(2 * random.below(60) + 1));
      if (random.below(2) == 0) n = -n;
    }
    if (d == Wide() || kHigh < d) d = Wide::parse("1");
    const auto at = [&] { return n.to_string() + " / " + d.to_string(); };
    for (const RoundingMode mode : kModes) {
      const auto x = div_round(parse(n), parse(d), mode);
      HOLDS(at(), x);
      const Wide value = Wide::parse(x->to_string());
      HOLDS(at(), rounds_correctly(mode, n, d, value));
      const Wide distance = (n - value * d).abs();
      if (mode == RoundingMode::HalfEven && distance + distance == d) ++ties;
    }
    // Mirror identities: they tie the modes to each other across the sign.
    if (n != kLow) {
      const auto negated = [](const std::expected<Int128, Errc>& v) { return checked_sub(Int128(0), v.value()).value(); };
      const Int128 m = parse(-n);
      HOLDS(at(), div_round(parse(n), parse(d), RoundingMode::Floor) == negated(div_round(m, parse(d), RoundingMode::Ceiling)));
      for (const RoundingMode mode : {RoundingMode::Down, RoundingMode::Up, RoundingMode::HalfUp, RoundingMode::HalfEven}) {
        HOLDS(at(), div_round(parse(n), parse(d), mode) == negated(div_round(m, parse(d), mode)));
      }
    }
  }
  CHECK(ties > rounds(1'000));
}

TEST_CASE("notional is the exact product or an overflow, and narrows only when it fits") {
  TestRandom random(5);
  const auto count = [&] { return static_cast<std::int64_t>(random.next()) >> random.below(64); };
  const Wide low64 = -Wide::power_of_two(63);
  const Wide high64 = Wide::power_of_two(63) - Wide::parse("1");
  std::size_t overflows = 0;
  std::size_t narrowed = 0;
  for (std::size_t i = 0; i < rounds(20'000); ++i) {
    const std::int64_t price = count();
    const std::int64_t qty = count();
    const std::int64_t tick = (count() & 0x7fffffffffffffff) | 1;
    const Wide exact = Wide::parse(std::to_string(price)) * Wide::parse(std::to_string(qty)) * Wide::parse(std::to_string(tick));
    const auto result = notional(PriceTicks(price), QtyUnits(qty), TickValueMinor::create(tick).value());
    HOLDS(exact.to_string(), show(result.transform([](WideMoneyMinor v) { return v.value(); })) == in_range(exact));
    if (!result) {
      ++overflows;
      continue;
    }
    const auto narrow = result->narrow();
    HOLDS(exact.to_string(), narrow.has_value() == (low64 <= exact && exact <= high64));
    if (narrow) {
      ++narrowed;
      HOLDS(exact.to_string(), std::to_string(narrow->value()) == exact.to_string());
    }
  }
  CHECK(overflows > rounds(500));
  CHECK(narrowed > rounds(500));
}

TEST_CASE("decimal text round trip at every exponent") {
  TestRandom random(6);
  for (std::size_t i = 0; i < rounds(20'000); ++i) {
    const std::int64_t minor = static_cast<std::int64_t>(random.next()) >> random.below(64);
    const auto places = static_cast<unsigned>(random.below(kMaxMinorExponent + 1));
    const auto at = [&] { return std::to_string(minor) + " at " + std::to_string(places); };
    const std::string text = format_money(MoneyMinor(minor), places).value();
    const std::size_t dot = text.find('.');
    HOLDS(at(), (dot == std::string::npos ? 0 : text.size() - dot - 1) == places);
    std::string digits = text;
    std::erase(digits, '.');
    HOLDS(at(), Wide::parse(digits) == Wide::parse(std::to_string(minor)));
    HOLDS(at(), parse_money(text, places) == MoneyMinor(minor));
  }
}
