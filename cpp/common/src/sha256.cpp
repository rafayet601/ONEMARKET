#include <onemarket/common/sha256.hpp>

#include <algorithm>
#include <bit>

namespace onemarket::common {
namespace {

constexpr std::array<std::uint32_t, 64> kRound = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};

constexpr std::string_view kRuleSetPrefix = "sha256:";

}  // namespace

void Sha256::compress(std::span<const std::uint8_t, 64> block) noexcept {
  std::array<std::uint32_t, 64> w;
  for (std::size_t i = 0; i < 16; ++i) {
    w[i] = (std::uint32_t{block[4 * i]} << 24) | (std::uint32_t{block[4 * i + 1]} << 16) |
           (std::uint32_t{block[4 * i + 2]} << 8) | std::uint32_t{block[4 * i + 3]};
  }
  for (std::size_t i = 16; i < 64; ++i) {
    const std::uint32_t s0 = std::rotr(w[i - 15], 7) ^ std::rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
    const std::uint32_t s1 = std::rotr(w[i - 2], 17) ^ std::rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
    w[i] = w[i - 16] + s0 + w[i - 7] + s1;
  }

  auto [a, b, c, d, e, f, g, h] = state_;
  for (std::size_t i = 0; i < 64; ++i) {
    const std::uint32_t s1 = std::rotr(e, 6) ^ std::rotr(e, 11) ^ std::rotr(e, 25);
    const std::uint32_t t1 = h + s1 + ((e & f) ^ (~e & g)) + kRound[i] + w[i];
    const std::uint32_t s0 = std::rotr(a, 2) ^ std::rotr(a, 13) ^ std::rotr(a, 22);
    const std::uint32_t t2 = s0 + ((a & b) ^ (a & c) ^ (b & c));
    h = g;
    g = f;
    f = e;
    e = d + t1;
    d = c;
    c = b;
    b = a;
    a = t1 + t2;
  }
  const std::array<std::uint32_t, 8> added{a, b, c, d, e, f, g, h};
  for (std::size_t i = 0; i < 8; ++i) {
    state_[i] += added[i];
  }
}

Sha256& Sha256::update(std::span<const std::uint8_t> bytes) noexcept {
  const auto used = static_cast<std::size_t>(length_ % 64);
  length_ += bytes.size();
  if (used > 0) {
    const std::size_t take = std::min(64 - used, bytes.size());
    std::copy_n(bytes.begin(), take, buffer_.data() + used);
    bytes = bytes.subspan(take);
    if (used + take < 64) {
      return *this;
    }
    compress(buffer_);
  }
  for (; bytes.size() >= 64; bytes = bytes.subspan(64)) {
    compress(bytes.first<64>());
  }
  std::copy(bytes.begin(), bytes.end(), buffer_.begin());
  return *this;
}

Sha256& Sha256::update(std::string_view bytes) noexcept {
  return update(std::span(reinterpret_cast<const std::uint8_t*>(bytes.data()), bytes.size()));
}

Sha256& Sha256::update_le64(std::uint64_t value) noexcept {
  std::array<std::uint8_t, 8> bytes{};
  for (std::size_t i = 0; i < 8; ++i) {
    bytes[i] = static_cast<std::uint8_t>(value >> (8 * i));
  }
  return update(bytes);
}

Digest Sha256::finish() noexcept {
  const std::uint64_t bits = length_ * 8;
  const auto used = static_cast<std::size_t>(length_ % 64);
  std::array<std::uint8_t, 72> tail{0x80};
  // 0x80, then zeros until 8 bytes remain in a block, then the bit length.
  const std::size_t zeros_end = (used < 56 ? 56 : 120) - used;
  for (std::size_t i = 0; i < 8; ++i) {
    tail[zeros_end + i] = static_cast<std::uint8_t>(bits >> (56 - 8 * i));
  }
  update(std::span(tail).first(zeros_end + 8));

  Digest out{};
  for (std::size_t i = 0; i < out.size(); ++i) {
    out[i] = static_cast<std::uint8_t>(state_[i / 4] >> (24 - 8 * (i % 4)));
  }
  return out;
}

Digest sha256(std::string_view bytes) noexcept { return Sha256().update(bytes).finish(); }
Digest sha256(std::span<const std::uint8_t> bytes) noexcept { return Sha256().update(bytes).finish(); }

std::string to_hex(std::span<const std::uint8_t> bytes) {
  constexpr std::string_view kHex = "0123456789abcdef";
  std::string out;
  out.reserve(bytes.size() * 2);
  for (const std::uint8_t byte : bytes) {
    out.push_back(kHex[byte >> 4]);
    out.push_back(kHex[byte & 15]);
  }
  return out;
}

std::expected<Digest, Errc> parse_rule_set_id(std::string_view text) noexcept {
  Digest out{};
  if (!text.starts_with(kRuleSetPrefix) || text.size() != kRuleSetPrefix.size() + 2 * out.size()) {
    return std::unexpected(Errc::E_FIELD_FORMAT);
  }
  text.remove_prefix(kRuleSetPrefix.size());
  for (std::size_t i = 0; i < text.size(); ++i) {
    const char c = text[i];
    int nibble = 0;
    if (c >= '0' && c <= '9') {
      nibble = c - '0';
    } else if (c >= 'a' && c <= 'f') {
      nibble = c - 'a' + 10;
    } else {
      return std::unexpected(Errc::E_FIELD_FORMAT);
    }
    out[i / 2] = static_cast<std::uint8_t>(out[i / 2] << 4 | nibble);
  }
  return out;
}

std::string format_rule_set_id(const Digest& digest) { return std::string(kRuleSetPrefix) + to_hex(digest); }

}  // namespace onemarket::common
