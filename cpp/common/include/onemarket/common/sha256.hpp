// SHA-256 (FIPS 180-4). Not constant time; used for content hashes, not secrets.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <expected>
#include <span>
#include <string>
#include <string_view>

#include <onemarket/common/error.hpp>

namespace onemarket::common {

using Digest = std::array<std::uint8_t, 32>;

class Sha256 {
 public:
  Sha256& update(std::span<const std::uint8_t> bytes) noexcept;
  Sha256& update(std::string_view bytes) noexcept;
  // LE64(x) of ADR-0002 and ADR-0005.
  Sha256& update_le64(std::uint64_t value) noexcept;

  // Pads and returns the digest. The object must not be used afterwards.
  [[nodiscard]] Digest finish() noexcept;

 private:
  void compress(std::span<const std::uint8_t, 64> block) noexcept;

  std::array<std::uint32_t, 8> state_{0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                                      0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
  std::array<std::uint8_t, 64> buffer_{};
  std::uint64_t length_ = 0;  // bytes; length_ % 64 of them are in buffer_
};

[[nodiscard]] Digest sha256(std::string_view bytes) noexcept;
[[nodiscard]] Digest sha256(std::span<const std::uint8_t> bytes) noexcept;

[[nodiscard]] std::string to_hex(std::span<const std::uint8_t> bytes);  // lowercase

// "sha256:" and 64 lowercase hex digits (ADR-0004). Otherwise E_FIELD_FORMAT.
[[nodiscard]] std::expected<Digest, Errc> parse_rule_set_id(std::string_view text) noexcept;
[[nodiscard]] std::string format_rule_set_id(const Digest& digest);

}  // namespace onemarket::common
