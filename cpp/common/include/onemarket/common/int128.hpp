// The only place that touches the compiler's 128-bit integers (ADR-0003
// section 6). Arithmetic is available only in checked form.
#pragma once

#include <array>
#include <compare>
#include <concepts>
#include <cstddef>
#include <cstdint>
#include <expected>
#include <limits>
#include <string>
#include <string_view>

#include <onemarket/common/error.hpp>

namespace onemarket::common {

__extension__ typedef __int128 RawInt128;
__extension__ typedef unsigned __int128 RawUint128;

class Int128 {
 public:
  constexpr Int128() noexcept = default;

  // 64-bit and smaller integers only. std::integral<__int128> differs between
  // libstdc++ and libc++ under -std=c++23, hence the size bound.
  template <std::integral T>
    requires(sizeof(T) <= 8 && !std::same_as<T, bool>)
  constexpr explicit Int128(T value) noexcept : raw_(value) {}

  [[nodiscard]] static constexpr Int128 max() noexcept { return Int128(Wrap{}, static_cast<RawInt128>(kMaxMagnitude)); }
  [[nodiscard]] static constexpr Int128 min() noexcept { return Int128(Wrap{}, -static_cast<RawInt128>(kMaxMagnitude) - 1); }

  [[nodiscard]] constexpr bool negative() const noexcept { return raw_ < 0; }
  [[nodiscard]] constexpr bool odd() const noexcept { return raw_ % 2 != 0; }

  friend constexpr bool operator==(Int128, Int128) noexcept = default;
  friend constexpr std::strong_ordering operator<=>(Int128 a, Int128 b) noexcept {
    return a.raw_ < b.raw_   ? std::strong_ordering::less
           : a.raw_ > b.raw_ ? std::strong_ordering::greater
                             : std::strong_ordering::equal;
  }

  [[nodiscard]] friend constexpr std::expected<Int128, Errc> checked_add(Int128 a, Int128 b) noexcept {
    RawInt128 out = 0;
    if (__builtin_add_overflow(a.raw_, b.raw_, &out)) {
      return std::unexpected(Errc::E_FP_OVERFLOW);
    }
    return Int128(Wrap{}, out);
  }

  [[nodiscard]] friend constexpr std::expected<Int128, Errc> checked_sub(Int128 a, Int128 b) noexcept {
    RawInt128 out = 0;
    if (__builtin_sub_overflow(a.raw_, b.raw_, &out)) {
      return std::unexpected(Errc::E_FP_OVERFLOW);
    }
    return Int128(Wrap{}, out);
  }

  // Works on magnitudes: clang lowers the signed 128-bit checked multiply to
  // __muloti4 on Linux arm64, and libgcc does not provide it.
  [[nodiscard]] friend constexpr std::expected<Int128, Errc> checked_mul(Int128 a, Int128 b) noexcept {
    RawUint128 magnitude = 0;
    if (__builtin_mul_overflow(a.magnitude(), b.magnitude(), &magnitude)) {
      return std::unexpected(Errc::E_FP_OVERFLOW);
    }
    return from_magnitude(magnitude, a.negative() != b.negative());
  }

  struct Division;
  // Truncates toward zero. The divisor must be at least 1 (E_FP_ARGUMENT), so
  // neither division by zero nor min / -1 can occur.
  friend constexpr std::expected<Division, Errc> divide(Int128 n, Int128 d) noexcept;

  template <std::integral T>
    requires(sizeof(T) <= 8 && !std::same_as<T, bool>)
  [[nodiscard]] constexpr std::expected<T, Errc> narrow() const noexcept {
    if (raw_ < std::numeric_limits<T>::min() || raw_ > std::numeric_limits<T>::max()) {
      return std::unexpected(Errc::E_FP_OVERFLOW);
    }
    return static_cast<T>(raw_);
  }

  // `digits` must be non-empty ASCII digits; callers check the grammar first.
  [[nodiscard]] static constexpr std::expected<Int128, Errc> from_digits(std::string_view digits,
                                                                         bool is_negative) noexcept {
    RawUint128 magnitude = 0;
    for (const char c : digits) {
      // Beyond this, one more digit exceeds both limits. It also keeps the next
      // line clear of 2^128; from_magnitude then checks the exact limit.
      if (magnitude > kMaxMagnitude / 10) {
        return std::unexpected(Errc::E_FP_OVERFLOW);
      }
      magnitude = magnitude * 10 + static_cast<unsigned>(c - '0');
    }
    return from_magnitude(magnitude, is_negative);
  }

  void append_to(std::string& out) const {
    std::array<char, 40> buffer{};  // sign and 39 digits
    std::size_t at = buffer.size();
    RawUint128 rest = magnitude();
    do {
      buffer[--at] = static_cast<char>('0' + static_cast<int>(rest % 10));
      rest /= 10;
    } while (rest != 0);
    if (negative()) {
      buffer[--at] = '-';
    }
    out.append(buffer.data() + at, buffer.size() - at);
  }

  [[nodiscard]] std::string to_string() const {
    std::string out;
    append_to(out);
    return out;
  }

 private:
  struct Wrap {};
  static constexpr RawUint128 kMaxMagnitude = ~RawUint128{0} >> 1;

  constexpr Int128(Wrap, RawInt128 raw) noexcept : raw_(raw) {}

  // Never negates in the signed type: -min() would overflow.
  [[nodiscard]] constexpr RawUint128 magnitude() const noexcept {
    const auto bits = static_cast<RawUint128>(raw_);
    return raw_ < 0 ? RawUint128{0} - bits : bits;
  }

  [[nodiscard]] static constexpr std::expected<Int128, Errc> from_magnitude(RawUint128 magnitude,
                                                                            bool is_negative) noexcept {
    if (magnitude > kMaxMagnitude + (is_negative ? 1 : 0)) {
      return std::unexpected(Errc::E_FP_OVERFLOW);
    }
    return Int128(Wrap{}, static_cast<RawInt128>(is_negative ? RawUint128{0} - magnitude : magnitude));
  }

  RawInt128 raw_ = 0;
};

struct Int128::Division {
  Int128 quotient;
  Int128 remainder;
};

[[nodiscard]] constexpr std::expected<Int128::Division, Errc> divide(Int128 n, Int128 d) noexcept {
  if (d.raw_ < 1) {
    return std::unexpected(Errc::E_FP_ARGUMENT);
  }
  return Int128::Division{Int128(Int128::Wrap{}, n.raw_ / d.raw_), Int128(Int128::Wrap{}, n.raw_ % d.raw_)};
}

}  // namespace onemarket::common
