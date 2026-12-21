#include <onemarket/common/prng.hpp>

#include <algorithm>

#include <onemarket/common/sha256.hpp>

#include "ascii.hpp"

namespace onemarket::common {
namespace {

constexpr std::unexpected<Errc> kBadArgument{Errc::E_PRNG_ARGUMENT};

bool is_purpose(std::string_view text) noexcept {
  const auto alnum = [](char c) { return is_lower(c) || is_digit(c); };
  return !text.empty() && text.size() <= 128 && alnum(text[0]) && std::ranges::all_of(text, [&](char c) {
    return alnum(c) || c == '.' || c == '_' || c == '/' || c == '=' || c == '-';
  });
}

}  // namespace

std::expected<Prng, Errc> Prng::from_seed(std::uint64_t master_seed, std::string_view purpose) noexcept {
  if (!is_purpose(purpose)) {
    return kBadArgument;
  }
  constexpr std::string_view kNul{"\0", 1};
  const Digest digest =
      Sha256().update("onemarket.prng.v1").update(kNul).update(purpose).update(kNul).update_le64(master_seed).finish();
  State state{};
  for (std::size_t i = 0; i < digest.size(); ++i) {
    state[i / 8] |= std::uint64_t{digest[i]} << (8 * (i % 8));
  }
  return from_state(state);
}

std::uint64_t Prng::draw_below(std::uint64_t n) noexcept {
  const std::uint64_t threshold = (std::uint64_t{0} - n) % n;
  for (;;) {
    const std::uint64_t x = next();
    if (x >= threshold) {
      return x % n;
    }
  }
}

std::expected<std::uint64_t, Errc> Prng::bounded(std::uint64_t n) noexcept {
  if (n == 0) {
    return kBadArgument;
  }
  return draw_below(n);
}

std::expected<std::int64_t, Errc> Prng::range(std::int64_t lo, std::int64_t hi) noexcept {
  if (lo > hi) {
    return kBadArgument;
  }
  const std::uint64_t base = static_cast<std::uint64_t>(lo);
  const std::uint64_t span = static_cast<std::uint64_t>(hi) - base + 1;
  return static_cast<std::int64_t>(span == 0 ? next() : base + draw_below(span));
}

std::expected<bool, Errc> Prng::chance(std::uint64_t num, std::uint64_t den) noexcept {
  if (num > den) return std::unexpected(Errc::E_PRNG_ARGUMENT);
  return bounded(den).transform([num](std::uint64_t r) { return r < num; });
}

std::expected<std::size_t, Errc> Prng::weighted(std::span<const std::uint64_t> weights) noexcept {
  std::uint64_t sum = 0;
  for (const std::uint64_t weight : weights) {
    if (__builtin_add_overflow(sum, weight, &sum)) {
      return kBadArgument;
    }
  }
  if (sum == 0) {
    return kBadArgument;
  }
  std::uint64_t rest = draw_below(sum);
  std::size_t index = 0;
  while (rest >= weights[index]) {
    rest -= weights[index++];
  }
  return index;
}

}  // namespace onemarket::common
