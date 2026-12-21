#pragma once

#include "order_book.hpp"
#include <cstddef>
#include <optional>

namespace sim {

enum class Admission { Queued, Unknown, Full, Limit, Invalid };
struct Dispatch {
  Num instrument;
  Command command;
  std::size_t tag;
  Result result;
};

// One thread owns the fixed instrument set for a single synthetic session.
class Router {
public:
  Router(const std::map<Num, Rules> &instruments,
         std::size_t capacity_per_instrument,
         std::pmr::memory_resource &memory = *std::pmr::get_default_resource());
  [[nodiscard]] Admission offer(Num instrument, const Command &command,
                                std::size_t tag = 0);
  [[nodiscard]] std::optional<Dispatch> dispatch();
  // Only the continuous driver may forget a completed epoch after persisting
  // its receipts. The per-symbol command namespace is owned by that driver.
  void rollover(Num instrument);
  std::size_t pending() const { return pending_; }
  const Book &book(Num instrument) const { return lanes_.at(instrument).book; }

private:
  struct Pending {
    Command command;
    std::size_t tag;
  };
  struct Lane {
    Rules rules;
    Book book;
    std::vector<Pending> queue;
    std::size_t head{}, size{};
    std::optional<std::size_t> final_slots;
    std::vector<Num> final_ids;

    Lane(Rules config, std::size_t capacity, std::pmr::memory_resource &memory);
    bool reserve(Num id);
  };
  std::map<Num, Lane> lanes_;
  std::vector<Num> ready_;
  std::size_t head_{}, active_{}, pending_{};
};

} // namespace sim
