#include <onemarket/common/prng.hpp>
#include <onemarket/common/sha256.hpp>

#include <limits>
#include <numeric>

#include "vectors.hpp"

using namespace onemarket::common;
using namespace vectors;

static_assert(std::size(kPrngCoreState) == 4);
static_assert(std::size(kPrngCoreOutputs) == 6);
static_assert(std::size(kPrngStreams) == 3);
static_assert(std::size(kPrngBounded) == 4);

TEST_CASE("core generator vector") {
  Prng::State state{};
  for (std::size_t i = 0; i < state.size(); ++i) state[i] = u64(kPrngCoreState[i]);
  Prng prng = Prng::from_state(state).value();
  for (const Text expected : kPrngCoreOutputs) CHECK(prng.next() == u64(expected));
}

TEST_CASE("seeded stream vectors") {
  for (const PrngStream& v : kPrngStreams) {
    CAPTURE(v.purpose);
    Prng prng = Prng::from_seed(u64(v.master_seed), v.purpose).value();
    for (std::size_t i = 0; i < v.state_hex.size(); ++i) {
      CHECK(prng.state()[i] == number<std::uint64_t>(v.state_hex[i], 16));
    }
    for (const Text expected : v.outputs) CHECK(prng.next() == u64(expected));
  }
}

TEST_CASE("bounded vectors, including the number of outputs consumed") {
  for (const PrngBounded& v : kPrngBounded) {
    CAPTURE(v.n);
    Prng prng = Prng::from_seed(u64(v.master_seed), v.purpose).value();
    Prng raw = prng;
    for (const Text expected : v.values) CHECK(prng.bounded(u64(v.n)) == u64(expected));
    for (std::uint64_t i = 0; i < u64(v.draws_consumed); ++i) raw.next();
    CHECK(prng.state() == raw.state());
  }
}

TEST_CASE("shuffle vector") {
  Prng prng = Prng::from_seed(u64(kPrngShuffle.master_seed), kPrngShuffle.purpose).value();
  std::vector<int> items(static_cast<std::size_t>(u64(kPrngShuffle.n)));
  std::iota(items.begin(), items.end(), 0);
  REQUIRE(items.size() == kPrngShuffle.result.size());
  prng.shuffle(std::span(items));
  for (std::size_t i = 0; i < items.size(); ++i) CHECK(items[i] == number<int>(kPrngShuffle.result[i]));
}

TEST_CASE("golden hash of a long stream") {
  // SHA-256 over LE64 of the first 100,000 outputs, computed by a separate
  // Python implementation of ADR-0005 section 3.
  Prng prng = Prng::from_seed(20261212, "fixture.orders").value();
  Sha256 hash;
  for (int i = 0; i < 100'000; ++i) hash.update_le64(prng.next());
  CHECK(to_hex(hash.finish()) == "4a292583c3621439021212d27a4d8cf785329d67a98b7be0f3c4c49c6cec49a5");
}

TEST_CASE("invalid arguments are errors and consume nothing") {
  CHECK(Prng::from_state({}).error() == Errc::E_PRNG_ARGUMENT);
  for (const std::string_view purpose : {"", ".a", "A", "a b", "a\n"}) {
    CAPTURE(purpose);
    CHECK(Prng::from_seed(1, purpose).error() == Errc::E_PRNG_ARGUMENT);
  }
  CHECK(Prng::from_seed(1, "workload.arrivals/instrument=123"));
  CHECK(Prng::from_seed(1, std::string(128, 'a')));
  CHECK(Prng::from_seed(1, std::string(129, 'a')).error() == Errc::E_PRNG_ARGUMENT);

  Prng prng = Prng::from_seed(1, "test").value();
  const Prng::State before = prng.state();
  constexpr std::uint64_t kBig = std::numeric_limits<std::uint64_t>::max();
  CHECK(prng.bounded(0).error() == Errc::E_PRNG_ARGUMENT);
  CHECK(prng.range(1, 0).error() == Errc::E_PRNG_ARGUMENT);
  CHECK(prng.chance(2, 1).error() == Errc::E_PRNG_ARGUMENT);
  CHECK(prng.chance(0, 0).error() == Errc::E_PRNG_ARGUMENT);
  CHECK(prng.weighted({}).error() == Errc::E_PRNG_ARGUMENT);
  CHECK(prng.weighted(std::array<std::uint64_t, 2>{0, 0}).error() == Errc::E_PRNG_ARGUMENT);
  CHECK(prng.weighted(std::array<std::uint64_t, 2>{kBig, 1}).error() == Errc::E_PRNG_ARGUMENT);
  std::array<int, 1> one{7};
  prng.shuffle(std::span(one));
  prng.shuffle(std::span<int>());
  CHECK(prng.state() == before);
}

TEST_CASE("the full int64 range is one raw output") {
  Prng prng = Prng::from_seed(1, "test").value();
  Prng raw = prng;
  const auto value = prng.range(std::numeric_limits<std::int64_t>::min(), std::numeric_limits<std::int64_t>::max());
  CHECK(value == static_cast<std::int64_t>(raw.next()));
  CHECK(prng.state() == raw.state());
}

namespace {
template <class Row>
std::expected<std::string, Errc> draw(Prng& rng, const Row& v) {
  const auto decimal = [](auto result) { return std::to_string(result); };
  const auto& a = v.args;
  if (v.call == "bounded") return rng.bounded(u64(a[0])).transform(decimal);
  if (v.call == "range") return rng.range(i64(a[0]), i64(a[1])).transform(decimal);
  if (v.call == "chance") return rng.chance(u64(a[0]), u64(a[1])).transform(decimal);
  REQUIRE(v.call == "weighted");
  std::vector<std::uint64_t> weights;
  for (std::size_t i = 0; i < v.nargs; ++i) weights.push_back(u64(a[i]));
  return rng.weighted(weights).transform(decimal);
}
}  // namespace

TEST_CASE("derived distributions preserve the contracted draw count") {
  static_assert(std::size(kDistributions) == 10 && std::size(kDistributionErrors) == 7);
  for (const auto& v : kDistributions) {
    CAPTURE(v.call);
    auto rng = Prng::from_seed(u64(v.seed), v.purpose).value();
    auto raw = rng;
    for (std::size_t i = 0; i < v.count; ++i) CHECK(draw(rng, v).value() == v.values[i]);
    for (std::uint64_t i = 0; i < u64(v.draws); ++i) raw.next();
    CHECK(rng.state() == raw.state());
  }
  auto rng = Prng::from_seed(20261212, "fixture.errors").value();
  const auto before = rng.state();
  for (const auto& v : kDistributionErrors) {
    const auto result = draw(rng, v);
    REQUIRE_FALSE(result);
    CHECK(error_name(result.error()) == v.error);
    CHECK(rng.state() == before);
  }
}
