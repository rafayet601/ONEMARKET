// Deterministic UUIDv7 (ADR-0002 section 5). For DEV and SIM only: seeded IDs
// are predictable and must never act as a secret. An ID is never sequencing,
// ordering or deduplication authority; use source_seq.
#pragma once

#include <array>
#include <cstdint>
#include <expected>
#include <string>
#include <string_view>

#include <onemarket/common/error.hpp>
#include <onemarket/common/sha256.hpp>

namespace onemarket::common {

class UuidV7 {
 public:
  // Lowercase 8-4-4-4-12 with version 7 and the RFC variant, else E_FIELD_FORMAT.
  [[nodiscard]] static std::expected<UuidV7, Errc> parse(std::string_view text) noexcept;
  [[nodiscard]] std::string to_string() const;
  friend bool operator==(const UuidV7&, const UuidV7&) noexcept = default;

 private:
  friend class IdKey;
  explicit UuidV7(const std::array<std::uint8_t, 16>& bytes) noexcept : bytes_(bytes) {}
  std::array<std::uint8_t, 16> bytes_;
};

class IdKey {
 public:
  explicit IdKey(std::uint64_t master_seed) noexcept;

  // E_FIELD_FORMAT for a malformed domain or source, E_FIELD_RANGE for a
  // negative time.
  [[nodiscard]] std::expected<UuidV7, Errc> derive(std::string_view domain, std::string_view source,
                                                   std::uint64_t seq, std::int64_t logical_time_ns) const noexcept;

  [[nodiscard]] const Digest& bytes() const noexcept { return key_; }

 private:
  Digest key_;
};

// ^[a-z][a-z0-9]*(-[a-z0-9]+)*$, at most 64 bytes.
[[nodiscard]] bool is_source_name(std::string_view text) noexcept;

}  // namespace onemarket::common
