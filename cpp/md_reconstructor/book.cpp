#include "book.hpp"
#include <limits>
#include <stdexcept>

namespace md {
namespace {
using J = Json;
using Obj = JsonObject;
constexpr auto label = "SYNTHETIC_REFERENCE";
Obj object(std::vector<JsonMember> fields) {
  return Obj::from_members(std::move(fields)).value();
}
std::string text(const Obj &o, const char *key) {
  return std::string(string_field(o, key).value());
}
Num number(const Obj &o, const char *key) {
  return int64_field(o, key).value();
}
const J &field(const Obj &o, const char *key) {
  auto *v = o.find(key);
  require(v, "missing field");
  return *v;
}
Num add(Num current, Num qty) {
  require(qty > 0 && current <= std::numeric_limits<Num>::max() - qty,
          "quantity overflow");
  return current + qty;
}
} // namespace
void require(bool ok, const char *why) {
  if (!ok)
    throw std::runtime_error(why);
}
Limits::Limits(const Obj &pack) {
  rule = sha256(encode_canonical(pack).value());
  effective = text(pack, "effective_from");
  require(text(pack, "label") == label && text(pack, "name") == "syn-book" &&
              number(pack, "revision") == 1 &&
              BusinessDate::parse(effective).has_value(),
          "unsupported pack");
  auto *r = field(pack, "rules").as_object();
  require(r, "missing rules");
  low = number(*r, "min_price_ticks");
  high = number(*r, "max_price_ticks");
  tick = number(*r, "tick");
  lot = number(*r, "lot");
  max_qty = number(*r, "max_qty_units");
  require(low > 0 && high >= low && tick > 0 && lot > 0 && max_qty > 0,
          "invalid bounds");
}

void Reader::receive(std::string_view bytes) try {
  require(!failed_, "reader invalidated");
  auto e =
      parse_envelope(decode_envelope_bytes(bytes).value(), Profile::Producer)
          .value();
  auto seq = e.source_seq;
  require(seq <= max_ticks && e.schema == "onemarket.md.tick.v1" &&
              e.source.starts_with("md-") && e.rule_set_id == limits_.rule &&
              e.payload.members().size() == 6 &&
              text(e.payload, "label") == label,
          "unexpected tick");
  auto digest = sha256(bytes);
  auto [it, fresh] = seen_.emplace(seq, digest);
  if (!fresh) {
    require(it->second == digest, "conflicting duplicate");
    return;
  }
  require(seq >= next_ && !closed_, "sequence regression or data after close");
  if (seq > next_) {
    gap_ = true;
    require(seq - next_ <= window && pending_.size() < window,
            "GAP exceeds reorder window");
    pending_.emplace(seq, std::move(e));
    return;
  }
  apply(e);
  while (!pending_.empty() && pending_.begin()->first == next_) {
    apply(pending_.begin()->second);
    pending_.erase(pending_.begin());
  }
} catch (...) {
  failed_ = true;
  throw;
}

void Reader::check_level(Num price, Num qty) const {
  require(price >= limits_.low && price <= limits_.high &&
              price % limits_.tick == 0 && qty > 0 && qty % limits_.lot == 0,
          "invalid price or quantity");
}

void Reader::apply(const Envelope &e) {
  auto instrument = number(e.payload, "instrument_id");
  auto date = e.business_date.to_string();
  if (next_ == 1) {
    stream_ = e.source;
    date_ = date;
    instrument_ = instrument;
  }
  require(!closed_ && e.source_seq == next_ && stream_ == e.source &&
              instrument_ == instrument && instrument > 0 && date == date_ &&
              date >= limits_.effective &&
              format_occurred_at(e.occurred_at_ns).value().starts_with(date) &&
              time_ <= e.occurred_at_ns,
          "stream or clock mismatch");
  auto kind = text(e.payload, "kind"), side = text(e.payload, "side");
  Num price = number(e.payload, "price_ticks"),
      qty = number(e.payload, "qty_units");
  if (kind == "CLOSE") {
    require(price == 0 && qty == 0 && side == "NONE", "bad close");
    closed_ = true;
  } else {
    check_level(price, qty);
    require(qty <= limits_.max_qty && (side == "BID" || side == "ASK"),
            "invalid depth update");
    bool bid = side == "BID";
    auto &levels = bid ? bids_ : asks_;
    auto key = bid ? -price : price;
    if (kind == "ADD") {
      levels[key] = add(levels[key], qty);
      require(bids_.empty() || asks_.empty() ||
                  -bids_.begin()->first < asks_.begin()->first,
              "crossed book");
    } else {
      auto it = levels.find(key);
      require(it != levels.end() && qty <= it->second, "depth underflow");
      if (kind == "TRADE") {
        require(it == levels.begin(), "trade away from best");
        volume_ = add(volume_, qty);
        ++trades_;
      } else
        require(kind == "REMOVE", "unknown tick");
      it->second -= qty;
      if (!it->second)
        levels.erase(it);
    }
  }
  time_ = e.occurred_at_ns;
  ++next_;
}

JsonObject Reader::state() const {
  auto levels = [](const Levels &side) {
    JsonArray rows;
    for (auto [key, qty] : side)
      rows.push_back(
          J::object(object({{"price_ticks", J::integer(key < 0 ? -key : key)},
                            {"qty_units", J::integer(qty)}})));
    return J::array(std::move(rows));
  };
  return object({{"schema", J::string("onemarket.md.state.v1")},
                 {"label", J::string(label)},
                 {"source", J::string(stream_)},
                 {"business_date", J::string(date_)},
                 {"instrument_id", J::integer(instrument_)},
                 {"rule_set_id", J::string(format_rule_set_id(limits_.rule))},
                 {"last_local_seq", J::integer(next_ - 1)},
                 {"next_source_seq", J::integer(next_)},
                 {"last_logical_time_ns", J::integer(time_)},
                 {"closed", J::boolean(closed_)},
                 {"trades", J::integer(trades_)},
                 {"executed_units", J::integer(volume_)},
                 {"bids", levels(bids_)},
                 {"asks", levels(asks_)}});
}

void Reader::restore(std::string_view bytes, std::string_view pinned_hash) try {
  require(!failed_, "reader invalidated");
  require(seen_.empty() && next_ == 1 && to_hex(sha256(bytes)) == pinned_hash,
          "untrusted checkpoint");
  auto o = decode_canonical(bytes).value();
  next_ = uint64_field(o, "next_source_seq").value();
  time_ = number(o, "last_logical_time_ns");
  date_ = text(o, "business_date");
  instrument_ = number(o, "instrument_id");
  stream_ = text(o, "source");
  volume_ = number(o, "executed_units");
  trades_ = number(o, "trades");
  require(next_ > 1 && next_ <= max_ticks && trades_ >= 0 &&
              static_cast<Seq>(trades_) < next_ && volume_ >= 0 &&
              instrument_ > 0 && time_ >= 0 && is_source_name(stream_) &&
              BusinessDate::parse(date_).has_value() &&
              date_ >= limits_.effective &&
              format_occurred_at(time_).value().starts_with(date_),
          "invalid checkpoint");
  for (bool bid : {true, false}) {
    auto *rows = field(o, bid ? "bids" : "asks").as_array();
    require(rows && rows->size() < next_, "invalid levels");
    for (const auto &row : *rows) {
      auto *level = row.as_object();
      require(level, "invalid level");
      auto price = number(*level, "price_ticks"),
           qty = number(*level, "qty_units");
      check_level(price, qty);
      (bid ? bids_ : asks_).emplace(bid ? -price : price, qty);
    }
  }
  require((bids_.empty() || asks_.empty() ||
           -bids_.begin()->first < asks_.begin()->first) &&
              state() == o,
          "inconsistent checkpoint");
} catch (...) {
  failed_ = true;
  throw;
}

std::string Reader::finish(bool checkpoint) try {
  require(!failed_, "reader invalidated");
  require(!gap_ && pending_.empty(),
          "GAP detected, explicit recovery required");
  require(next_ > 1 && closed_ != checkpoint,
          "GAP missing close or invalid checkpoint");
  return encode_canonical(state()).value();
} catch (...) {
  failed_ = true;
  throw;
}
} // namespace md
