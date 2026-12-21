// xoshiro256** seeded through SHA-256 (ADR-0005 section 3). For input
// generators only: a state machine never draws from it.
#pragma once

#include <array>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <expected>
#include <span>
#include <string_view>
#include <utility>

#include <onemarket/common/error.hpp>

namespace onemarket::common {

class Prng {
 public:
  using State = std::array<std::uint64_t, 4>;

  // `purpose` matches ^[a-z0-9][a-z0-9._/=-]{0,127}$. Give each use its own.
  [[nodiscard]] static std::expected<Prng, Errc> from_seed(std::uint64_t master_seed,
                                                           std::string_view purpose) noexcept;
  // The all-zero state is an error.
  [[nodiscard]] static constexpr std::expected<Prng, Errc> from_state(const State& state) noexcept {
    if (state == State{}) {
      return std::unexpected(Errc::E_PRNG_ARGUMENT);
    }
    return Prng(state);
  }

  [[nodiscard]] const State& state() const noexcept { return s_; }

  constexpr std::uint64_t next() noexcept {
    const std::uint64_t result = std::rotl(s_[1] * 5, 7) * 9;
    const std::uint64_t t = s_[1] << 17;
    s_[2] ^= s_[0];
    s_[3] ^= s_[1];
    s_[1] ^= s_[2];
    s_[0] ^= s_[3];
    s_[2] ^= t;
    s_[3] = std::rotl(s_[3], 45);
    return result;
  }

  // Every function below returns E_PRNG_ARGUMENT without drawing when its
  // arguments are invalid.

  // Uniform in [0, n). n must not be 0.
  [[nodiscard]] std::expected<std::uint64_t, Errc> bounded(std::uint64_t n) noexcept;
  // Uniform in [lo, hi], both inclusive.
  [[nodiscard]] std::expected<std::int64_t, Errc> range(std::int64_t lo, std::int64_t hi) noexcept;
  // True with probability num/den.
  [[nodiscard]] std::expected<bool, Errc> chance(std::uint64_t num, std::uint64_t den) noexcept;
  // Index drawn in proportion to its weight. The sum must be in [1, 2^64).
  [[nodiscard]] std::expected<std::size_t, Errc> weighted(std::span<const std::uint64_t> weights) noexcept;

  template <class T, std::size_t Extent>
  void shuffle(std::span<T, Extent> items) noexcept {
    for (std::size_t i = items.size(); i > 1; --i) {
      std::swap(items[i - 1], items[static_cast<std::size_t>(draw_below(i))]);
    }
  }

 private:
  constexpr explicit Prng(const State& state) noexcept : s_(state) {}
  std::uint64_t draw_below(std::uint64_t n) noexcept;  // n != 0

  State s_;
};

}  // namespace onemarket::common
