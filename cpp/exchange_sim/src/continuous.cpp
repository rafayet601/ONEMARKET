// Private pipe worker. Risk, durability and verified replay belong to the
// controller.
#include "router.hpp"
#include <charconv>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <onemarket/common/environment.hpp>
#include <onemarket/common/sha256.hpp>
#include <stdexcept>
#include <string_view>

namespace {
using namespace sim;
using namespace onemarket::common;
constexpr Num limit = 4096;

void ensure(bool ok) {
  if (!ok)
    throw std::runtime_error("invalid frame or book invariant");
}

struct Frame {
  char bytes[513];
  std::string_view text;

  bool read() {
    if (!std::cin.getline(bytes, sizeof(bytes))) {
      ensure(std::cin.eof() && !std::cin.bad() && std::cin.gcount() == 0);
      return false;
    }
    text = bytes;
    ensure(!std::cin.eof() && !text.empty() && text.back() != ' ' &&
           text.size() + 1 == static_cast<std::size_t>(std::cin.gcount()));
    for (auto ch : text)
      ensure(ch >= ' ' && ch <= '~');
    return true;
  }
  std::string_view word() {
    const auto end = text.find(' ');
    const auto value = text.substr(0, end);
    ensure(!value.empty());
    text.remove_prefix(value.size() +
                       (end == std::string_view::npos ? 0U : 1U));
    return value;
  }
  Num number() {
    const auto token = word();
    Num n{};
    auto [p, err] =
        std::from_chars(token.data(), token.data() + token.size(), n);
    ensure(err == std::errc{} && p == token.data() + token.size());
    return n;
  }
};

struct Cursor {
  Num high{}, live{};
};

class Worker {
  const std::map<Num, Rules> &markets_;
  Router router_;
  std::map<Num, Cursor> cursors_;

public:
  explicit Worker(const std::map<Num, Rules> &markets)
      : markets_(markets), router_(markets, 1) {
    for (const auto &entry : markets)
      cursors_.try_emplace(entry.first);
  }

  Result apply(Num instrument, const Command &c) {
    auto found = cursors_.find(instrument);
    if (found == cursors_.end())
      return {"UNKNOWN", {}};
    auto &cursor = found->second;
    const auto &state = router_.book(instrument).state();
    if (c.id <= 0 || c.order <= 0)
      return {"INVALID", {}};
    if (c.id <= cursor.high) {
      auto old = state.seen.find(c.id);
      if (old == state.seen.end())
        return {"STALE", {}};
      return {old->second == c ? "DUPLICATE" : "ID_CONFLICT", {}};
    }
    if (c.id - cursor.high != 1)
      return {"GAP", {}};
    const bool create = c.action == "BUY" || c.action == "SELL";
    if (create ? c.order != c.id
               : c.action != "REPLACE" &&
                     !(c.action == "CANCEL" && c.price == 0 && c.qty == 0))
      return {"INVALID", {}};
    if ((create && cursor.live == limit) ||
        (c.qty > 0 && c.qty <= markets_.at(instrument).max_qty &&
         state.submitted > std::numeric_limits<Num>::max() - c.qty))
      return {"FULL", {}};

    if (state.seen.size() == limit)
      router_.rollover(instrument);
    ensure(router_.offer(instrument, c) == Admission::Queued);
    auto turn = router_.dispatch();
    ensure(turn && turn->instrument == instrument && turn->command == c);
    auto &result = turn->result;
    const auto &orders = router_.book(instrument).state().orders;
    if (result.status == "CANCELED") {
      --cursor.live;
    } else if (result.status == "ACCEPTED" || result.status == "REPLACED") {
      if (create)
        ++cursor.live;
      if (!orders.at(c.order).qty)
        --cursor.live;
      for (const auto &fill : result.fills) {
        auto maker = fill.buy == c.order ? fill.sell : fill.buy;
        if (!orders.at(maker).qty)
          --cursor.live;
      }
    }
    ensure(cursor.live >= 0 && cursor.live <= limit);
    cursor.high = c.id;
    return std::move(result);
  }

  // Independent controller comparison: include only economic exposure.
  std::string open_hash() const {
    Sha256 hash;
    hash.update("onemarket.open.v1");
    for (const auto &[instrument, cursor] : cursors_) {
      Num live = 0;
      for (const auto &[id, o] : router_.book(instrument).state().orders)
        if (o.qty) {
          ++live;
          for (Num n : {instrument, id, Num(o.buy), o.price, o.qty})
            hash.update_le64(static_cast<std::uint64_t>(n));
        }
      ensure(live == cursor.live);
    }
    return to_hex(hash.finish());
  }

  std::string checkpoint() const {
    Sha256 hash;
    hash.update("onemarket.continuous-book.v1");
    auto put = [&](Num n) { hash.update_le64(static_cast<std::uint64_t>(n)); };
    hash.update_le64(markets_.size());
    for (const auto &[instrument, rules] : markets_) {
      const auto &cursor = cursors_.at(instrument);
      const auto &book = router_.book(instrument);
      const auto &s = book.state();
      ensure(s.submitted == s.canceled + book.resting() + 2 * s.executed);
      for (Num n : {instrument, rules.low, rules.high, rules.tick, rules.lot,
                    rules.max_qty, cursor.high, s.submitted, s.canceled,
                    s.executed, s.trades})
        put(n);
      hash.update_le64(s.seen.size());
      for (const auto &[id, c] : s.seen) {
        for (Num n : {id, c.order, c.price, c.qty})
          put(n);
        hash.update_le64(c.action.size()).update(c.action);
      }
      put(cursor.live);
      Num live = 0;
      for (const auto &[id, o] : s.orders)
        if (o.qty) {
          ++live;
          for (Num n : {id, o.price, o.qty, o.priority, Num(o.buy)})
            put(n);
        }
      ensure(live == cursor.live);
    }
    return to_hex(hash.finish());
  }
};

void run() {
  const auto *env = std::getenv("ONEMARKET_ENV");
  ensure(env && parse_environment(env));
  Frame line;
  ensure(line.read() && line.word() == "SYNTHETIC_REFERENCE");
  const auto count = line.number();
  ensure(count > 0 && count <= 1024 && line.text.empty());
  std::map<Num, Rules> markets;
  for (Num n = 0; n < count; ++n) {
    ensure(line.read());
    auto instrument = line.number();
    Rules rules{line.number(), line.number(), line.number(), line.number(),
                line.number()};
    ensure(line.text.empty() && markets.emplace(instrument, rules).second);
  }
  Worker worker(markets);
  std::cout << "READY\n" << std::flush;
  while (line.read()) {
    if (line.text == "OPEN") {
      const auto hash = worker.open_hash();
      std::cout << "OPEN " << hash;
    } else if (line.text == "CHECK") {
      const auto hash = worker.checkpoint();
      std::cout << "CHECK " << hash;
    } else {
      const auto instrument = line.number();
      const Command c{line.number(), line.number(), std::string(line.word()),
                      line.number(), line.number()};
      ensure(line.text.empty());
      const auto out = worker.apply(instrument, c);
      std::cout << instrument << ' ' << c.id << ' ' << out.status << ' '
                << out.fills.size();
      for (const auto &f : out.fills)
        std::cout << ' ' << f.buy << ' ' << f.sell << ' ' << f.price << ' '
                  << f.qty;
    }
    ensure(static_cast<bool>(std::cout << '\n' << std::flush));
  }
}
} // namespace

int main(int argc, char **) {
  try {
    ensure(argc == 1);
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    run();
    return 0;
  } catch (const std::exception &e) {
    std::cerr << "continuous-book refused: " << e.what() << '\n';
    return 1;
  }
}
