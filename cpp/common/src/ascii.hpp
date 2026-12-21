// Locale-independent ASCII classes. Private to the library.
#pragma once

namespace onemarket::common {

[[nodiscard]] constexpr bool is_digit(char c) noexcept { return c >= '0' && c <= '9'; }
[[nodiscard]] constexpr bool is_lower(char c) noexcept { return c >= 'a' && c <= 'z'; }

}  // namespace onemarket::common
