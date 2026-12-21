// Offline probe. Admission is provisional. Only replay of the sealed per-symbol
// exchange journals can establish a durable result.
#include "router.hpp"
#include <algorithm>
#include <array>
#include <bit>
#include <chrono>
#include <cstdlib>
#include <iostream>
#include <memory>
#include <memory_resource>
#include <onemarket/common/environment.hpp>
#include <onemarket/common/prng.hpp>
#include <stdexcept>
#include <string_view>

namespace {
using namespace sim;
using Clock = std::chrono::steady_clock;
using Ns = std::chrono::nanoseconds;
constexpr Num second = 1000000000;
constexpr std::size_t block = 4000;
constexpr std::size_t symbols = 4;

void check(bool ok, const char *reason) {
  if (!ok)
    throw std::runtime_error(reason);
}

struct Config {
  Rules rules{};
  std::array<Num, symbols> ids{};
  std::map<Num, Rules> market;
  std::size_t depth{};
  Config() {
    auto &r = rules;
    std::cin >> r.low >> r.high >> r.tick >> r.lot >> r.max_qty >> depth;
    for (auto &id : ids) {
      std::cin >> id;
      check(id > 0 && market.emplace(id, r).second, "instrument");
    }
    check(std::cin && depth > 0 && depth <= block && r.low > 0 && r.tick > 0 &&
              r.low % r.tick == 0 && r.lot > 0 && r.lot <= r.max_qty,
          "market");
  }
};

void end_input() {
  std::cin >> std::ws;
  check(std::cin.eof(), "trailing input");
}

const char *reason(Admission a) {
  switch (a) {
  case Admission::Full:
    return "FULL";
  case Admission::Unknown:
    return "UNKNOWN";
  case Admission::Invalid:
    return "INVALID";
  case Admission::Limit:
    return "LIMIT";
  default:
    throw std::logic_error("unexpected admission");
  }
}

// Private planning output for the durable driver. Line numbers are input tags.
// Results are emitted in dispatch order. No writes to exchange journals here.
void route(const Config &config) {
  Router router(config.market, config.depth);
  auto drain = [&] {
    while (auto d = router.dispatch()) {
      std::cout << d->tag << " BOOK " << d->result.status;
      for (const auto &f : d->result.fills)
        std::cout << ' ' << f.buy << ' ' << f.sell << ' ' << f.price << ' '
                  << f.qty;
      std::cout << '\n';
    }
  };
  std::size_t count{};
  std::cin >> count;
  check(count > 0 && count <= 4096, "plan size");
  Num previous = 0;
  for (std::size_t i = 0; i < count; ++i) {
    Num wave{}, instrument{};
    Command c{};
    std::cin >> wave >> instrument >> c.id >> c.order >> c.action >> c.price >>
        c.qty;
    check(std::cin && wave >= previous, "invalid wave");
    if (wave != previous)
      drain();
    previous = wave;
    if (auto a = router.offer(instrument, c, i); a != Admission::Queued)
      std::cout << i << " REFUSED " << reason(a) << '\n';
  }
  end_input();
  drain();
}

// Fixed storage independent of duration. Round a latency up with < 1/128
// relative error for larger values. Keep exact maxima and raw event counts.
struct Histogram {
  std::array<Num, 128 * 64> bins{};
  Num count{}, maximum{};
  void add(Num n) {
    check(n >= 0, "clock regressed");
    const auto width =
        static_cast<unsigned>(std::bit_width(static_cast<std::uint64_t>(n)));
    const auto shift = width > 8 ? width - 8 : 0U;
    ++bins[128U * shift + static_cast<std::size_t>(n >> shift)];
    maximum = std::max(maximum, n);
    ++count;
  }
  Num percentile(Num rank) const {
    if (!count)
      return 0;
    Num target = (rank * count + 999) / 1000;
    for (std::size_t i = 0; i < bins.size(); ++i) {
      target -= bins[i];
      if (target <= 0) {
        const auto shift = i < 256 ? 0 : i / 128 - 1;
        const auto base = static_cast<Num>(i - shift * 128);
        return std::min(maximum, (base << shift) + ((Num{1} << shift) - 1));
      }
    }
    throw std::logic_error("histogram");
  }
  void print() const {
    std::cout << count << ' ' << percentile(500) << ' ' << percentile(990)
              << ' ' << percentile(999) << ' ' << maximum;
  }
};

struct Offer {
  std::size_t lane;
  Command c;
};

struct Profile {
  std::uint64_t seed{};
  Num rate{}, seconds{};
  std::size_t wave{}, skew{}, cycle{};
  std::array<Num, 1024> gaps{};
  bool poisson{};
  explicit Profile(std::size_t depth) {
    std::cin >> seed >> rate >> seconds >> wave >> skew >> cycle >> poisson;
    check(std::cin && rate >= 4000 && rate <= 2000000 &&
              rate % static_cast<Num>(block) == 0 && seconds >= 1 &&
              seconds <= 300 && (wave == 1 || wave == 200) && skew <= 1 &&
              (cycle == 0 || cycle == 2 || cycle == 10 || cycle == 100) &&
              depth % 2 == 0 && (!cycle || depth >= 200),
          "load profile");
    if (poisson) {
      check(wave == 1, "poisson wave");
      for (auto &value : gaps) {
        std::cin >> value;
        check(std::cin && value > 0 && value < 10000000, "gap table");
      }
    }
    end_input();
  }
};

std::vector<Offer> inputs(const Profile &p, const Rules &r) {
  std::array<Num, symbols> ids{};
  std::vector<Offer> offers;
  offers.reserve(block);
  for (std::size_t i = 0; i < block; ++i) {
    // 70/10/10/10 for skewed traffic, otherwise 25% per instrument.
    const auto lane = p.skew ? (i % 10 < 7 ? 0 : i % 10 - 6) : i % symbols;
    const auto id = ++ids[lane];
    const auto offset = p.cycle ? (id - 1) % static_cast<Num>(p.cycle) : 0;
    if (offset)
      offers.push_back({lane, {id, id - offset, "CANCEL", 0, 0}});
    else
      offers.push_back(
          {lane, {id, id, p.cycle || id % 2 ? "SELL" : "BUY", r.low, r.lot}});
  }
  return offers;
}

void load(const Config &config) {
  const Profile p(config.depth);
  const auto offers = inputs(p, config.rules);
  const Num n = p.rate * p.seconds;
  auto rng =
      onemarket::common::Prng::from_seed(p.seed, "workload.arrivals").value();
  std::array<Histogram, symbols> latency{};
  Histogram all, rejected, scheduleLag, fromAdmission;
  std::array<Num, symbols> full{};
  Num offset{}, peak{}, filled{}, canceled{}, closed{};
  // An absolute schedule survives slow dispatch and session rotation. No sleep
  // between blocks. Retain the last completion time to account for drain.
  const auto origin = Clock::now();
  auto elapsed = [&] {
    return std::chrono::duration_cast<Ns>(Clock::now() - origin).count();
  };
  // Across the four books, one session creates at most 4,000 receipt nodes,
  // 4,000 order nodes and 4,000 queue nodes. No heap fallback for these nodes.
  constexpr std::size_t bytes = 2U << 20;
  auto storage = std::make_unique_for_overwrite<std::byte[]>(bytes);
  Num last{};
  for (Num base = 0; base < n; base += static_cast<Num>(block)) {
    std::pmr::monotonic_buffer_resource arena(storage.get(), bytes,
                                              std::pmr::null_memory_resource());
    Router router(config.market, config.depth, arena);
    std::array<Num, symbols> accepted{};
    for (std::size_t i = 0; i < block; i += p.wave) {
      const Num due = offset;
      if (p.poisson)
        offset += p.gaps[rng.bounded(p.gaps.size()).value()] * 1000 / p.rate;
      else
        offset = (base + static_cast<Num>(i + p.wave)) * second / p.rate;
      auto start = elapsed();
      while (start < due)
        start = elapsed();
      scheduleLag.add(start - due);
      std::array<std::size_t, symbols> offered{};
      for (auto j = i; j < i + p.wave; ++j) {
        const auto &[lane, c] = offers[j];
        const auto a = router.offer(config.ids[lane], c, j);
        if (++offered[lane] > config.depth) {
          check(a == Admission::Full, "overload not refused");
          ++full[lane];
          rejected.add(elapsed() - due);
        } else {
          check(a == Admission::Queued, "unexpected refusal");
          ++accepted[lane];
        }
      }
      peak = std::max(peak, static_cast<Num>(router.pending()));
      while (auto d = router.dispatch()) {
        last = elapsed();
        const auto &[lane, c] = offers.at(d->tag);
        check(d->instrument == config.ids[lane] && d->command == c &&
                  d->tag >= i && d->tag < i + p.wave,
              "wrong dispatch");
        const auto &r = d->result;
        if (c.action == "BUY") {
          check(r.status == "ACCEPTED" && r.fills.size() == 1 &&
                    r.fills.front() == Fill{c.id, c.id - 1, c.price, c.qty},
                "unexpected execution");
          ++filled;
        } else if (c.action == "CANCEL") {
          const bool open = c.id == c.order + 1;
          check(r.fills.empty() && r.status == (open ? "CANCELED" : "NOT_OPEN"),
                "cancel outcome");
          if (open)
            ++canceled;
          else
            ++closed;
        } else {
          check(r.fills.empty() && r.status == "ACCEPTED", "maker outcome");
        }
        latency[lane].add(last - due);
        all.add(last - due);
        fromAdmission.add(last - start);
      }
    }
    for (std::size_t k = 0; k < symbols; ++k) {
      const auto &b = router.book(config.ids[k]);
      const auto &s = b.state();
      check(b.resting() == 0 && s.submitted == s.canceled + 2 * s.executed &&
                static_cast<Num>(s.seen.size()) == accepted[k],
            "session conservation");
    }
  }
  const auto elapsed_ns = std::max(offset, last);
  check(all.count + rejected.count == n &&
            2 * (filled + canceled) + closed == all.count,
        "incomplete workload");
  std::cout << n << ' ' << offset << ' ' << elapsed_ns << ' ' << peak << ' '
            << filled << ' ' << canceled << ' ' << closed << '\n';
  all.print();
  std::cout << '\n';
  rejected.print();
  std::cout << '\n';
  scheduleLag.print();
  std::cout << '\n';
  fromAdmission.print();
  std::cout << '\n';
  for (std::size_t k = 0; k < symbols; ++k) {
    std::cout << config.ids[k] << ' ' << full[k] << ' ';
    latency[k].print();
    std::cout << '\n';
  }
}
} // namespace
int main(int argc, char **argv) {
  try {
    auto *env = std::getenv("ONEMARKET_ENV");
    check(env && onemarket::common::parse_environment(env).has_value(),
          "DEV or SIM required");
    check(argc == 2, "expected route or load");
    const std::string_view mode = argv[1];
    if (mode == "route")
      route(Config{});
    else if (mode == "load")
      load(Config{});
    else
      throw std::invalid_argument("invalid probe mode");
    check(static_cast<bool>(std::cout.flush()), "output failure");
  } catch (const std::exception &e) {
    std::cerr << "sim-load refused: " << e.what() << '\n';
    return 1;
  }
}
