#pragma once
#include <cstdint>
#include <functional>
#include <map>
#include <memory_resource>
#include <string>
#include <tuple>
#include <vector>

namespace sim {
using Num = std::int64_t;
struct Rules {
  Num low, high, tick, lot, max_qty;
};
struct Command {
  Num id, order;
  std::string action;
  Num price, qty;
  bool operator==(const Command &) const = default;
};
struct Order {
  Num id, price, qty, priority;
  bool buy;
  bool operator==(const Order &) const = default;
};
struct Fill {
  Num buy, sell, price, qty;
  bool operator==(const Fill &) const = default;
};
struct Result {
  std::string status;
  std::vector<Fill> fills;
};
struct State {
  State() = default;
  explicit State(std::pmr::memory_resource &memory)
      : seen(&memory), orders(&memory) {}
  State(const State &source, std::pmr::memory_resource &memory)
      : seen(source.seen, &memory), orders(source.orders, &memory),
        submitted(source.submitted), canceled(source.canceled),
        executed(source.executed), trades(source.trades) {}
  std::pmr::map<Num, Command> seen;
  // Closed IDs remain until the current epoch is sealed.
  std::pmr::map<Num, Order> orders;
  Num submitted{}, canceled{}, executed{}, trades{};
};

class Book {
public:
  explicit Book(Rules rules, State initial = {});
  Book(const Book &other);
  Book(Book &&) = default;
  Book &operator=(const Book &other);
  Book &operator=(Book &&other);
  Result apply(const Command &c);
  const State &state() const { return state_; }
  Num resting() const;

private:
  // A live order's node stays in state_.orders for the whole epoch.
  using Queue =
      std::pmr::map<std::pair<Num, Num>, std::reference_wrapper<Order>>;
  Rules rules_;
  State state_;
  Queue bids_, asks_;
  // Derived lookup hints, rebuilt from canonical state on restore.
  Num max_command_{}, max_order_{};
  void install(Book next);
  void enqueue(Order &o);
  void cancel(Order &o);
};

// No vendor protocol or credentials are available in this phase.
struct AuthorizedAdapter {
  virtual ~AuthorizedAdapter() = default;
  virtual bool available() const noexcept = 0;
  virtual Result submit(const Command &) = 0;
};
struct DisabledAdapter final : AuthorizedAdapter {
  bool available() const noexcept override { return false; }
  Result submit(const Command &) override {
    return {"BLOCKED_STAKEHOLDER", {}};
  }
};
} // namespace sim
