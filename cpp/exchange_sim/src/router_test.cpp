#include "router.hpp"
#include <doctest/doctest.h>
#include <memory>
#include <stdexcept>

using namespace sim;

namespace {
constexpr Rules rules{100, 500, 5, 10, 100};
const std::map<Num, Rules> markets{{10, rules}, {20, rules}, {30, rules}};

Dispatch next(Router &router) {
  const auto before = router.pending();
  auto turn = router.dispatch();
  REQUIRE(turn.has_value());
  REQUIRE(router.pending() + 1 == before);
  return std::move(*turn);
}
} // namespace

TEST_CASE(
    "bounded admission refuses bad input or overload before book mutation") {
  CHECK_THROWS_AS(Router({}, 1), std::invalid_argument);
  CHECK_THROWS_AS(Router({{0, rules}}, 1), std::invalid_argument);
  CHECK_THROWS_AS(Router(markets, 0), std::invalid_argument);
  CHECK_THROWS_AS(Router(markets, 4097), std::invalid_argument);
  Router router(markets, 1);
  CHECK_FALSE(router.dispatch());
  const Command buy{1, 1, "BUY", 200, 10};
  CHECK(router.offer(99, buy) == Admission::Unknown);
  CHECK_THROWS_AS(router.book(99), std::out_of_range);
  CHECK(router.offer(10, {0, 1, "BUY", 200, 10}) == Admission::Invalid);
  CHECK(router.offer(10, {1, -1, "BUY", 200, 10}) == Admission::Invalid);
  CHECK(router.offer(10, {1, 1, "INVALID", 0, 0}) == Admission::Invalid);
  CHECK(router.offer(10, {1, 1, "CANCEL", 1, 0}) == Admission::Invalid);
  CHECK(router.pending() == 0);
  REQUIRE(router.offer(10, buy) == Admission::Queued);
  const Command cancel{2, 1, "CANCEL", 0, 0};
  REQUIRE(router.offer(10, cancel) == Admission::Full);
  CHECK(router.book(10).state().seen.empty());
  CHECK(router.pending() == 1);
  REQUIRE(router.offer(20, buy) == Admission::Queued);
  CHECK(next(router).result.status == "ACCEPTED");
  CHECK(router.book(10).state().seen.size() == 1);
  REQUIRE(router.offer(10, cancel) == Admission::Queued);
  CHECK(next(router).instrument == 20);
  CHECK(next(router).result.status == "CANCELED");
  CHECK(router.book(10).state().canceled == 10);
  CHECK(router.book(20).resting() == 10);
  CHECK_FALSE(router.dispatch());
}

TEST_CASE("isolated books honor price time and instrument-specific rules") {
  Router router({{10, rules}, {20, {100, 500, 10, 10, 100}}}, 4);
  for (Num id : {1, 2}) {
    REQUIRE(router.offer(10, {id, id, "BUY", 205, 20}) == Admission::Queued);
    REQUIRE(router.offer(20, {id, id, "SELL", 200, 20}) == Admission::Queued);
  }
  REQUIRE(router.offer(10, {3, 3, "SELL", 200, 30}) == Admission::Queued);
  REQUIRE(router.offer(20, {3, 3, "BUY", 205, 30}) == Admission::Queued);
  for (int i = 0; i < 4; ++i) {
    auto turn = next(router);
    CHECK(turn.result.status == "ACCEPTED");
    CHECK(turn.result.fills.empty());
  }
  CHECK(next(router).result.fills ==
        std::vector<Fill>{{1, 3, 205, 20}, {2, 3, 205, 10}});
  CHECK(next(router).result.status == "PRICE_REJECT");
  CHECK(router.book(10).resting() == 10);
  CHECK(router.book(20).resting() == 40);
  CHECK(router.book(10).state().trades == 2);
  CHECK(router.book(20).state().trades == 0);
}

TEST_CASE(
    "new and backlogged symbols each get a turn, even across queue wraps") {
  Router router(markets, 2);
  auto push = [&](Num instrument, Num id) {
    REQUIRE(router.offer(instrument, {id, id, "BUY", 200, 10},
                         static_cast<std::size_t>(id)) == Admission::Queued);
  };
  push(30, 1);
  push(30, 2);
  for (Num id = 1; id <= 200; ++id) {
    // The hot queue never empties. The other two arrive once each round.
    push(20, id);
    push(10, id);
    for (Num instrument : {30, 20, 10}) {
      auto turn = next(router);
      CHECK(turn.instrument == instrument);
      CHECK(turn.command.id == id);
      CHECK(turn.tag == static_cast<std::size_t>(id));
      if (instrument == 30)
        push(30, id + 2);
    }
  }
  CHECK(next(router).command.id == 201);
  CHECK(next(router).command.id == 202);
  CHECK_FALSE(router.dispatch());
}

TEST_CASE("unique ID budget accounts for pending retries and conflicts") {
  Router router(markets, 8);
  const auto buy = [](Num id) { return Command{id, id, "BUY", 200, 10}; };
  for (Num id = 1; id <= 4093; ++id) {
    REQUIRE(router.offer(10, buy(id)) == Admission::Queued);
    REQUIRE(next(router).result.status == "ACCEPTED");
  }
  for (Num id : {4094, 4094, 1, 4095, 4096})
    REQUIRE(router.offer(10, buy(id)) == Admission::Queued);
  CHECK(router.offer(10, buy(4097)) == Admission::Limit);
  CHECK(router.offer(10, buy(4096)) == Admission::Queued);
  CHECK(router.offer(10, {4096, 1, "SELL", 200, 10}) == Admission::Queued);
  for (const auto *status : {"ACCEPTED", "DUPLICATE", "DUPLICATE", "ACCEPTED",
                             "ACCEPTED", "DUPLICATE", "ID_CONFLICT"})
    CHECK(next(router).result.status == status);
  CHECK(router.offer(10, buy(4097)) == Admission::Limit);
  REQUIRE(router.offer(10, buy(1)) == Admission::Queued);
  CHECK(next(router).result.status == "DUPLICATE");
  CHECK(router.book(10).state().seen.size() == 4096);
  CHECK(router.book(10).resting() == 40960);
  REQUIRE(router.offer(20, buy(4097)) == Admission::Queued);
  CHECK(next(router).result.status == "ACCEPTED");
  CHECK_FALSE(router.dispatch());
}

TEST_CASE("repeated schedules agree with replay on independent books") {
  using Receipt =
      std::tuple<Num, Command, std::size_t, std::string, std::vector<Fill>>;
  auto run = [] {
    Router router(markets, 7);
    std::vector<Receipt> receipts;
    std::map<Num, Book> replay;
    for (const auto &[id, config] : markets)
      replay.try_emplace(id, config);
    auto step = [&] {
      auto turn = next(router);
      auto expected = replay.at(turn.instrument).apply(turn.command);
      REQUIRE(turn.result.status == expected.status);
      REQUIRE(turn.result.fills == expected.fills);
      receipts.emplace_back(turn.instrument, turn.command, turn.tag,
                            turn.result.status, turn.result.fills);
    };
    std::size_t queued = 0;
    for (Num i = 1; i <= 600; ++i) {
      const Num symbol = i % 5 == 0 ? 20 : (i % 7 == 0 ? 30 : 10);
      auto status =
          router.offer(symbol, {i, i, i % 2 ? "BUY" : "SELL", 200, 20},
                       static_cast<std::size_t>(i));
      if (status == Admission::Queued)
        ++queued;
      else
        REQUIRE(status == Admission::Full);
      if (i % 3)
        step();
    }
    while (router.pending())
      step();
    REQUIRE(receipts.size() == queued);
    for (const auto &[id, expected] : replay) {
      const auto &book = router.book(id);
      const auto &s = book.state();
      CHECK(s.orders == expected.state().orders);
      CHECK(s.seen == expected.state().seen);
      CHECK(s.submitted == book.resting() + s.canceled + 2 * s.executed);
    }
    return receipts;
  };
  const auto first = run();
  CHECK(first == run());
}

TEST_CASE("arena storage preserves responses and can be reclaimed between "
          "sealed sessions") {
  auto bytes = std::make_unique_for_overwrite<std::byte[]>(2U << 20);
  for (int epoch = 0; epoch < 2; ++epoch) {
    std::pmr::monotonic_buffer_resource arena(bytes.get(), 2U << 20,
                                              std::pmr::null_memory_resource());
    Router router(markets, 64, arena);
    const auto &s = router.book(10).state();
    CHECK(s.seen.get_allocator().resource() == &arena);
    CHECK(s.orders.get_allocator().resource() == &arena);
    CHECK(s.seen.empty());
    // All makers maximize the number of live tree nodes for this workload.
    for (Num id = 1; id <= 4096; ++id) {
      REQUIRE(router.offer(10, {id, id, "SELL", 200, 10}) == Admission::Queued);
      REQUIRE(next(router).result.status == "ACCEPTED");
    }
    CHECK(s.orders.size() == 4096);
    CHECK(router.book(10).resting() == 40960);
    CHECK_THROWS_AS(router.rollover(10), std::logic_error);
    CHECK(s.seen.size() == 4096);
  }
}

TEST_CASE("continuous rollover carries price-time and totals across a drained "
          "epoch") {
  Router router(markets, 4);
  CHECK_THROWS_AS(router.rollover(10), std::logic_error);
  auto send = [&](Command c) {
    REQUIRE(router.offer(10, c) == Admission::Queued);
    return next(router).result;
  };
  REQUIRE(send({1, 1, "SELL", 200, 20}).status == "ACCEPTED");
  REQUIRE(send({2, 2, "BUY", 200, 10}).fills.size() == 1);
  REQUIRE(send({3, 1, "CANCEL", 0, 0}).status == "CANCELED");
  for (Num id = 4; id <= 4094; ++id)
    REQUIRE(send({id, id, "BUY", 0, 10}).status == "PRICE_REJECT");
  // Order IDs deliberately disagree with arrival order.
  REQUIRE(send({4095, 7, "SELL", 200, 10}).status == "ACCEPTED");
  const Command last{4096, 3, "SELL", 200, 10};
  REQUIRE(send(last).status == "ACCEPTED");
  CHECK(router.offer(10, {4097, 4, "SELL", 200, 10}) == Admission::Limit);
  REQUIRE(router.offer(10, last) == Admission::Queued);
  CHECK_THROWS_AS(router.rollover(10), std::logic_error);
  CHECK(next(router).result.status == "DUPLICATE");

  REQUIRE(router.offer(20, {1, 1, "BUY", 200, 10}) == Admission::Queued);
  router.rollover(10);
  CHECK(next(router).instrument == 20);
  const auto &s = router.book(10).state();
  CHECK(s.seen.empty());
  REQUIRE(s.orders.size() == 2);
  CHECK(s.orders.at(7).priority == -1);
  CHECK(s.orders.at(3).priority == 0);
  CHECK(s.submitted == 50);
  CHECK(s.canceled == 10);
  CHECK(s.executed == 10);
  CHECK(s.trades == 1);
  CHECK(send({4097, 4, "SELL", 200, 10}).status == "ACCEPTED");
  CHECK(send({4098, 5, "BUY", 200, 30}).fills ==
        std::vector<Fill>{{5, 7, 200, 10}, {5, 3, 200, 10}, {5, 4, 200, 10}});
  CHECK(s.trades == 4);
  CHECK(s.submitted == s.canceled + 2 * s.executed);
  CHECK(router.book(20).resting() == 10);
}
