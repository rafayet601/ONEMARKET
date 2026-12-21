// Prices, quantities, money and rounding (ADR-0003). Every operation is checked
// and reports E_FP_OVERFLOW instead of wrapping or saturating.
#pragma once

#include <array>
#include <compare>
#include <concepts>
#include <cstdint>
#include <expected>
#include <string>
#include <string_view>

#include <onemarket/common/error.hpp>
#include <onemarket/common/int128.hpp>

namespace onemarket::common {

// An int64 count of one unit. Only values of the same unit can be combined.
// Constructible from signed integers only, so neither a fraction nor an
// out-of-range uint64 converts silently.
template <class Unit>
class Count {
 public:
  constexpr Count() noexcept = default;

  template <std::signed_integral T>
    requires(sizeof(T) >= sizeof(int) && sizeof(T) <= 8)
  constexpr explicit Count(T value) noexcept : value_(value) {}

  [[nodiscard]] constexpr std::int64_t value() const noexcept { return value_; }
  friend constexpr auto operator<=>(Count, Count) noexcept = default;

  [[nodiscard]] friend constexpr std::expected<Count, Errc> checked_add(Count a, Count b) noexcept {
    std::int64_t out = 0;
    if (__builtin_add_overflow(a.value_, b.value_, &out)) {
      return std::unexpected(Errc::E_FP_OVERFLOW);
    }
    return Count(out);
  }

  [[nodiscard]] friend constexpr std::expected<Count, Errc> checked_sub(Count a, Count b) noexcept {
    std::int64_t out = 0;
    if (__builtin_sub_overflow(a.value_, b.value_, &out)) {
      return std::unexpected(Errc::E_FP_OVERFLOW);
    }
    return Count(out);
  }

 private:
  std::int64_t value_ = 0;
};

using PriceTicks = Count<struct PriceTicksUnit>;
using QtyUnits = Count<struct QtyUnitsUnit>;
using MoneyMinor = Count<struct MoneyMinorUnit>;
using RateBps = Count<struct RateBpsUnit>;  // numerator over 10,000
using RatePpm = Count<struct RatePpmUnit>;  // numerator over 1,000,000

// Minor units per tick per unit of quantity. At least 1 by construction.
class TickValueMinor {
 public:
  [[nodiscard]] static constexpr std::expected<TickValueMinor, Errc> create(std::int64_t value) noexcept {
    if (value < 1) {
      return std::unexpected(Errc::E_FP_ARGUMENT);
    }
    return TickValueMinor(value);
  }
  [[nodiscard]] constexpr std::int64_t value() const noexcept { return value_; }
  friend constexpr auto operator<=>(TickValueMinor, TickValueMinor) noexcept = default;

 private:
  constexpr explicit TickValueMinor(std::int64_t value) noexcept : value_(value) {}
  std::int64_t value_;
};

// int128 money: notionals, sums and other intermediates.
class WideMoneyMinor {
 public:
  constexpr WideMoneyMinor() noexcept = default;
  constexpr explicit WideMoneyMinor(Int128 value) noexcept : value_(value) {}
  constexpr explicit WideMoneyMinor(MoneyMinor value) noexcept : value_(value.value()) {}

  [[nodiscard]] constexpr Int128 value() const noexcept { return value_; }
  friend constexpr auto operator<=>(WideMoneyMinor, WideMoneyMinor) noexcept = default;

  [[nodiscard]] constexpr std::expected<MoneyMinor, Errc> narrow() const noexcept {
    return value_.narrow<std::int64_t>().transform([](std::int64_t v) { return MoneyMinor(v); });
  }
  [[nodiscard]] friend constexpr std::expected<WideMoneyMinor, Errc> checked_add(WideMoneyMinor a,
                                                                               WideMoneyMinor b) noexcept {
    return checked_add(a.value_, b.value_).transform([](Int128 v) { return WideMoneyMinor(v); });
  }
  [[nodiscard]] friend constexpr std::expected<WideMoneyMinor, Errc> checked_sub(WideMoneyMinor a,
                                                                               WideMoneyMinor b) noexcept {
    return checked_sub(a.value_, b.value_).transform([](Int128 v) { return WideMoneyMinor(v); });
  }

 private:
  Int128 value_;
};

// Three uppercase ASCII letters.
class Currency {
 public:
  [[nodiscard]] static constexpr std::expected<Currency, Errc> parse(std::string_view text) noexcept {
    if (text.size() != 3) {
      return std::unexpected(Errc::E_FP_CURRENCY);
    }
    Currency out;
    for (std::size_t i = 0; i < 3; ++i) {
      if (text[i] < 'A' || text[i] > 'Z') {
        return std::unexpected(Errc::E_FP_CURRENCY);
      }
      out.code_[i] = text[i];
    }
    return out;
  }
  [[nodiscard]] constexpr std::string_view code() const noexcept { return {code_.data(), code_.size()}; }
  friend constexpr bool operator==(const Currency&, const Currency&) noexcept = default;

 private:
  constexpr Currency() noexcept = default;
  std::array<char, 3> code_{};
};

// Money whose currency is data. Mixing currencies is E_FP_CURRENCY.
struct Money {
  WideMoneyMinor amount;
  Currency currency;
  friend constexpr bool operator==(const Money&, const Money&) noexcept = default;
};
[[nodiscard]] std::expected<Money, Errc> checked_add(const Money& a, const Money& b) noexcept;
[[nodiscard]] std::expected<Money, Errc> checked_sub(const Money& a, const Money& b) noexcept;

// price_ticks * qty_units * tick_value_minor. Exact, never rounded.
[[nodiscard]] std::expected<WideMoneyMinor, Errc> notional(PriceTicks price, QtyUnits qty,
                                                          TickValueMinor tick_value) noexcept;

// 0 is not a mode, so a forgotten one is E_FP_ARGUMENT and not a silent DOWN.
enum class RoundingMode { Down = 1, Up, Floor, Ceiling, HalfUp, HalfEven };

// Exact rule-pack spellings: DOWN, UP, FLOOR, CEILING, HALF_UP, HALF_EVEN.
[[nodiscard]] std::expected<RoundingMode, Errc> parse_rounding_mode(std::string_view text) noexcept;

// The only division. Requires d > 0. There is deliberately no default mode. Here
// and in apply_rate an unset or unknown mode is E_FP_ARGUMENT before any overflow.
[[nodiscard]] std::expected<Int128, Errc> div_round(Int128 n, Int128 d, RoundingMode mode) noexcept;

// amount * rate / scale, multiplying first.
[[nodiscard]] std::expected<WideMoneyMinor, Errc> apply_rate(WideMoneyMinor amount, RateBps rate,
                                                            RoundingMode mode) noexcept;
[[nodiscard]] std::expected<WideMoneyMinor, Errc> apply_rate(WideMoneyMinor amount, RatePpm rate,
                                                            RoundingMode mode) noexcept;

// 10^18 is the largest power of ten that an int64 holds.
inline constexpr unsigned kMaxMinorExponent = 18;

// Decimal text, for human-facing edges only (ADR-0003 section 5). A minor_exponent
// above 18 is E_FP_ARGUMENT, whatever else is wrong.
[[nodiscard]] std::expected<MoneyMinor, Errc> parse_money(std::string_view text, unsigned minor_exponent) noexcept;
[[nodiscard]] std::expected<PriceTicks, Errc> parse_price(std::string_view text, unsigned minor_exponent,
                                                         TickValueMinor tick_value) noexcept;
[[nodiscard]] std::expected<std::string, Errc> format_money(MoneyMinor amount, unsigned minor_exponent);
[[nodiscard]] std::expected<std::string, Errc> format_price(PriceTicks price, unsigned minor_exponent,
                                                           TickValueMinor tick_value);

}  // namespace onemarket::common
