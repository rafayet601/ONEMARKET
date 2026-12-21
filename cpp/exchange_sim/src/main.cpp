#include "journal.hpp"
#include "order_book.hpp"
#include <charconv>
#include <csignal>
#include <cstdlib>
#include <functional>
#include <iostream>
#include <limits>
#include <onemarket/common/envelope.hpp>
#include <onemarket/common/environment.hpp>
#include <optional>
#include <stdexcept>

namespace sim {
using J = Json;
using Obj = JsonObject;
using Str = std::string;
void valid(bool ok, const char *why = "invalid synthetic input") {
  if (!ok)
    throw std::invalid_argument(why);
}
Obj object(std::vector<JsonMember> fields) {
  return Obj::from_members(std::move(fields)).value();
}
Str encode(const Obj &obj) { return encode_canonical(obj).value(); }
Str text(const Obj &o, const char *key) {
  return Str(string_field(o, key).value());
}
Num num(const Obj &o, const char *key) { return int64_field(o, key).value(); }
const J &field(const Obj &o, const char *key) {
  auto v = o.find(key);
  valid(v != nullptr);
  return *v;
}
const Obj &obj(const J &v) {
  valid(v.as_object() != nullptr);
  return *v.as_object();
}
const JsonArray &array(const Obj &o, const char *key) {
  auto a = field(o, key).as_array();
  valid(a != nullptr);
  return *a;
}
constexpr auto label = "SYNTHETIC_REFERENCE";
constexpr auto source = "exchange-sim";
Command command(const Obj &o) {
  valid(o.members().size() == 5);
  Command c{num(o, "command_id"), num(o, "order_id"), text(o, "action"),
            num(o, "price_ticks"), num(o, "qty_units")};
  valid(c.id > 0 && c.order > 0);
  valid(c.action == "BUY" || c.action == "SELL" || c.action == "REPLACE" ||
            (c.action == "CANCEL" && c.price == 0 && c.qty == 0),
        "invalid command");
  return c;
}
Rules market(const Obj &pack, const BusinessDate &date) {
  valid(pack.members().size() == 9 &&
            text(pack, "schema") == "onemarket.rule_pack.v1" &&
            text(pack, "name") == "syn-book" && num(pack, "revision") == 1 &&
            text(pack, "scope") == "market" && text(pack, "label") == label &&
            array(pack, "blocked_by").empty() &&
            array(pack, "requires").empty() &&
            BusinessDate::parse(text(pack, "effective_from")).value() <= date,
        "inactive or unsupported pack");
  const auto &r = obj(field(pack, "rules"));
  valid(r.members().size() == 8 && text(r, "matching") == "PRICE_TIME" &&
            text(r, "pricing") == "RESTING" &&
            text(r, "replace") == "RESET_PRIORITY",
        "unknown market rule");
  return {num(r, "min_price_ticks"), num(r, "max_price_ticks"), num(r, "tick"),
          num(r, "lot"), num(r, "max_qty_units")};
}
J order_id(Num id) { return J::string("O-" + std::to_string(id)); }
Obj state_doc(const State &s, std::size_t seq, Num time, std::uint64_t next) {
  JsonArray orders, seen;
  for (const auto &[id, o] : s.orders)
    orders.push_back(J::object(object({{"order_id", J::integer(id)},
                                       {"price_ticks", J::integer(o.price)},
                                       {"qty_units", J::integer(o.qty)},
                                       {"priority", J::integer(o.priority)},
                                       {"buy", J::boolean(o.buy)}})));
  for (const auto &[id, c] : s.seen)
    seen.push_back(J::object(object({{"command_id", J::integer(id)},
                                     {"order_id", J::integer(c.order)},
                                     {"action", J::string(c.action)},
                                     {"price_ticks", J::integer(c.price)},
                                     {"qty_units", J::integer(c.qty)}})));
  return object({{"schema", J::string("onemarket.sim.state.v1")},
                 {"last_local_seq", J::integer(seq)},
                 {"last_logical_time_ns", J::integer(time)},
                 {"next_source_seq", J::integer(next)},
                 {"submitted_units", J::integer(s.submitted)},
                 {"canceled_units", J::integer(s.canceled)},
                 {"executed_units", J::integer(s.executed)},
                 {"trades", J::integer(s.trades)},
                 {"orders", J::array(std::move(orders))},
                 {"seen", J::array(std::move(seen))}});
}
// Only invoked after byte comparison with the independently regenerated
// snapshot.
State restore(const Obj &state) {
  State s;
  s.submitted = num(state, "submitted_units");
  s.canceled = num(state, "canceled_units");
  s.executed = num(state, "executed_units");
  s.trades = num(state, "trades");
  for (const auto &v : array(state, "orders")) {
    const auto &o = obj(v);
    const auto id = num(o, "order_id");
    auto side = field(o, "buy").as_boolean();
    valid(side != nullptr);
    s.orders.emplace(id, Order{id, num(o, "price_ticks"), num(o, "qty_units"),
                               num(o, "priority"), *side});
  }
  for (const auto &v : array(state, "seen")) {
    auto c = command(obj(v));
    s.seen.emplace(c.id, c);
  }
  return s;
}
Obj recover_script(const fs::path &dir, std::size_t capacity) {
  auto inputs = journal_inputs(dir, capacity);
  auto genesis = decode_canonical(inputs.front()).value();
  const auto &service = obj(field(genesis, "service"));
  const auto &ids = array(genesis, "rule_set_ids");
  valid(ids.size() == 1);
  JsonArray commands;
  for (std::size_t i = 1; i < inputs.size(); ++i) {
    auto raw = decode_envelope_bytes(inputs[i]).value();
    auto envelope = parse_envelope(raw, Profile::Producer).value();
    valid(envelope.schema == "onemarket.sim.command.v1" &&
          envelope.source == "oms" && envelope.source_seq == i);
    commands.push_back(J::object(std::move(envelope.payload)));
  }
  return object({{"label", field(genesis, "label")},
                 {"master_seed", field(genesis, "master_seed")},
                 {"business_date", field(genesis, "business_date")},
                 {"start_time_ns", field(genesis, "start_time_ns")},
                 {"step_ns", field(service, "step_ns")},
                 {"instrument_id", field(service, "instrument_id")},
                 {"rule_set_id", ids.front()},
                 {"commands", J::array(std::move(commands))}});
}
struct Scenario {
  const Obj &script;
  const Obj &pack;
  const JsonArray &commands = array(script, "commands");
  BusinessDate date =
      BusinessDate::parse(text(script, "business_date")).value();
  Num start = num(script, "start_time_ns"), step = num(script, "step_ns"),
      instrument = num(script, "instrument_id");
  std::uint64_t seed = uint64_field(script, "master_seed").value();
  Digest rule = sha256(encode(pack));
  Rules rules = market(pack, date);
  IdKey key{seed};
  void validate() const {
    valid(script.members().size() == 8 && text(script, "label") == label &&
              text(script, "rule_set_id") == format_rule_set_id(rule),
          "scenario label or rule hash mismatch");
    valid(instrument > 0 && start >= 0 && step > 0 && step <= 1000000000 &&
              !commands.empty() && commands.size() <= 4096,
          "invalid clock, instrument or length");
    valid(start <= std::numeric_limits<Num>::max() -
                       step * static_cast<Num>(commands.size()),
          "clock overflow");
    valid(
        format_occurred_at(start).value().starts_with(date.to_string()) &&
            format_occurred_at(start + step * static_cast<Num>(commands.size()))
                .value()
                .starts_with(date.to_string()),
        "outside scripted business date");
  }
  Str genesis() const {
    auto input =
        object({{"name", J::string("script")},
                {"sha256", J::string(to_hex(sha256(encode(script))))}});
    auto service = object({{"instrument_id", J::integer(instrument)},
                           {"step_ns", J::integer(step)},
                           {"profile", J::string("fixture-v1")}});
    return encode(object(
        {{"schema", J::string("onemarket.run_config.v1")},
         {"label", J::string(label)},
         {"source", J::string(source)},
         {"master_seed", J::integer(seed)},
         {"start_time_ns", J::integer(start)},
         {"business_date", J::string(date.to_string())},
         {"rule_set_ids", J::array({J::string(format_rule_set_id(rule))})},
         {"inputs", J::array({J::object(input)})},
         {"service", J::object(service)}}));
  }
};
// Publish only after persist() has verified the complete source journal.
// A trade consumes resting depth. Only the unfilled incoming remainder adds
// depth.
struct Feed {
  Str stream;
  std::uint64_t seq = 0;
  Str bytes;
  void project(const Scenario &config, const UuidV7 &correlation, Num time,
               const Order &prior, const Command &cmd, const Result &result,
               const State &state, bool last) {
    auto tick = [&](Str kind, Str side, Num price, Num qty) {
      auto payload = object({{"label", J::string(label)},
                             {"instrument_id", J::integer(config.instrument)},
                             {"kind", J::string(std::move(kind))},
                             {"side", J::string(std::move(side))},
                             {"price_ticks", J::integer(price)},
                             {"qty_units", J::integer(qty)}});
      auto e =
          build_envelope(config.key,
                         {"onemarket.md.tick.v1", stream, ++seq, config.date,
                          time, config.rule, correlation, std::move(payload)})
              .value();
      bytes += encode_envelope(e).value() + "\n";
    };
    if (result.status == "CANCELED" || result.status == "REPLACED")
      tick("REMOVE", prior.buy ? "BID" : "ASK", prior.price, prior.qty);
    if (result.status == "ACCEPTED" || result.status == "REPLACED") {
      const auto &order = state.orders.at(cmd.order);
      for (const auto &f : result.fills)
        tick("TRADE", order.buy ? "ASK" : "BID", f.price, f.qty);
      if (order.qty)
        tick("ADD", order.buy ? "BID" : "ASK", order.price, order.qty);
    }
    if (last)
      tick("CLOSE", "NONE", 0, 0);
  }
};
struct Run {
  const Scenario &config;
  Book book;
  Plan plan;
  std::uint64_t next = 1;
  Str final_state;
  JsonArray events;
  std::optional<Feed> feed;
  explicit Run(const Scenario &c)
      : config(c), book(c.rules), plan(c.genesis(), c.start) {}
  void apply(std::size_t index) {
    const auto &input = obj(config.commands[index]);
    const auto cmd = command(input);
    auto time = config.start + config.step * static_cast<Num>(index + 1);
    auto correlation =
        config.key.derive("correlation", "oms", index + 1, time).value();
    auto append = [&](unsigned kind, const Str &schema, Obj payload) {
      auto e = build_envelope(config.key, {schema, kind == 2 ? "oms" : source,
                                           kind == 2 ? index + 1 : next++,
                                           config.date, time, config.rule,
                                           correlation, std::move(payload)})
                   .value();
      auto bytes = encode_envelope(e).value();
      plan.add(kind, time, bytes);
      if (kind == 3)
        events.push_back(J::object(decode_canonical(bytes).value()));
    };
    append(2, "onemarket.sim.command.v1", input);
    Order prior{};
    if (feed && book.state().orders.contains(cmd.order))
      prior = book.state().orders.at(cmd.order);
    const auto result = book.apply(cmd);
    if (feed)
      feed->project(config, correlation, time, prior, cmd, result, book.state(),
                    index + 1 == config.commands.size());
    append(3, "onemarket.sim.outcome.v1",
           object({{"command_id", J::integer(cmd.id)},
                   {"order_id", J::integer(cmd.order)},
                   {"status", J::string(result.status)}}));
    for (const auto &f : result.fills) {
      append(3, "onemarket.trade.executed.v1",
             object({{"instrument_id", J::integer(config.instrument)},
                     {"buy_order_id", order_id(f.buy)},
                     {"sell_order_id", order_id(f.sell)},
                     {"trade_id", J::string("SIM-" + std::to_string(next))},
                     {"price_ticks", J::integer(f.price)},
                     {"qty_units", J::integer(f.qty)}}));
    }
    plan.records.back().boundary = true;
    if (index + 1 == config.commands.size() / 2 ||
        index + 1 == config.commands.size()) {
      final_state =
          encode(state_doc(book.state(), plan.records.size(), time, next));
      plan.checkpoint(final_state);
    }
  }
  void check_snapshot(std::size_t seq, std::string_view bytes) const {
    auto state = decode_canonical(bytes).value();
    auto remaining = config.commands.size();
    if (seq != plan.records.size())
      remaining /= 2;
    Run suffix(config);
    suffix.book = Book(config.rules, restore(state));
    suffix.next = uint64_field(state, "next_source_seq").value();
    suffix.plan.records.assign(plan.records.begin(),
                               plan.records.begin() +
                                   static_cast<std::ptrdiff_t>(seq));
    suffix.final_state = Str(bytes);
    for (auto i = remaining; i < config.commands.size(); ++i)
      suffix.apply(i);
    valid(suffix.final_state == final_state &&
              suffix.plan.records.back().chain == plan.records.back().chain,
          "snapshot replay divergence");
  }
  Str report(bool verbose) {
    const auto &s = book.state();
    auto resting = book.resting();
    valid(s.submitted == s.canceled + resting + 2 * s.executed,
          "quantity reconciliation failed");
    auto report =
        object({{"label", J::string(label)},
                {"journal_hash", J::string(to_hex(plan.records.back().chain))},
                {"state_hash", J::string(to_hex(sha256(final_state)))},
                {"records", J::integer(plan.records.size())},
                {"commands", J::integer(config.commands.size())},
                {"trades", J::integer(s.trades)},
                {"executed_units", J::integer(s.executed)},
                {"submitted_units", J::integer(s.submitted)},
                {"resting_units", J::integer(resting)},
                {"canceled_units", J::integer(s.canceled)}});
    if (verbose) {
      report.insert("events", J::array(std::move(events))).value();
      report.insert("state", J::object(decode_canonical(final_state).value()))
          .value();
    }
    return encode(report);
  }
};
#ifdef SIM_TEST_FAULTS
void inject_fault(const char *point, std::size_t seq) {
  const auto name = Str(point) + "-" + std::to_string(seq);
  const auto *when = std::getenv("SIM_TEST_CRASH");
  if (when && name == when)
    std::raise(SIGKILL);
  const auto *pause = std::getenv("SIM_TEST_PAUSE");
  if (pause && name == pause) {
    std::cerr << "paused " << name << std::endl;
    Str action;
    valid(std::getline(std::cin, action) && action == "continue",
          "injected persistence failure");
  }
}
#endif
int run(int argc, char **argv) {
  auto *env = std::getenv("ONEMARKET_ENV");
  valid(env && parse_environment(env), "ONEMARKET_ENV must be DEV or SIM");
  valid(argc >= 5 && argc <= 9,
        "usage: exchange-sim run|resume|replay SESSION "
        "PACK DIRECTORY [segment_bytes] [--events|--feed] "
        "[--commit-groups=N] [--journal-stats]");
  Str action = argv[1];
  valid(action == "run" || action == "resume" || action == "replay",
        "unknown action");
  Mode mode = action == "run"      ? Mode::Run
              : action == "resume" ? Mode::Resume
                                   : Mode::Replay;
  std::size_t capacity = 65536;
  bool verbose = false, publish = false, timing = false;
  std::optional<std::size_t> groups;
  for (int i = 5; i < argc; ++i) {
    std::string_view a = argv[i];
    constexpr std::string_view prefix = "--commit-groups=";
    if (a.starts_with(prefix)) {
      valid(!groups && mode != Mode::Replay, "unexpected --commit-groups");
      a.remove_prefix(prefix.size());
      std::size_t count{};
      auto [ptr, ec] = std::from_chars(a.data(), a.data() + a.size(), count);
      valid(ec == std::errc{} && ptr == a.data() + a.size() && count > 0 &&
                count <= max_commit_groups && a.front() != '0',
            "invalid commit group bound");
      groups = count;
      continue;
    }
    if (a == "--journal-stats") {
      valid(!timing && mode != Mode::Replay, "unexpected --journal-stats");
      timing = true;
      continue;
    }
    if (a == "--feed") {
      valid(mode == Mode::Replay && !verbose && !publish,
            "feed requires verified replay");
      publish = true;
      continue;
    }
    if (a == "--events") {
      valid(!publish && !verbose);
      verbose = true;
      continue;
    }
    auto [ptr, ec] = std::from_chars(a.data(), a.data() + a.size(), capacity);
    valid(i == 5 && ec == std::errc{} && ptr == a.data() + a.size(),
          "invalid capacity");
  }
  auto session = mode == Mode::Replay && std::string_view(argv[2]) == "-"
                     ? recover_script(argv[4], capacity)
                     : decode_ingest(read_file(argv[2], 1048576)).value();
  auto pack = decode_ingest(read_file(argv[3], 65536)).value();
  Scenario c{session, pack};
  c.validate();
  Run result(c);
  if (publish) {
    result.feed.emplace();
    result.feed->stream = "md-" + to_hex(result.plan.config).substr(0, 60);
  }
  for (std::size_t i = 0; i < c.commands.size(); ++i)
    result.apply(i);
  auto output = result.report(verbose);
  Hook hook = nullptr;
#ifdef SIM_TEST_FAULTS
  hook = inject_fault;
#endif
  auto stats = persist(
      result.plan, argv[4], mode, capacity,
      [&](auto seq, auto data) { result.check_snapshot(seq, data); }, hook,
      groups.value_or(1), timing);
  if (publish)
    std::cout << result.feed->bytes;
  else
    std::cout << output << '\n';
  valid(static_cast<bool>(std::cout.flush()), "output failure");
  if (timing)
    std::cerr << encode(object(
                     {{"schema", J::string("onemarket.journal.stats.v1")},
                      {"label", J::string(label)},
                      {"commit_groups", J::integer(groups.value_or(1))},
                      {"groups", J::integer(stats.groups)},
                      {"commits", J::integer(stats.commits)},
                      {"segments", J::integer(stats.segments)},
                      {"write_ns", J::integer(stats.write_ns)},
                      {"sync_ns", J::integer(stats.sync_ns)},
                      {"mark_ns", J::integer(stats.mark_ns)},
                      {"persist_ns", J::integer(stats.persist_ns)}}))
              << '\n';
  return 0;
}
} // namespace sim
int main(int argc, char **argv) {
  try {
    return sim::run(argc, argv);
  } catch (const std::exception &e) {
    std::cerr << "exchange-sim refused: " << e.what() << '\n';
    return 1;
  }
}
