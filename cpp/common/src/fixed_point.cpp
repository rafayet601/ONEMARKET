#include <onemarket/common/fixed_point.hpp>

#include "ascii.hpp"

namespace onemarket::common {
namespace {

constexpr std::unexpected<Errc> fail(Errc code) noexcept { return std::unexpected(code); }

std::expected<WideMoneyMinor, Errc> scale(WideMoneyMinor amount, std::int64_t rate, int denominator,
                                          RoundingMode mode) noexcept {
  // div_round checks this too, but only after the product has not overflowed.
  if (mode < RoundingMode::Down || mode > RoundingMode::HalfEven) {
    return fail(Errc::E_FP_ARGUMENT);
  }
  return checked_mul(amount.value(), Int128(rate))
      .and_then([&](Int128 n) { return div_round(n, Int128(denominator), mode); })
      .transform([](Int128 v) { return WideMoneyMinor(v); });
}

}  // namespace

std::expected<Money, Errc> checked_add(const Money& a, const Money& b) noexcept {
  if (a.currency != b.currency) {
    return fail(Errc::E_FP_CURRENCY);
  }
  return checked_add(a.amount, b.amount).transform([&](WideMoneyMinor v) { return Money{v, a.currency}; });
}

std::expected<Money, Errc> checked_sub(const Money& a, const Money& b) noexcept {
  if (a.currency != b.currency) {
    return fail(Errc::E_FP_CURRENCY);
  }
  return checked_sub(a.amount, b.amount).transform([&](WideMoneyMinor v) { return Money{v, a.currency}; });
}

std::expected<WideMoneyMinor, Errc> notional(PriceTicks price, QtyUnits qty, TickValueMinor tick_value) noexcept {
  return checked_mul(Int128(price.value()), Int128(qty.value()))
      .and_then([&](Int128 product) { return checked_mul(product, Int128(tick_value.value())); })
      .transform([](Int128 v) { return WideMoneyMinor(v); });
}

std::expected<RoundingMode, Errc> parse_rounding_mode(std::string_view text) noexcept {
  if (text == "DOWN") return RoundingMode::Down;
  if (text == "UP") return RoundingMode::Up;
  if (text == "FLOOR") return RoundingMode::Floor;
  if (text == "CEILING") return RoundingMode::Ceiling;
  if (text == "HALF_UP") return RoundingMode::HalfUp;
  if (text == "HALF_EVEN") return RoundingMode::HalfEven;
  return fail(Errc::E_FP_ARGUMENT);
}

std::expected<Int128, Errc> div_round(Int128 n, Int128 d, RoundingMode mode) noexcept {
  const auto division = divide(n, d);
  if (!division) {
    return fail(division.error());
  }
  const auto [q, r] = *division;

  // abs(r) < d, so neither the magnitude nor d - abs(r) can overflow.
  const Int128 zero;
  const Int128 abs_r = r.negative() ? checked_sub(zero, r).value_or(zero) : r;
  const Int128 rest = checked_sub(d, abs_r).value_or(zero);

  bool away = false;
  switch (mode) {
    case RoundingMode::Down: break;
    case RoundingMode::Up: away = r != zero; break;
    case RoundingMode::Floor: away = r != zero && n.negative(); break;
    case RoundingMode::Ceiling: away = r != zero && !n.negative(); break;
    case RoundingMode::HalfUp: away = abs_r >= rest; break;
    case RoundingMode::HalfEven: away = abs_r > rest || (abs_r == rest && q.odd()); break;
    default: return fail(Errc::E_FP_ARGUMENT);
  }
  if (!away) {
    return q;
  }
  // The sign comes from n because q can be 0.
  return n.negative() ? checked_sub(q, Int128(1)) : checked_add(q, Int128(1));
}

std::expected<WideMoneyMinor, Errc> apply_rate(WideMoneyMinor amount, RateBps rate, RoundingMode mode) noexcept {
  return scale(amount, rate.value(), 10'000, mode);
}

std::expected<WideMoneyMinor, Errc> apply_rate(WideMoneyMinor amount, RatePpm rate, RoundingMode mode) noexcept {
  return scale(amount, rate.value(), 1'000'000, mode);
}

std::expected<MoneyMinor, Errc> parse_money(std::string_view text, unsigned minor_exponent) noexcept {
  if (minor_exponent > kMaxMinorExponent) {
    return fail(Errc::E_FP_ARGUMENT);
  }

  // 1. Grammar, including negative zero.
  const bool negative = text.starts_with('-');
  if (negative) {
    text.remove_prefix(1);
  }
  std::size_t whole = 0;
  bool all_zero = true;
  while (whole < text.size() && is_digit(text[whole])) {
    all_zero = all_zero && text[whole] == '0';
    ++whole;
  }
  if (whole == 0 || (whole > 1 && text[0] == '0')) {
    return fail(Errc::E_FP_SYNTAX);
  }
  std::string_view fraction;
  if (whole < text.size()) {
    fraction = text.substr(whole + 1);
    if (text[whole] != '.' || fraction.empty()) {
      return fail(Errc::E_FP_SYNTAX);
    }
    for (const char c : fraction) {
      if (!is_digit(c)) {
        return fail(Errc::E_FP_SYNTAX);
      }
      all_zero = all_zero && c == '0';
    }
  }
  if (negative && all_zero) {
    return fail(Errc::E_FP_SYNTAX);
  }

  // 2. Precision.
  if (fraction.size() > minor_exponent) {
    return fail(Errc::E_FP_PRECISION);
  }

  // 3. Range. Accumulates with the final sign so that the int64 minimum parses.
  std::int64_t minor = 0;
  const auto push = [&](char c) {
    const std::int64_t digit = c - '0';
    return !__builtin_mul_overflow(minor, std::int64_t{10}, &minor) &&
           !__builtin_add_overflow(minor, negative ? -digit : digit, &minor);
  };
  for (const char c : text.substr(0, whole)) {
    if (!push(c)) return fail(Errc::E_FP_OVERFLOW);
  }
  for (std::size_t i = 0; i < minor_exponent; ++i) {
    if (!push(i < fraction.size() ? fraction[i] : '0')) return fail(Errc::E_FP_OVERFLOW);
  }
  return MoneyMinor(minor);
}

std::expected<PriceTicks, Errc> parse_price(std::string_view text, unsigned minor_exponent,
                                           TickValueMinor tick_value) noexcept {
  const auto minor = parse_money(text, minor_exponent);
  if (!minor) {
    return fail(minor.error());
  }
  if (minor->value() % tick_value.value() != 0) {
    return fail(Errc::E_FP_OFF_TICK);
  }
  return PriceTicks(minor->value() / tick_value.value());
}

std::expected<std::string, Errc> format_money(MoneyMinor amount, unsigned minor_exponent) {
  if (minor_exponent > kMaxMinorExponent) {
    return fail(Errc::E_FP_ARGUMENT);
  }
  std::string out = std::to_string(amount.value());
  const std::size_t sign = amount.value() < 0 ? 1 : 0;
  if (out.size() - sign <= minor_exponent) {
    out.insert(sign, minor_exponent + 1 - (out.size() - sign), '0');
  }
  if (minor_exponent > 0) {
    out.insert(out.size() - minor_exponent, 1, '.');
  }
  return out;
}

std::expected<std::string, Errc> format_price(PriceTicks price, unsigned minor_exponent, TickValueMinor tick_value) {
  // format_money checks this too, but only after the product has not overflowed.
  if (minor_exponent > kMaxMinorExponent) {
    return fail(Errc::E_FP_ARGUMENT);
  }
  std::int64_t minor = 0;
  if (__builtin_mul_overflow(price.value(), tick_value.value(), &minor)) {
    return fail(Errc::E_FP_OVERFLOW);
  }
  return format_money(MoneyMinor(minor), minor_exponent);
}

}  // namespace onemarket::common
