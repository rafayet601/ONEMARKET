#include "order_book.hpp"
#include <algorithm>
#include <doctest/doctest.h>
#include <onemarket/common/prng.hpp>
using namespace sim;
namespace {
// A slow oracle: keep arrival order and scan every live order for each match.
// Strict price improvement leaves the first arrival at an equal price in place.
struct Reference {
  std::vector<Order> live;
  Num submitted{}, canceled{}, executed{};
  Result apply(const Command &c) {
    auto it = std::ranges::find(live, c.order, &Order::id);
    bool buy = c.action == "BUY";
    if (c.action == "CANCEL" || c.action == "REPLACE") {
      if (it == live.end())
        return {"NOT_OPEN", {}};
      buy = it->buy;
      canceled += it->qty;
      live.erase(it);
      if (c.action == "CANCEL")
        return {"CANCELED", {}};
    }
    Result result{c.action == "REPLACE" ? "REPLACED" : "ACCEPTED", {}};
    submitted += c.qty;
    auto left = c.qty;
    while (left > 0) {
      auto best = live.end();
      for (auto i = live.begin(); i != live.end(); ++i) {
        if (i->buy == buy || (buy ? i->price > c.price : i->price < c.price))
          continue;
        if (best == live.end() ||
            (buy ? i->price < best->price : i->price > best->price))
          best = i;
      }
      if (best == live.end())
        break;
      auto matched = std::min(best->qty, left);
      result.fills.push_back({buy ? c.order : best->id,
                              buy ? best->id : c.order, best->price, matched});
      best->qty -= matched;
      left -= matched;
      executed += matched;
      if (!best->qty)
        live.erase(best);
    }
    if (left)
      live.push_back({c.order, c.price, left, c.id, buy});
    return result;
  }
};
} // namespace
TEST_CASE("price-time, fill quantities and live book agree with independent "
          "linear model") {
  for (std::uint64_t seed = 0; seed < 20; ++seed) {
    auto rng =
        onemarket::common::Prng::from_seed(seed, "book.property").value();
    auto pick = [&](Num n) { return rng.range(1, n).value(); };
    Reference ref;
    Book book({1, 1000, 1, 1, 100});
    for (Num id = 1; id <= 500; ++id) {
      CAPTURE(seed);
      CAPTURE(id);
      auto kind = pick(10);
      Command c{id, id, kind <= 4 ? "BUY" : "SELL", 95 + pick(10), pick(100)};
      if (kind > 8 && !ref.live.empty()) {
        c.action = kind == 9 ? "CANCEL" : "REPLACE";
        c.order = ref.live[rng.bounded(ref.live.size()).value()].id;
        if (kind == 9)
          c.qty = c.price = 0;
      }
      auto expected = ref.apply(c);
      auto got = book.apply(c);
      REQUIRE(got.status == expected.status);
      REQUIRE(got.fills == expected.fills);
      const auto &s = book.state();
      REQUIRE(s.submitted == ref.submitted);
      REQUIRE(s.canceled == ref.canceled);
      REQUIRE(s.executed == ref.executed);
      REQUIRE(s.submitted == book.resting() + 2 * s.executed + s.canceled);
      for (const auto &order : ref.live)
        REQUIRE(s.orders.at(order.id) == order);
      auto retry = book.apply(c);
      REQUIRE(retry.status == "DUPLICATE");
      REQUIRE(retry.fills.empty());
    }
  }
}
