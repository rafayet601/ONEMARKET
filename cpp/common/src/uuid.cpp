#include <onemarket/common/uuid.hpp>

#include <algorithm>

#include "ascii.hpp"

namespace onemarket::common {
namespace {

constexpr std::string_view kNul{"\0", 1};
constexpr std::int64_t kNsPerMs = 1'000'000;

bool is_domain(std::string_view text) noexcept {
  return !text.empty() && text.size() <= 32 && is_lower(text[0]) &&
         std::ranges::all_of(text, [](char c) { return is_lower(c) || is_digit(c) || c == '_'; });
}

constexpr bool is_dash_position(std::size_t i) noexcept { return i == 8 || i == 13 || i == 18 || i == 23; }

}  // namespace

bool is_source_name(std::string_view text) noexcept {
  if (text.empty() || text.size() > 64 || !is_lower(text.front()) || text.back() == '-') {
    return false;
  }
  char previous = '\0';
  for (const char c : text) {
    if (!(is_lower(c) || is_digit(c) || (c == '-' && previous != '-'))) {
      return false;
    }
    previous = c;
  }
  return true;
}

std::expected<UuidV7, Errc> UuidV7::parse(std::string_view text) noexcept {
  if (text.size() != 36) {
    return std::unexpected(Errc::E_FIELD_FORMAT);
  }
  std::array<std::uint8_t, 16> bytes{};
  std::size_t nibble = 0;
  for (std::size_t i = 0; i < text.size(); ++i) {
    const char c = text[i];
    if (is_dash_position(i)) {
      if (c != '-') return std::unexpected(Errc::E_FIELD_FORMAT);
      continue;
    }
    int value = 0;
    if (is_digit(c)) {
      value = c - '0';
    } else if (c >= 'a' && c <= 'f') {
      value = c - 'a' + 10;
    } else {
      return std::unexpected(Errc::E_FIELD_FORMAT);
    }
    bytes[nibble / 2] = static_cast<std::uint8_t>(bytes[nibble / 2] << 4 | value);
    ++nibble;
  }
  if ((bytes[6] >> 4) != 7 || (bytes[8] >> 6) != 2) {
    return std::unexpected(Errc::E_FIELD_FORMAT);
  }
  return UuidV7(bytes);
}

std::string UuidV7::to_string() const {
  std::string out = to_hex(bytes_);
  for (const std::size_t at : {std::size_t{8}, std::size_t{13}, std::size_t{18}, std::size_t{23}}) {
    out.insert(at, 1, '-');
  }
  return out;
}

IdKey::IdKey(std::uint64_t master_seed) noexcept
    : key_(Sha256().update("onemarket.idkey.v1").update(kNul).update_le64(master_seed).finish()) {}

std::expected<UuidV7, Errc> IdKey::derive(std::string_view domain, std::string_view source, std::uint64_t seq,
                                          std::int64_t logical_time_ns) const noexcept {
  if (!is_domain(domain) || !is_source_name(source)) {
    return std::unexpected(Errc::E_FIELD_FORMAT);
  }
  if (logical_time_ns < 0) {
    return std::unexpected(Errc::E_FIELD_RANGE);
  }
  const Digest h = Sha256()
                       .update("onemarket.uuidv7.v1")
                       .update(kNul)
                       .update(key_)
                       .update(domain)
                       .update(kNul)
                       .update(source)
                       .update(kNul)
                       .update_le64(seq)
                       .finish();

  const auto ms = static_cast<std::uint64_t>(logical_time_ns / kNsPerMs);  // below 2^44
  std::array<std::uint8_t, 16> bytes{};
  for (std::size_t i = 0; i < 6; ++i) {
    bytes[i] = static_cast<std::uint8_t>(ms >> (40 - 8 * i));
  }
  bytes[6] = static_cast<std::uint8_t>(0x70 | ((seq >> 8) & 0x0f));
  bytes[7] = static_cast<std::uint8_t>(seq);
  std::copy_n(h.begin(), 8, bytes.begin() + 8);
  bytes[8] = static_cast<std::uint8_t>((h[0] & 0x3f) | 0x80);
  return UuidV7(bytes);
}

}  // namespace onemarket::common
