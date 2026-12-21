// Bounded sampling against the definition in ADR-0005 section 3, computed
// another way: x is accepted unless it is among the first 2^64 mod n outputs.
#include <onemarket/common/prng.hpp>

#include <algorithm>
#include <limits>

#include "vectors_support.hpp"

using namespace onemarket::common;
using vectors::rounds;
using vectors::TestRandom;

namespace {

constexpr std::uint64_t kMax = std::numeric_limits<std::uint64_t>::max();

// 2^64 mod n by doubling 1 sixty-four times.
std::uint64_t two_to_64_mod(std::uint64_t n) {
  std::uint64_t r = 1 % n;
  for (int i = 0; i < 64; ++i) r = r >= n - r ? r - (n - r) : r + r;
  return r;
}

struct Reference {
  Prng prng;
  std::size_t rejected = 0;

  std::uint64_t bounded(std::uint64_t n) {
    const std::uint64_t skip = two_to_64_mod(n);
    std::uint64_t x = prng.next();
    while (x < skip) {
      ++rejected;
      x = prng.next();
    }
    return x - x / n * n;
  }
};

std::uint64_t bound(TestRandom& random) {
  switch (random.below(5)) {
    case 0: return 1 + random.below(100);
    case 1: return std::uint64_t{1} << random.below(64);
    case 2: return (std::uint64_t{1} << 63) + 1 + random.below(1000);  // rejects about half
    case 3: return kMax - random.below(3);
    default: return std::max<std::uint64_t>(1, random.next() >> random.below(64));
  }
}

}  // namespace

TEST_CASE("bounded: in range, equal to the reference, same number of draws") {
  TestRandom random(21);
  for (int stream = 0; stream < 50; ++stream) {
    Prng prng = Prng::from_seed(random.next(), "property.bounded").value();
    Reference reference{prng};
    for (std::size_t i = 0; i < rounds(2'000); ++i) {
      const std::uint64_t n = bound(random);
      const std::uint64_t value = prng.bounded(n).value();
      HOLDS(n, value < n);
      HOLDS(n, value == reference.bounded(n));
      HOLDS(n, prng.state() == reference.prng.state());
    }
    CHECK(reference.rejected > rounds(100));
  }
}

TEST_CASE("bounded: an output below the threshold is rejected and one at it is kept") {
  // With s[1] = 0 the first output is 0, which any n that is not a power of two
  // rejects and any power of two keeps.
  const Prng zero_first = Prng::from_state({1, 0, 0, 0}).value();
  Prng after_one = zero_first;
  REQUIRE(after_one.next() == 0);

  Prng kept = zero_first;
  CHECK(kept.bounded(8) == 0);
  CHECK(kept.state() == after_one.state());

  Prng rejected = zero_first;
  CHECK(rejected.bounded(3));
  CHECK(rejected.state() != after_one.state());
}

TEST_CASE("range: inclusive limits, equal to an offset draw") {
  TestRandom random(22);
  Prng prng = Prng::from_seed(1, "property.range").value();
  Reference reference{prng};
  for (std::size_t i = 0; i < rounds(50'000); ++i) {
    auto lo = static_cast<std::int64_t>(random.next()) >> random.below(64);
    auto hi = static_cast<std::int64_t>(random.next()) >> random.below(64);
    if (lo > hi) std::swap(lo, hi);
    const std::uint64_t width = static_cast<std::uint64_t>(hi) - static_cast<std::uint64_t>(lo);
    if (width == kMax) continue;
    const std::int64_t value = prng.range(lo, hi).value();
    const auto at = [&] { return std::to_string(lo) + " to " + std::to_string(hi); };
    HOLDS(at(), value >= lo);
    HOLDS(at(), value <= hi);
    HOLDS(at(), static_cast<std::uint64_t>(value) - static_cast<std::uint64_t>(lo) == reference.bounded(width + 1));
  }
}

TEST_CASE("chance, weighted and shuffle follow the single-draw definitions") {
  TestRandom random(23);
  Prng prng = Prng::from_seed(2, "property.derived").value();
  Reference reference{prng};
  for (std::size_t i = 0; i < rounds(20'000); ++i) {
    const std::uint64_t den = bound(random);
    const std::uint64_t num = random.next() % den;
    HOLDS(i, prng.chance(num, den) == (reference.bounded(den) < num));

    std::vector<std::uint64_t> weights(1 + random.below(6));
    for (auto& w : weights) w = random.below(4) == 0 ? 0 : random.next() >> (4 + random.below(60));
    std::uint64_t sum = 0;
    for (const auto w : weights) sum += w;
    if (sum > 0) {
      const std::size_t index = prng.weighted(weights).value();
      const std::uint64_t r = reference.bounded(sum);
      std::uint64_t cumulative = 0;
      std::size_t expected = weights.size();
      for (std::size_t k = weights.size(); k-- > 0;) {  // last index whose preceding sum is at most r
        cumulative = 0;
        for (std::size_t j = 0; j < k; ++j) cumulative += weights[j];
        if (cumulative <= r && weights[k] > 0) {
          expected = k;
          break;
        }
      }
      HOLDS(i, index == expected);
      HOLDS(i, weights[index] > 0);
    }

    std::vector<int> items(random.below(12));
    for (std::size_t k = 0; k < items.size(); ++k) items[k] = static_cast<int>(k);
    std::vector<int> expected = items;
    prng.shuffle(std::span(items));
    for (std::size_t k = expected.size(); k-- > 1;) {
      std::iter_swap(expected.begin() + static_cast<std::ptrdiff_t>(k),
                     expected.begin() + static_cast<std::ptrdiff_t>(reference.bounded(k + 1)));
    }
    HOLDS(i, items == expected);
    std::ranges::sort(items);
    for (std::size_t k = 0; k < items.size(); ++k) HOLDS(i, items[k] == static_cast<int>(k));
  }
}
