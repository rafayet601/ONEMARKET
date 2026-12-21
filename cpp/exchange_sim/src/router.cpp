#include "router.hpp"
#include <algorithm>
#include <limits>
#include <stdexcept>

namespace sim {
namespace {
constexpr std::size_t command_limit = 4096; // Book::apply distinct ID limit

bool valid_shape(const Command &c) {
  return c.id > 0 && c.order > 0 &&
         (c.action == "BUY" || c.action == "SELL" || c.action == "REPLACE" ||
          (c.action == "CANCEL" && c.price == 0 && c.qty == 0));
}
} // namespace

Router::Lane::Lane(Rules config, std::size_t capacity,
                   std::pmr::memory_resource &memory)
    : rules(config), book(config, State(memory)), queue(capacity) {
  final_ids.reserve(capacity);
}

bool Router::Lane::reserve(Num id) {
  const auto &seen = book.state().seen;
  // No need to index pending IDs until even the all-distinct case can fill
  // the book. At that instant, freeze the remaining distinct ID budget.
  if (!final_slots) {
    if (seen.size() + size < command_limit)
      return true;
    final_slots = command_limit - seen.size();
    for (std::size_t i = 0; i < size; ++i) {
      const auto queued = queue[(head + i) % queue.size()].command.id;
      if (!seen.contains(queued))
        final_ids.push_back(queued);
    }
    std::ranges::sort(final_ids);
    final_ids.erase(std::unique(final_ids.begin(), final_ids.end()),
                    final_ids.end());
  }

  // Keep final_ids even after these commands dispatch. Each ID only ever
  // consumes one slot from the frozen budget, including retries in flight.
  if (seen.contains(id))
    return true;
  auto pos = std::ranges::lower_bound(final_ids, id);
  if (pos != final_ids.end() && *pos == id)
    return true;
  if (final_ids.size() >= *final_slots)
    return false;
  final_ids.insert(pos, id);
  return true;
}

Router::Router(const std::map<Num, Rules> &instruments,
               std::size_t capacity_per_instrument,
               std::pmr::memory_resource &memory)
    : ready_(instruments.size()) {
  if (instruments.empty() || capacity_per_instrument == 0 ||
      capacity_per_instrument > command_limit)
    throw std::invalid_argument("invalid router bounds");
  for (const auto &[instrument, rules] : instruments) {
    if (instrument <= 0)
      throw std::invalid_argument("positive instrument ID required");
    lanes_.try_emplace(instrument, rules, capacity_per_instrument, memory);
  }
}

void Router::rollover(Num instrument) {
  auto &lane = lanes_.at(instrument);
  const auto &old = lane.book.state();
  if (lane.size || old.seen.size() != command_limit)
    throw std::logic_error("rollover requires a full, drained epoch");
  // The bounded probe arena is scoped to one session. A continuous stream
  // needs a reclaiming allocator for orders carried across epochs.
  if (old.orders.get_allocator().resource() != std::pmr::get_default_resource())
    throw std::logic_error("rollover requires default book storage");
  constexpr auto epoch = static_cast<Num>(command_limit);

  State next;
  next.submitted = old.submitted;
  next.executed = old.executed;
  next.canceled = old.canceled;
  next.trades = old.trades;
  for (const auto &[id, order] : old.orders) {
    if (!order.qty)
      continue;
    if (next.orders.size() == command_limit)
      throw std::length_error("too many open orders to carry");
    if (order.priority < std::numeric_limits<Num>::min() + epoch)
      throw std::overflow_error("priority horizon");
    auto carried = order;
    carried.priority -= epoch;
    next.orders.emplace_hint(next.orders.end(), id, carried);
  }
  lane.book = Book(lane.rules, std::move(next));
  lane.final_ids.clear();
  lane.final_slots.reset();
}

Admission Router::offer(Num instrument, const Command &command,
                        std::size_t tag) {
  auto it = lanes_.find(instrument);
  if (it == lanes_.end())
    return Admission::Unknown;
  if (!valid_shape(command))
    return Admission::Invalid;
  auto &lane = it->second;
  if (lane.size == lane.queue.size())
    return Admission::Full;
  if (!lane.reserve(command.id))
    return Admission::Limit;

  lane.queue[(lane.head + lane.size) % lane.queue.size()] = {command, tag};
  if (lane.size == 0) {
    ready_[(head_ + active_) % ready_.size()] = instrument;
    ++active_;
  }
  ++lane.size;
  ++pending_;
  return Admission::Queued;
}

std::optional<Dispatch> Router::dispatch() {
  if (!pending_)
    return std::nullopt;
  auto instrument = ready_[head_];
  auto &lane = lanes_.at(instrument);
  auto &entry = lane.queue[lane.head];
  auto result = lane.book.apply(entry.command);
  lane.head = (lane.head + 1) % lane.queue.size();
  --lane.size;
  --pending_;

  // Each nonempty lane occupies exactly one position in the ready ring.
  head_ = (head_ + 1) % ready_.size();
  if (lane.size)
    ready_[(head_ + active_ - 1) % ready_.size()] = instrument;
  else
    --active_;
  return Dispatch{instrument, std::move(entry.command), entry.tag,
                  std::move(result)};
}
} // namespace sim
