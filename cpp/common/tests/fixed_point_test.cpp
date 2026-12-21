#include <onemarket/common/fixed_point.hpp>

#include <limits>

#include "vectors.hpp"

using namespace onemarket::common;
using namespace vectors;

namespace {

constexpr std::int64_t kMin = std::numeric_limits<std::int64_t>::min();
constexpr std::int64_t kMax = std::numeric_limits<std::int64_t>::max();

std::string show(const std::expected<Int128, Errc>& r) { return r ? r->to_string() : std::string(error_name(r.error())); }
std::string show(const std::expected<WideMoneyMinor, Errc>& r) {
  return show(r.transform([](WideMoneyMinor v) { return v.value(); }));
}
template <class Unit>
std::string show(const std::expected<Count<Unit>, Errc>& r) {
  return show(r.transform([](Count<Unit> v) { return Int128(v.value()); }));
}

Int128 wide(Text text) {
  const bool negative = text.starts_with('-');
  const auto value = Int128::from_digits(text.substr(negative ? 1 : 0), negative).value();
  REQUIRE(value.to_string() == text);
  return value;
}

unsigned exponent(Text text) { return number<unsigned>(text); }
TickValueMinor tick_value(std::int64_t v) { return TickValueMinor::create(v).value(); }

template <class A, class B>
concept Addable = requires(A a, B b) { a + b; } || requires(A a, B b) { checked_add(a, b); };
template <class A, class B>
concept Comparable = requires(A a, B b) { a == b; };

}  // namespace

// ADR-0003 section 1: units do not mix and raw numbers do not convert.
static_assert(Addable<MoneyMinor, MoneyMinor>);
static_assert(!Addable<PriceTicks, MoneyMinor>);
static_assert(!Addable<PriceTicks, QtyUnits>);
static_assert(!Addable<MoneyMinor, WideMoneyMinor>);
static_assert(!Addable<MoneyMinor, std::int64_t>);
static_assert(!Comparable<PriceTicks, QtyUnits>);
static_assert(!std::is_convertible_v<std::int64_t, PriceTicks>);
static_assert(!std::is_convertible_v<PriceTicks, std::int64_t>);
static_assert(!std::is_constructible_v<PriceTicks, std::uint64_t>);
static_assert(!std::is_constructible_v<PriceTicks, bool>);
static_assert(!std::is_constructible_v<TickValueMinor, std::int64_t>);

// Row counts of fixed-point.v1.json, so that no case disappears unnoticed.
static_assert(std::size(kNotional) == 8);
static_assert(std::size(kRounding) == 17);
static_assert(std::size(kDecimal) == 26);
static_assert(std::size(kTicks) == 5);

TEST_CASE("notional vectors") {
  for (const NotionalRow& v : kNotional) {
    CAPTURE(v.price_ticks);
    CAPTURE(v.tick_value_minor);
    const auto wide = notional(PriceTicks(i64(v.price_ticks)), QtyUnits(i64(v.qty_units)), tick_value(i64(v.tick_value_minor)));
    CHECK(show(wide) == v.int128);
    CHECK(show(wide.and_then(&WideMoneyMinor::narrow)) == v.int64);
  }
}

TEST_CASE("rounding vectors, every mode") {
  std::size_t checked = 0;
  for (const RoundingRow& v : kRounding) {
    for (std::size_t i = 0; i < kRoundingModes.size(); ++i) {
      CAPTURE(v.n);
      CAPTURE(v.d);
      CAPTURE(kRoundingModes[i]);
      const auto mode = parse_rounding_mode(kRoundingModes[i]);
      REQUIRE(mode);
      CHECK(show(div_round(wide(v.n), wide(v.d), *mode)) == v.results[i]);
      ++checked;
    }
  }
  CHECK(checked == 17 * 6);
}

TEST_CASE("decimal vectors, and formatting back") {
  for (const DecimalRow& v : kDecimal) {
    CAPTURE(v.text);
    const unsigned places = exponent(v.minor_exponent);
    const auto minor = parse_money(v.text, places);
    CHECK(show(minor) == v.minor);
    if (minor) {
      const auto text = format_money(*minor, places);
      REQUIRE(text);
      CHECK(text->starts_with(v.text));  // only trailing zeros are added
      CHECK(parse_money(*text, places) == *minor);
    }
  }
}

TEST_CASE("decimal price vectors, and formatting back") {
  for (const TicksRow& v : kTicks) {
    CAPTURE(v.text);
    const auto tick = tick_value(i64(v.tick_value_minor));
    const auto price = parse_price(v.text, exponent(v.minor_exponent), tick);
    CHECK(show(price) == v.price_ticks);
    if (price) {
      CHECK(format_price(*price, exponent(v.minor_exponent), tick) == std::string(v.text));
    }
  }
}

TEST_CASE("checks run in the order of ADR-0003 section 5") {
  const auto parse = [](std::string_view text, unsigned places = 2) { return show(parse_money(text, places)); };
  CHECK(parse("-0.000") == "E_FP_SYNTAX");                      // before precision
  CHECK(parse("99999999999999999999.001") == "E_FP_PRECISION");  // before range
  CHECK(show(parse_price("92233720368547758.08", 2, tick_value(5))) == "E_FP_OVERFLOW");  // before off-tick
  CHECK(parse("-92233720368547758.08") == "-9223372036854775808");
  CHECK(parse("-92233720368547758.09") == "E_FP_OVERFLOW");
  CHECK(parse("92233720368547759") == "E_FP_OVERFLOW");
  CHECK(parse("1.0", 0) == "E_FP_PRECISION");
  CHECK(parse("12", 0) == "12");
  CHECK(parse("9.223372036854775807", 18) == "9223372036854775807");
  CHECK(parse("10", 18) == "E_FP_OVERFLOW");
  CHECK(parse("1", 19) == "E_FP_ARGUMENT");
  for (const std::string_view bad : {"-", ".", "-.5", "00", "-01", "1 ", "1.2.3", "--1", "1.-2", "\xd9\xa1", "1_000", "0x1"}) {
    CAPTURE(bad);
    CHECK(parse(bad) == "E_FP_SYNTAX");
  }
}

TEST_CASE("formatting always shows minor_exponent digits") {
  CHECK(format_money(MoneyMinor(0), 2) == "0.00");
  CHECK(format_money(MoneyMinor(-5), 2) == "-0.05");
  CHECK(format_money(MoneyMinor(-5), 0) == "-5");
  CHECK(format_money(MoneyMinor(kMin), 2) == "-92233720368547758.08");
  CHECK(format_money(MoneyMinor(kMin), 18) == "-9.223372036854775808");
  CHECK(format_money(MoneyMinor(1), 19).error() == Errc::E_FP_ARGUMENT);
  CHECK(format_price(PriceTicks(kMax), 2, tick_value(2)).error() == Errc::E_FP_OVERFLOW);
}

TEST_CASE("a minor exponent above 18 is reported before any other defect") {
  for (const unsigned places : {19U, std::numeric_limits<unsigned>::max()}) {
    CAPTURE(places);
    // Valid, then bad syntax, negative zero, too large, and more digits than any exponent allows.
    for (const std::string_view text : {"1", "", "1e2", "-0", "99999999999999999999", "0.12345678901234567890"}) {
      CAPTURE(text);
      CHECK(show(parse_money(text, places)) == "E_FP_ARGUMENT");
      CHECK(show(parse_price(text, places, tick_value(7))) == "E_FP_ARGUMENT");  // 1 is off tick as well
    }
    for (const std::int64_t value : {kMin, std::int64_t{0}, kMax}) {
      CAPTURE(value);
      CHECK(format_money(MoneyMinor(value), places).error() == Errc::E_FP_ARGUMENT);
      CHECK(format_price(PriceTicks(value), places, tick_value(1)).error() == Errc::E_FP_ARGUMENT);
      CHECK(format_price(PriceTicks(value), places, tick_value(2)).error() == Errc::E_FP_ARGUMENT);  // overflows at both ends
    }
  }
  CHECK(format_price(PriceTicks(kMax), 18, tick_value(2)).error() == Errc::E_FP_OVERFLOW);
  CHECK(format_price(PriceTicks(kMin), 18, tick_value(2)).error() == Errc::E_FP_OVERFLOW);
  CHECK(format_price(PriceTicks(kMax), 18, tick_value(1)) == "9.223372036854775807");
}

TEST_CASE("int128 limits") {
  const Int128 one(1);
  const Int128 minus_one(-1);
  CHECK(Int128::max().to_string() == "170141183460469231731687303715884105727");
  CHECK(Int128::min().to_string() == "-170141183460469231731687303715884105728");
  CHECK(show(checked_add(Int128::max(), one)) == "E_FP_OVERFLOW");
  CHECK(show(checked_sub(Int128::min(), one)) == "E_FP_OVERFLOW");
  CHECK(show(checked_sub(Int128(0), Int128::min())) == "E_FP_OVERFLOW");
  CHECK(show(checked_mul(Int128::min(), minus_one)) == "E_FP_OVERFLOW");
  CHECK(show(checked_mul(minus_one, Int128::min())) == "E_FP_OVERFLOW");
  CHECK(checked_mul(Int128::min(), one) == Int128::min());
  CHECK(checked_mul(Int128::min(), Int128(0)) == Int128(0));
  CHECK(show(Int128(std::numeric_limits<std::uint64_t>::max()).narrow<std::int64_t>().transform([](auto v) { return Int128(v); })) == "E_FP_OVERFLOW");
  CHECK(Int128(std::numeric_limits<std::uint64_t>::max()).narrow<std::uint64_t>() == std::numeric_limits<std::uint64_t>::max());
  CHECK(minus_one.narrow<std::uint64_t>().error() == Errc::E_FP_OVERFLOW);
}

TEST_CASE("div_round at the int128 limits and with a bad divisor or mode") {
  for (const Text name : kRoundingModes) {
    CAPTURE(name);
    const RoundingMode mode = parse_rounding_mode(name).value();
    CHECK(div_round(Int128::min(), Int128(1), mode) == Int128::min());
    CHECK(div_round(Int128::max(), Int128(1), mode) == Int128::max());
    CHECK(div_round(Int128::max(), Int128::max(), mode) == Int128(1));
    CHECK(div_round(Int128(1), Int128(0), mode).error() == Errc::E_FP_ARGUMENT);
    CHECK(div_round(Int128(1), Int128(-2), mode).error() == Errc::E_FP_ARGUMENT);
  }
  // abs(r) is max / 2 here, where 2 * abs(r) could not be formed for larger r.
  CHECK(div_round(Int128::min(), Int128::max(), RoundingMode::HalfUp) == Int128(-1));
  CHECK(div_round(Int128::min(), Int128::max(), RoundingMode::Floor) == Int128(-2));
  CHECK(div_round(checked_sub(Int128::max(), Int128(1)).value(), Int128::max(), RoundingMode::HalfEven) == Int128(1));
  CHECK(div_round(Int128(1), Int128(2), static_cast<RoundingMode>(99)).error() == Errc::E_FP_ARGUMENT);
  CHECK(parse_rounding_mode("half_up").error() == Errc::E_FP_ARGUMENT);
  CHECK(parse_rounding_mode("").error() == Errc::E_FP_ARGUMENT);
}

TEST_CASE("an unset or out-of-range rounding mode is refused by every function that takes one") {
  struct Config { RoundingMode mode; };
  const RoundingMode past_end = static_cast<RoundingMode>(static_cast<int>(RoundingMode::HalfEven) + 1);
  for (const RoundingMode mode : {RoundingMode{}, Config{}.mode, past_end, static_cast<RoundingMode>(-1),
                                  static_cast<RoundingMode>(99)}) {
    CAPTURE(static_cast<int>(mode));
    // Inexact, exact and zero: the mode matters even where it would change nothing.
    for (const int n : {7, -7, 6, 0}) {
      CAPTURE(n);
      CHECK(show(div_round(Int128(n), Int128(2), mode)) == "E_FP_ARGUMENT");
      CHECK(show(apply_rate(WideMoneyMinor(Int128(n)), RateBps(5000), mode)) == "E_FP_ARGUMENT");
      CHECK(show(apply_rate(WideMoneyMinor(Int128(n)), RatePpm(500'000), mode)) == "E_FP_ARGUMENT");
    }
    // A bad call is reported even where the product would overflow too.
    CHECK(show(apply_rate(WideMoneyMinor(Int128::max()), RateBps(2), mode)) == "E_FP_ARGUMENT");
    CHECK(show(apply_rate(WideMoneyMinor(Int128::min()), RatePpm(2), mode)) == "E_FP_ARGUMENT");
  }
}

// The last rounding vector rows, reached from the amount and the rate.
TEST_CASE("rates multiply before dividing") {
  const WideMoneyMinor amount{MoneyMinor(5212500)};
  CHECK(show(apply_rate(amount, RatePpm(225), RoundingMode::Down)) == "1172");
  CHECK(show(apply_rate(amount, RatePpm(225), RoundingMode::HalfEven)) == "1173");
  CHECK(show(apply_rate(amount, RateBps(10'000), RoundingMode::Up)) == "5212500");
  CHECK(show(apply_rate(WideMoneyMinor(Int128::max()), RateBps(2), RoundingMode::Down)) == "E_FP_OVERFLOW");
}

TEST_CASE("int64 counts are checked") {
  CHECK(show(checked_add(MoneyMinor(kMax), MoneyMinor(1))) == "E_FP_OVERFLOW");
  CHECK(show(checked_sub(QtyUnits(kMin), QtyUnits(1))) == "E_FP_OVERFLOW");
  CHECK(checked_add(PriceTicks(2), PriceTicks(3)) == PriceTicks(5));
  CHECK(TickValueMinor::create(0).error() == Errc::E_FP_ARGUMENT);
  CHECK(TickValueMinor::create(-1).error() == Errc::E_FP_ARGUMENT);
}

TEST_CASE("int64 count add and subtract at both ends of the range") {
  const auto check = []<class Unit>(Count<Unit>) {
    const auto add = [](std::int64_t a, std::int64_t b) { return show(checked_add(Count<Unit>(a), Count<Unit>(b))); };
    const auto sub = [](std::int64_t a, std::int64_t b) { return show(checked_sub(Count<Unit>(a), Count<Unit>(b))); };
    const std::string max = "9223372036854775807";
    const std::string min = "-9223372036854775808";

    // Above the maximum.
    CHECK(add(kMax, 1) == "E_FP_OVERFLOW");
    CHECK(add(1, kMax) == "E_FP_OVERFLOW");
    CHECK(add(kMax, kMax) == "E_FP_OVERFLOW");
    CHECK(sub(kMax, -1) == "E_FP_OVERFLOW");
    CHECK(sub(0, kMin) == "E_FP_OVERFLOW");
    CHECK(sub(kMax, kMin) == "E_FP_OVERFLOW");
    // Below the minimum.
    CHECK(add(kMin, -1) == "E_FP_OVERFLOW");
    CHECK(add(-1, kMin) == "E_FP_OVERFLOW");
    CHECK(add(kMin, kMin) == "E_FP_OVERFLOW");
    CHECK(sub(kMin, 1) == "E_FP_OVERFLOW");
    CHECK(sub(-2, kMax) == "E_FP_OVERFLOW");
    CHECK(sub(kMin, kMax) == "E_FP_OVERFLOW");
    // Exactly the maximum.
    CHECK(add(kMax - 1, 1) == max);
    CHECK(add(kMax, 0) == max);
    CHECK(sub(kMax - 1, -1) == max);
    CHECK(sub(-1, kMin) == max);
    // Exactly the minimum.
    CHECK(add(kMin + 1, -1) == min);
    CHECK(add(kMin, 0) == min);
    CHECK(sub(kMin + 1, 1) == min);
    CHECK(sub(-1, kMax) == min);
    // Opposite ends meet without overflow.
    CHECK(add(kMax, kMin) == "-1");
    CHECK(sub(kMin, kMin) == "0");
    CHECK(sub(kMax, kMax) == "0");
  };
  check(PriceTicks());
  check(QtyUnits());
  check(MoneyMinor());
}

TEST_CASE("money in different currencies does not mix") {
  const Currency bdt = Currency::parse("BDT").value();
  const Currency xts = Currency::parse("XTS").value();
  const Money a{WideMoneyMinor(MoneyMinor(1)), bdt};
  CHECK(checked_add(a, a) == Money{WideMoneyMinor(MoneyMinor(2)), bdt});
  CHECK(checked_sub(a, a) == Money{WideMoneyMinor(MoneyMinor(0)), bdt});
  CHECK(checked_add(a, Money{a.amount, xts}).error() == Errc::E_FP_CURRENCY);
  CHECK(checked_sub(a, Money{a.amount, xts}).error() == Errc::E_FP_CURRENCY);
  for (const std::string_view bad : {"", "BD", "BDTX", "bdt", "B T"}) {
    CHECK(Currency::parse(bad).error() == Errc::E_FP_CURRENCY);
  }
}

TEST_CASE("invalid rounding arguments and currency codes") {
  static_assert(std::size(kRoundErrors) == 4 && std::size(kCurrencies) == 9);
  for (const auto& v : kRoundErrors) {
    const auto result = parse_rounding_mode(v.mode).and_then(
        [&](RoundingMode mode) { return div_round(wide(v.n), wide(v.d), mode); });
    REQUIRE_FALSE(result);
    CHECK(error_name(result.error()) == v.error);
  }
  for (const auto& v : kCurrencies) {
    const auto result = Currency::parse(v.text);
    CHECK(result.has_value() == v.error.empty());
    if (!result) CHECK(error_name(result.error()) == v.error);
  }
}
