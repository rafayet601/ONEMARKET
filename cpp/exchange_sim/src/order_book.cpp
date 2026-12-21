#include "order_book.hpp"
#include <algorithm>
#include <limits>
#include <stdexcept>
namespace sim {
namespace {
auto key(const Order &o) {
  return std::pair{o.buy ? -o.price : o.price, o.priority};
}
} // namespace
Book::Book(Rules rules, State initial)
    : rules_(rules), state_(std::move(initial)),
      bids_(state_.orders.get_allocator().resource()),
      asks_(state_.orders.get_allocator().resource()) {
  if (rules.low < 1 || rules.high < rules.low || rules.tick < 1 ||
      rules.lot < 1 || rules.max_qty < 1 || rules.max_qty > 1000000000000LL)
    throw std::invalid_argument("unsafe market bounds");
  if (!state_.seen.empty())
    max_command_ = state_.seen.rbegin()->first;
  if (!state_.orders.empty())
    max_order_ = state_.orders.rbegin()->first;
  for (auto &[id, o] : state_.orders)
    if (o.qty)
      enqueue(o);
}
Book::Book(const Book &other) : Book(other.rules_, other.state_) {}

Book &Book::operator=(const Book &other) {
  if (this != &other) {
    // Build the new index entirely on the destination resource first.
    auto &dest = *state_.orders.get_allocator().resource();
    install(Book(other.rules_, State(other.state_, dest)));
  }
  return *this;
}

Book &Book::operator=(Book &&other) {
  if (this == &other)
    return *this;
  // Moving between arenas could relocate every order. Rebuild instead.
  if (state_.orders.get_allocator().resource() !=
      other.state_.orders.get_allocator().resource())
    return *this = other;
  install(std::move(other));
  return *this;
}

void Book::install(Book next) {
  // Both books have the same order and queue allocators. Swap whole trees
  // to preserve every maker reference, including during epoch rollover.
  state_.seen = std::move(next.state_.seen);
  state_.orders.swap(next.state_.orders);
  bids_.swap(next.bids_);
  asks_.swap(next.asks_);
  rules_ = next.rules_;
  state_.submitted = next.state_.submitted;
  state_.canceled = next.state_.canceled;
  state_.executed = next.state_.executed;
  state_.trades = next.state_.trades;
  max_command_ = next.max_command_;
  max_order_ = next.max_order_;
}

void Book::enqueue(Order &o) {
  if (!(o.buy ? bids_ : asks_).emplace(key(o), std::ref(o)).second)
    throw std::logic_error("duplicate priority");
}
void Book::cancel(Order &o) {
  (o.buy ? bids_ : asks_).erase(key(o));
  state_.canceled += o.qty;
  o.qty = 0;
}
Num Book::resting() const {
  Num total = 0;
  for (const auto &[id, o] : state_.orders)
    total += o.qty;
  return total;
}
Result Book::apply(const Command &c) {
  if (c.id <= 0 || c.order <= 0)
    throw std::invalid_argument("positive IDs required");
  auto &s = state_;
  // Retries consume no capacity, even after the final unique command.
  auto entry = c.id > max_command_ ? s.seen.end() : s.seen.lower_bound(c.id);
  if (entry != s.seen.end() && entry->first == c.id)
    return {entry->second == c ? "DUPLICATE" : "ID_CONFLICT", {}};
  if (s.seen.size() >= 4096)
    throw std::length_error("command limit");
  s.seen.emplace_hint(entry, c.id, c);
  max_command_ = std::max(max_command_, c.id);
  // Reuse the lookup for insertion after validation. A lower bound can
  // point to a different (larger) ID when the caller skips identifiers.
  auto old =
      c.order > max_order_ ? s.orders.end() : s.orders.lower_bound(c.order);
  const bool exists = old != s.orders.end() && old->first == c.order;
  const bool change = c.action == "REPLACE" || c.action == "CANCEL";
  if (change) {
    if (!exists || old->second.qty == 0)
      return {"NOT_OPEN", {}};
    if (c.action == "CANCEL") {
      cancel(old->second);
      return {"CANCELED", {}};
    }
  } else {
    if (c.action != "BUY" && c.action != "SELL")
      throw std::invalid_argument("unknown action");
    if (exists)
      return {"ORDER_EXISTS", {}};
  }
  if (c.price < rules_.low || c.price > rules_.high ||
      c.price % rules_.tick != 0)
    return {"PRICE_REJECT", {}};
  if (c.qty < 1 || c.qty > rules_.max_qty || c.qty % rules_.lot != 0 ||
      s.submitted > std::numeric_limits<Num>::max() - c.qty)
    return {"QTY_REJECT", {}};
  // Validate before releasing a replaced order's queue position.
  const bool buy = change ? old->second.buy : c.action == "BUY";
  if (change)
    cancel(old->second);
  else {
    old = s.orders.try_emplace(old, c.order);
    max_order_ = std::max(max_order_, c.order);
  }
  auto &incoming = old->second;
  incoming = {c.order, c.price, c.qty, static_cast<Num>(s.seen.size()), buy};
  s.submitted += c.qty;
  Result result{change ? "REPLACED" : "ACCEPTED", {}};
  auto &opposite = buy ? asks_ : bids_;
  while (incoming.qty > 0 && !opposite.empty()) {
    auto &maker = opposite.begin()->second.get();
    if (buy ? maker.price > c.price : maker.price < c.price)
      break;
    const Num qty = std::min(incoming.qty, maker.qty);
    result.fills.push_back(
        {buy ? c.order : maker.id, buy ? maker.id : c.order, maker.price, qty});
    incoming.qty -= qty;
    maker.qty -= qty;
    s.executed += qty;
    ++s.trades;
    if (!maker.qty)
      opposite.erase(opposite.begin());
  }
  if (incoming.qty)
    enqueue(incoming);
  return result;
}
} // namespace sim
