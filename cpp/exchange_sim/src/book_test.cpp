#include "order_book.hpp"
#include <array>
#include <doctest/doctest.h>
#include <limits>
#include <stdexcept>
#include <utility>
using namespace sim;
TEST_CASE("rejected changes retain FIFO and a valid replacement resets it") {
  Book b({100, 500, 5, 10, 200});
  REQUIRE(b.apply({1, 1, "BUY", 200, 50}).status == "ACCEPTED");
  REQUIRE(b.apply({2, 2, "BUY", 200, 50}).status == "ACCEPTED");
  CHECK(b.apply({3, 1, "REPLACE", 201, 40}).status == "PRICE_REJECT");
  CHECK(b.apply({4, 1, "REPLACE", 200, 7}).status == "QTY_REJECT");
  CHECK(b.apply({5, 3, "SELL", 100, 10}).fills ==
        std::vector<Fill>{{1, 3, 200, 10}});
  CHECK(b.apply({6, 1, "REPLACE", 200, 40}).status == "REPLACED");
  CHECK(b.apply({7, 4, "SELL", 200, 60}).fills ==
        std::vector<Fill>{{2, 4, 200, 50}, {1, 4, 200, 10}});
  CHECK(b.apply({7, 4, "SELL", 200, 70}).status == "ID_CONFLICT");
  CHECK(b.apply({8, 2, "BUY", 200, 10}).status == "ORDER_EXISTS");
  CHECK(b.apply({9, 1, "CANCEL", 0, 0}).status == "CANCELED");
  CHECK(b.resting() == 0);
  CHECK(b.state().canceled == 70);
  CHECK(b.state().executed == 70);
}
TEST_CASE("limits and disabled adapter") {
  Book b({1, 100, 1, 1, 10});
  CHECK(b.apply({1, 1, "BUY", 1, 11}).status == "QTY_REJECT");
  CHECK(b.apply({2, 2, "SELL", -1, 1}).status == "PRICE_REJECT");
  CHECK(b.apply({3, 1, "REPLACE", 1, 10}).status == "NOT_OPEN");
  CHECK(b.state().submitted == 0);
  DisabledAdapter adapter;
  CHECK_FALSE(adapter.available());
  CHECK(adapter.submit({1, 1, "BUY", 1, 1}).status == "BLOCKED_STAKEHOLDER");
}
TEST_CASE("a full book recognizes retries without admitting new commands") {
  Book b({1, 100, 1, 1, 10});
  for (Num id = 1; id <= 4096; ++id)
    REQUIRE(b.apply({id, id, "BUY", 1, 1}).status == "ACCEPTED");
  CHECK(b.apply({4096, 4096, "BUY", 1, 1}).status == "DUPLICATE");
  CHECK(b.apply({1, 1, "BUY", 2, 1}).status == "ID_CONFLICT");
  CHECK_THROWS_AS(b.apply({4097, 4097, "SELL", 1, 1}), std::length_error);
  CHECK(b.state().seen.size() == 4096);
  CHECK(b.resting() == 4096);
  CHECK(b.state().trades == 0);
}

TEST_CASE("sparse nonmonotonic IDs cannot change a neighboring order") {
  Book b({1, 100, 1, 1, 10});
  REQUIRE(b.apply({9, 9, "SELL", 10, 1}).status == "ACCEPTED");
  CHECK(b.apply({4, 4, "CANCEL", 0, 0}).status == "NOT_OPEN");
  CHECK(b.apply({6, 6, "REPLACE", 10, 2}).status == "NOT_OPEN");
  REQUIRE(b.apply({3, 3, "SELL", 10, 1}).status == "ACCEPTED");
  CHECK(b.apply({5, 5, "BUY", 10, 2}).fills ==
        std::vector<Fill>{{5, 9, 10, 1}, {5, 3, 10, 1}});
  CHECK(b.apply({1, 3, "BUY", 10, 1}).status == "ORDER_EXISTS");
  CHECK(b.resting() == 0);
}

TEST_CASE("empty fixed storage cannot silently fall back to heap allocations") {
  State empty(*std::pmr::null_memory_resource());
  Book b({1, 100, 1, 1, 10}, std::move(empty));
  CHECK_THROWS_AS(b.apply({1, 1, "BUY", 1, 1}), std::bad_alloc);
  CHECK(b.state().seen.empty());
  CHECK(b.state().submitted == 0);
}

TEST_CASE("restored ID hints preserve retries and nonmonotonic order IDs") {
  const Rules r{1, 100, 1, 1, 10};
  const Command maker{91, 42, "BUY", 10, 5};
  Book initial(r);
  REQUIRE(initial.apply(maker).status == "ACCEPTED");
  REQUIRE(initial.apply({11, 12, "BUY", 10, 2}).status == "ACCEPTED");
  Book restored(r, initial.state());
  CHECK(restored.apply(maker).status == "DUPLICATE");
  CHECK(restored.apply({91, 99, "BUY", 10, 5}).status == "ID_CONFLICT");
  CHECK(restored.apply({100, 42, "SELL", 10, 1}).status == "ORDER_EXISTS");
  CHECK(restored.apply({13, 5, "SELL", 10, 7}).fills ==
        std::vector<Fill>{{42, 5, 10, 5}, {12, 5, 10, 2}});
  CHECK(restored.state().seen.size() == 4);
  CHECK(restored.resting() == 0);
}

TEST_CASE("the cumulative quantity horizon still permits cancellation") {
  State state;
  state.submitted = std::numeric_limits<Num>::max();
  state.canceled = state.submitted - 10;
  state.orders.emplace(1, Order{1, 10, 10, -1, true});
  Book book({1, 100, 1, 1, 10}, std::move(state));
  CHECK(book.apply({2, 1, "REPLACE", 10, 1}).status == "QTY_REJECT");
  CHECK(book.resting() == 10);
  CHECK(book.apply({3, 1, "CANCEL", 0, 0}).status == "CANCELED");
  CHECK(book.state().submitted == book.state().canceled);
}

namespace {
constexpr Rules rules{100, 500, 5, 10, 200};

void populate(Book &book) {
  // Priority differs from ID order. Both sides stay open during transfer.
  for (const Command &c : std::vector<Command>{{1, 90, "SELL", 220, 60},
                                               {2, 10, "SELL", 210, 30},
                                               {3, 20, "SELL", 210, 50},
                                               {4, 40, "BUY", 190, 40},
                                               {5, 50, "BUY", 190, 30},
                                               {6, 200, "BUY", 200, 10}})
    REQUIRE(book.apply(c).status == "ACCEPTED");
  REQUIRE(book.apply({7, 200, "CANCEL", 0, 0}).status == "CANCELED");
  REQUIRE(book.apply({8, 6, "BUY", 210, 20}).fills ==
          std::vector<Fill>{{6, 10, 210, 20}});
}

void sweep(Book &book) {
  REQUIRE(book.resting() == 190);
  REQUIRE(book.apply({1, 90, "SELL", 220, 60}).status == "DUPLICATE");
  REQUIRE(book.apply({9, 10, "REPLACE", 210, 20}).status == "REPLACED");
  REQUIRE(book.apply({10, 100, "BUY", 220, 90}).fills ==
          std::vector<Fill>{
              {100, 20, 210, 50}, {100, 10, 210, 20}, {100, 90, 220, 20}});
  REQUIRE(book.apply({11, 11, "SELL", 185, 50}).fills ==
          std::vector<Fill>{{40, 11, 190, 40}, {50, 11, 190, 10}});
  CHECK(book.state().orders.at(90).qty == 40);
  CHECK(book.state().orders.at(50).qty == 20);
  CHECK(book.apply({12, 90, "CANCEL", 0, 0}).status == "CANCELED");
  CHECK(book.apply({13, 50, "CANCEL", 0, 0}).status == "CANCELED");
  CHECK(book.resting() == 0);
  CHECK(book.state().submitted == 400);
  CHECK(book.state().executed == 160);
  CHECK(book.state().trades == 6);
  CHECK(book.state().canceled == 80);
}
} // namespace

TEST_CASE("copies and restored queues refer only to the new book") {
  Book first(rules);
  populate(first);
  Book copy(first), restored(rules, first.state());
  Book assigned({1, 10, 1, 1, 1});
  REQUIRE(assigned.apply({1, 9, "BUY", 1, 1}).status == "ACCEPTED");
  assigned = first;
  auto &alias = assigned;
  assigned = alias;
  assigned = std::move(alias);
  sweep(copy);
  sweep(assigned);
  sweep(restored);
  sweep(first);
}

TEST_CASE("same-resource moves transfer live nodes and their queues") {
  Book source(rules);
  populate(source);
  const auto *maker = &source.state().orders.at(10);
  Book moved(std::move(source));
  REQUIRE(&moved.state().orders.at(10) == maker);
  Book assigned(rules);
  populate(assigned);
  assigned = std::move(moved);
  REQUIRE(&assigned.state().orders.at(10) == maker);
  sweep(assigned);
}

TEST_CASE("assignment across arenas survives destruction of the source pool") {
  std::array<std::byte, 32768> storage{};
  std::pmr::monotonic_buffer_resource arena(storage.data(), storage.size(),
                                            std::pmr::null_memory_resource());
  Book copied(rules, State(arena)), moved(rules, State(arena));
  {
    std::pmr::unsynchronized_pool_resource pool;
    Book source(rules, State(pool));
    populate(source);
    copied = source;
    moved = std::move(source);
  }
  for (auto *book : {&copied, &moved}) {
    CHECK(book->state().orders.get_allocator().resource() == &arena);
    CHECK(book->state().seen.get_allocator().resource() == &arena);
    sweep(*book);
  }
}

TEST_CASE("an exhausted destination cannot adopt another arena's nodes") {
  Book source(rules);
  populate(source);
  Book blocked(rules, State(*std::pmr::null_memory_resource()));
  CHECK_THROWS_AS(blocked = source, std::bad_alloc);
  CHECK_THROWS_AS(blocked = std::move(source), std::bad_alloc);
  CHECK(blocked.state().orders.empty());
  CHECK(blocked.state().seen.empty());
  sweep(source);
}
