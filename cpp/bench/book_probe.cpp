#include "order_book.hpp"
#include <chrono>
#include <cstdlib>
#include <iostream>
#include <onemarket/common/environment.hpp>
#include <stdexcept>

namespace {
using namespace sim;
using Clock = std::chrono::steady_clock;
using Ns = std::chrono::nanoseconds;
constexpr std::size_t count = 4000;
struct Sample {
  Num due, start{}, finish{};
  Command command;
  Result result;
};

void require(bool ok) {
  if (!ok)
    throw std::runtime_error("invalid probe input or incorrect book result");
}

void probe() {
  auto env = std::getenv("ONEMARKET_ENV");
  require(env && onemarket::common::parse_environment(env).has_value());
  Rules r{};
  Num rate{}, burst{};
  std::string mix;
  require(static_cast<bool>(std::cin >> r.low >> r.high >> r.tick >> r.lot >>
                            r.max_qty >> rate >> burst >> mix));
  Book book(r);
  require(rate >= 10000 && rate <= 100000000 && burst >= 1 &&
          burst <= static_cast<Num>(count) &&
          count % static_cast<std::size_t>(burst) == 0);
  require(r.low % r.tick == 0 && r.lot <= r.max_qty);
  require(mix == "match" || mix == "cancel" || mix == "reject");
  std::vector<Sample> samples;
  samples.reserve(count);
  // Build 20 blocks of 100 same-price makers followed by 100 takers or cancels.
  for (Num i = 0; i < static_cast<Num>(count); ++i) {
    Command c{i + 1, i + 1, "SELL", r.low, r.lot};
    if (mix == "reject")
      c.price = 0;
    else if (i % 200 >= 100) {
      if (mix == "match")
        c.action = "BUY";
      else
        c = {i + 1, i - 99, "CANCEL", 0, 0};
    }
    samples.push_back({(i / burst * burst) * 1000000000 / rate, 0, 0, c, {}});
  }
  const auto origin = Clock::now();
  for (auto &sample : samples) {
    const auto due = origin + Ns(sample.due);
    auto start = Clock::now();
    while (start < due)
      start = Clock::now();
    sample.result = book.apply(sample.command);
    const auto finish = Clock::now();
    sample.start = std::chrono::duration_cast<Ns>(start - origin).count();
    sample.finish = std::chrono::duration_cast<Ns>(finish - origin).count();
  }

  const auto &s = book.state();
  const Num pairs = static_cast<Num>(count / 2);
  require(s.seen.size() == count && book.resting() == 0 &&
          s.submitted == s.canceled + 2 * s.executed &&
          s.trades == (mix == "match" ? pairs : 0) &&
          s.executed == s.trades * r.lot &&
          s.canceled == (mix == "cancel" ? pairs * r.lot : 0));
  for (const auto &sample : samples) {
    const auto &c = sample.command;
    const auto &out = sample.result;
    require(s.seen.at(c.id) == c);
    require(out.status == (mix == "reject"        ? "PRICE_REJECT"
                           : c.action == "CANCEL" ? "CANCELED"
                                                  : "ACCEPTED"));
    if (c.action == "BUY")
      require(out.fills == std::vector<Fill>{{c.id, c.id - 100, r.low, r.lot}});
    else
      require(out.fills.empty());
    std::cout << sample.due << ' ' << sample.start << ' ' << sample.finish
              << '\n';
  }
}
} // namespace

int main() {
  try {
    probe();
  } catch (const std::exception &e) {
    std::cerr << e.what() << '\n';
    return 1;
  }
}
