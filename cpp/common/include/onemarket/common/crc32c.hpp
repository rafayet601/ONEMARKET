// CRC-32C, Castagnoli (ADR-0005 section 5). Detects accidents, not attackers.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <span>

namespace onemarket::common {

class Crc32c {
 public:
  constexpr Crc32c& update(std::span<const std::uint8_t> bytes) noexcept {
    for (const std::uint8_t byte : bytes) {
      state_ = kTable[(state_ ^ byte) & 0xff] ^ (state_ >> 8);
    }
    return *this;
  }
  [[nodiscard]] constexpr std::uint32_t value() const noexcept { return ~state_; }

 private:
  static constexpr std::array<std::uint32_t, 256> kTable = [] {
    std::array<std::uint32_t, 256> table{};
    for (std::uint32_t i = 0; i < 256; ++i) {
      std::uint32_t crc = i;
      for (int bit = 0; bit < 8; ++bit) {
        crc = (crc >> 1) ^ ((crc & 1) != 0 ? 0x82f63b78U : 0U);
      }
      table[i] = crc;
    }
    return table;
  }();

  std::uint32_t state_ = 0xffffffff;
};

[[nodiscard]] constexpr std::uint32_t crc32c(std::span<const std::uint8_t> bytes) noexcept {
  return Crc32c().update(bytes).value();
}

}  // namespace onemarket::common
