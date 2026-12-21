#pragma once
#include <map>
#include <onemarket/common/envelope.hpp>
#include <vector>

namespace md {
using namespace onemarket::common;
using Num = std::int64_t;
using Seq = std::uint64_t;
constexpr Seq max_ticks = 4096 * 3 + 1;
constexpr Seq window = 32;

void require(bool ok, const char *why);

struct Limits {
  Digest rule;
  Num low, high, tick, lot, max_qty;
  std::string effective;
  explicit Limits(const JsonObject &pack);
};

// One finite synthetic stream. Refusals are terminal, so discard the reader
// after any exception. No state is published before finish() succeeds.
class Reader {
public:
  explicit Reader(Limits limits) : limits_(std::move(limits)) {}
  void receive(std::string_view bytes);
  void restore(std::string_view bytes, std::string_view pinned_hash);
  std::string finish(bool checkpoint = false);
  Seq next() const { return next_; }
  bool gapped() const { return gap_; }
  std::size_t buffered() const { return pending_.size(); }

private:
  // Negative bid keys put the best price first on both sides.
  using Levels = std::map<Num, Num>;
  Levels bids_, asks_;
  Limits limits_;
  std::string stream_, date_;
  Num instrument_{}, time_{}, volume_{}, trades_{};
  Seq next_ = 1;
  bool closed_ = false, gap_ = false, failed_ = false;
  std::map<Seq, Envelope> pending_;
  std::map<Seq, Digest> seen_;
  void apply(const Envelope &e);
  void check_level(Num price, Num qty) const;
  JsonObject state() const;
};
} // namespace md
