#include <onemarket/common/envelope.hpp>

#include <algorithm>
#include <map>

#include "vectors.hpp"

using namespace onemarket::common;
using namespace vectors;

namespace {

std::string result(const std::expected<Envelope, FieldError>& r) {
  return r ? "ok" : std::string(error_name(r.error().code)) + " " + std::string(r.error().field);
}

const Sample& sample(std::string_view file) {
  const auto* found = std::ranges::find(kSamples, file, &Sample::file);
  REQUIRE(found != std::end(kSamples));
  return *found;
}

constexpr std::string_view kCanonicalFile = "valid.trade-executed.canonical.json";

Envelope valid_envelope() {
  return parse_envelope(decode_canonical(sample(kCanonicalFile).bytes).value(), Profile::Producer).value();
}

// The canonical sample with one member replaced.
std::string parse_with(std::string_view key, Json value) {
  std::vector<JsonMember> members;
  const JsonObject document = decode_canonical(sample(kCanonicalFile).bytes).value();
  for (const JsonMember& m : document.members()) {
    if (m.key != key) members.push_back(m);
  }
  members.push_back({std::string(key), std::move(value)});
  return result(parse_envelope(JsonObject::from_members(std::move(members)).value(), Profile::Producer));
}

}  // namespace

static_assert(std::size(kSamples) == 57);

TEST_CASE("the manifest lists every sample file and its SHA-256") {
  std::vector<Text> listed;
  for (const Sample& s : kSamples) {
    CAPTURE(s.file);
    CHECK(to_hex(sha256(s.bytes)) == s.sha256);
    listed.push_back(s.file);
  }
  std::ranges::sort(listed);
  CHECK(std::ranges::equal(listed, kSampleFiles));
}

// What this library says about each rejected sample. Lexical and semantic
// entries must be refused here. Schema entries are the job of the JSON Schema
// layer; the envelope codec catches those about envelope fields, while those
// about the payload pass it because the payload codecs belong to producers.
TEST_CASE("every sample is decided as the manifest says") {
  const std::map<std::string_view, std::string_view> expected = {
      {"invalid.md-tick-missing-label.json", "ok"},
      {"invalid.md-tick-bad-label.json", "ok"},
      {"invalid.md-tick-missing-instrument_id.json", "ok"},
      {"invalid.md-tick-bad-instrument_id.json", "ok"},
      {"invalid.md-tick-missing-kind.json", "ok"},
      {"invalid.md-tick-bad-kind.json", "ok"},
      {"invalid.md-tick-missing-side.json", "ok"},
      {"invalid.md-tick-bad-side.json", "ok"},
      {"invalid.md-tick-missing-price_ticks.json", "ok"},
      {"invalid.md-tick-bad-price_ticks.json", "ok"},
      {"invalid.md-tick-missing-qty_units.json", "ok"},
      {"invalid.md-tick-bad-qty_units.json", "ok"},
      {"invalid.sim-command-missing-command_id.json", "ok"},
      {"invalid.sim-command-bad-command_id.json", "ok"},
      {"invalid.sim-command-missing-order_id.json", "ok"},
      {"invalid.sim-command-bad-order_id.json", "ok"},
      {"invalid.sim-command-missing-action.json", "ok"},
      {"invalid.sim-command-bad-action.json", "ok"},
      {"invalid.sim-command-missing-price_ticks.json", "ok"},
      {"invalid.sim-command-bad-price_ticks.json", "ok"},
      {"invalid.sim-command-missing-qty_units.json", "ok"},
      {"invalid.sim-command-bad-qty_units.json", "ok"},
      {"invalid.sim-outcome-missing-command_id.json", "ok"},
      {"invalid.sim-outcome-bad-command_id.json", "ok"},
      {"invalid.sim-outcome-missing-order_id.json", "ok"},
      {"invalid.sim-outcome-bad-order_id.json", "ok"},
      {"invalid.sim-outcome-missing-status.json", "ok"},
      {"invalid.sim-outcome-bad-status.json", "ok"},
      {"invalid.float-price.json", "E_JSON_NUMBER_FORM"},
      {"invalid.float-price-integral.json", "E_JSON_NUMBER_FORM"},
      {"invalid.exponent-quantity.json", "E_JSON_NUMBER_FORM"},
      {"invalid.duplicate-key.json", "E_JSON_DUP_KEY"},
      {"invalid.null-correlation-id.json", "E_JSON_NULL"},
      {"invalid.missing-source-seq.json", "E_FIELD_MISSING source_seq"},
      {"invalid.source-seq-zero.json", "E_FIELD_RANGE source_seq"},
      {"invalid.source-seq-over-uint64.json", "E_FIELD_RANGE source_seq"},
      {"invalid.string-price.json", "ok"},
      {"invalid.zero-quantity.json", "ok"},
      {"invalid.missing-payload-trade-id.json", "ok"},
      {"invalid.bad-rule-set-id.json", "E_FIELD_FORMAT rule_set_id"},
      {"invalid.uppercase-rule-set-id.json", "E_FIELD_FORMAT rule_set_id"},
      {"invalid.event-id-not-v7.json", "E_FIELD_FORMAT event_id"},
      {"invalid.occurred-at-millis.json", "E_FIELD_FORMAT occurred_at"},
      {"invalid.occurred-at-offset.json", "E_FIELD_FORMAT occurred_at"},
      {"invalid.unknown-field.json", "E_FIELD_UNKNOWN "},
      {"invalid.schema-without-version.json", "E_FIELD_FORMAT schema"},
      {"invalid.business-date-year-zero.json", "E_FIELD_CALENDAR business_date"},
      {"invalid.occurred-at-impossible.json", "E_FIELD_CALENDAR occurred_at"},
      {"invalid.occurred-at-before-1970.json", "E_FIELD_RANGE occurred_at"},
      {"invalid.occurred-at-after-int64.json", "E_FIELD_RANGE occurred_at"},
      {"invalid.business-date-impossible.json", "E_FIELD_CALENDAR business_date"},
  };
  std::map<std::string_view, int> layers;
  for (const Sample& s : kSamples) {
    CAPTURE(s.file);
    ++layers[s.rejected_by];
    const auto document = decode_ingest(s.bytes);
    CHECK(document.has_value() == (s.rejected_by != "lexical"));
    const std::string got = document ? result(parse_envelope(*document, Profile::Producer))
                                     : std::string(error_name(document.error().code));
    if (s.expect == "valid") {
      CHECK(got == "ok");
    } else {
      REQUIRE(expected.contains(s.file));
      CHECK(got == expected.at(s.file));
      if (got != "ok") CHECK(got.substr(0, got.find(' ')) == s.error);
      CHECK((got != "ok" || s.rejected_by == "schema"));
    }
  }
  CHECK(layers == std::map<std::string_view, int>{{"", 6}, {"lexical", 5}, {"schema", 41}, {"semantic", 5}});
}

TEST_CASE("valid samples canonicalize to their pinned bytes") {
  const auto spec = decode_ingest(sample("valid.trade-executed.json").bytes);
  REQUIRE(spec);
  CHECK(encode_canonical(*spec) == std::string(sample(kCanonicalFile).bytes));
  CHECK(decode_canonical(sample("valid.trade-executed.json").bytes).error().code == Errc::E_JSON_NOT_CANONICAL);

  std::size_t canonical = 0;
  for (const Sample& s : kSamples) {
    if (!s.file.ends_with(".canonical.json")) continue;
    CAPTURE(s.file);
    ++canonical;
    const auto document = decode_canonical(s.bytes);
    REQUIRE(document);
    const auto envelope = parse_envelope(*document, Profile::Producer);
    REQUIRE(envelope);
    CHECK(encode_envelope(*envelope).value() == s.bytes);
  }
  CHECK(canonical == 5);
}

TEST_CASE("an envelope built from its inputs equals the canonical sample") {
  JsonObject payload;
  CHECK(payload.insert("trade_id", Json::string("SIM-8871")));
  CHECK(payload.insert("instrument_id", Json::integer(123456)));
  CHECK(payload.insert("buy_order_id", Json::string("E-201")));
  CHECK(payload.insert("sell_order_id", Json::string("E-198")));
  CHECK(payload.insert("price_ticks", Json::integer(10425)));
  CHECK(payload.insert("qty_units", Json::integer(500)));
  const auto envelope = build_envelope(
      IdKey(u64(kUuidMasterSeed)),
      {.schema = "onemarket.trade.executed.v1",
       .source = "exchange-sim",
       .source_seq = 918233,
       .business_date = BusinessDate::parse("2026-12-12").value(),
       .occurred_at_ns = 1797048000123456789,
       .rule_set_id = parse_rule_set_id(kRulePacks[0].hash).value(),
       .correlation_id = UuidV7::parse("01a26868-5e7a-713b-a7d8-c6371509a893").value(),
       .payload = payload});
  REQUIRE(envelope);
  CHECK(encode_envelope(*envelope).value() == sample(kCanonicalFile).bytes);
}

TEST_CASE("event and correlation IDs in the samples and journal vector follow the derivation") {
  const IdKey key(u64(kUuidMasterSeed));
  std::vector<std::string_view> documents{kJournalRecords[1].payload, kJournalRecords[2].payload};
  for (const Sample& s : kSamples) {
    if (s.file.ends_with(".canonical.json")) documents.push_back(s.bytes);
  }
  REQUIRE(documents.size() == 7);
  for (const std::string_view text : documents) {
    CAPTURE(text);
    const Envelope e = parse_envelope(decode_canonical(text).value(), Profile::Producer).value();
    CHECK(key.derive("event", e.source, e.source_seq, e.occurred_at_ns) == e.event_id);
  }
  // Journal record 2 is the root command of record 3.
  const Envelope root = parse_envelope(decode_canonical(documents[0]).value(), Profile::Producer).value();
  const Envelope event = parse_envelope(decode_canonical(documents[1]).value(), Profile::Producer).value();
  CHECK(key.derive("correlation", root.source, root.source_seq, root.occurred_at_ns) == root.correlation_id);
  CHECK(event.correlation_id == root.correlation_id);
}

TEST_CASE("a consumer tolerates unknown members and nothing else") {
  const auto unknown = decode_ingest(sample("invalid.unknown-field.json").bytes).value();
  CHECK(result(parse_envelope(unknown, Profile::Consumer)) == "ok");
  const auto bad_date = decode_ingest(sample("invalid.business-date-impossible.json").bytes).value();
  CHECK(result(parse_envelope(bad_date, Profile::Consumer)) == "E_FIELD_CALENDAR business_date");
}

TEST_CASE("field checks beyond the samples") {
  CHECK(parse_with("source_seq", Json::integer(-1)) == "E_FIELD_RANGE source_seq");
  CHECK(parse_with("source_seq", Json::string("1")) == "E_FIELD_TYPE source_seq");
  CHECK(parse_with("payload", Json::array({})) == "E_FIELD_TYPE payload");
  CHECK(parse_with("source", Json::string("Exchange")) == "E_FIELD_FORMAT source");
  CHECK(parse_with("schema", Json::string("onemarket.trade.executed.v0")) == "E_FIELD_FORMAT schema");
  CHECK(parse_with("business_date", Json::integer(20261212)) == "E_FIELD_TYPE business_date");
  CHECK(result(parse_envelope(JsonObject(), Profile::Producer)) == "E_FIELD_MISSING schema");
  // Each passes the JSON Schema pattern but is not an int64 time from 1970 on.
  CHECK(parse_with("occurred_at", Json::string("2262-04-11T23:47:16.854775808Z")) == "E_FIELD_RANGE occurred_at");
  CHECK(parse_with("occurred_at", Json::string("9999-12-31T23:59:59.999999999Z")) == "E_FIELD_RANGE occurred_at");
  CHECK(parse_with("occurred_at", Json::string("1969-12-31T23:59:59.999999999Z")) == "E_FIELD_RANGE occurred_at");
  CHECK(parse_with("occurred_at", Json::string("2026-02-29T00:00:00.000000000Z")) == "E_FIELD_CALENDAR occurred_at");
}

TEST_CASE("an invalid envelope cannot be encoded") {
  const auto error = [](auto change) {
    Envelope e = valid_envelope();
    change(e);
    const auto r = encode_envelope(e);
    return r ? "ok" : std::string(error_name(r.error().code)) + " " + std::string(r.error().field);
  };
  CHECK(error([](Envelope&) {}) == "ok");
  CHECK(error([](Envelope& e) { e.source_seq = 0; }) == "E_FIELD_RANGE source_seq");
  CHECK(error([](Envelope& e) { e.occurred_at_ns = -1; }) == "E_FIELD_RANGE occurred_at");
  CHECK(error([](Envelope& e) { e.source = "a b"; }) == "E_FIELD_FORMAT source");
  CHECK(error([](Envelope& e) { e.schema = "x"; }) == "E_FIELD_FORMAT schema");
  CHECK(error([](Envelope& e) { CHECK(e.payload.insert("bad", Json::string("\xff"))); }) == "E_JSON_UTF8 payload");
}

TEST_CASE("the encoder writes 65,536 bytes and refuses one more") {
  static_assert(kEnvelopeLimit == 65536);
  const auto encode = [](const std::string& unit, std::size_t count, std::size_t extra) {
    Envelope e = valid_envelope();
    std::string note(extra, 'x');
    for (std::size_t i = 0; i < count; ++i) note += unit;
    REQUIRE(e.payload.insert("note", Json::string(std::move(note))));
    return encode_envelope(e);
  };
  const std::size_t room = 65536 - encode("", 0, 0).value().size();
  // One character is one output byte, then two (escaped), then three (UTF-8), so
  // the limit is seen to count output bytes.
  for (const auto& [unit, width] : {std::pair<std::string, std::size_t>{"x", 1}, {"\"", 2}, {"\xe0\xa6\xa2", 3}}) {
    CAPTURE(width);
    const auto largest = encode(unit, room / width, room % width);
    REQUIRE(largest);
    CHECK(largest->size() == 65536);
    const auto document = decode_envelope_bytes(*largest);
    REQUIRE(document);
    CHECK(encode_envelope(parse_envelope(*document, Profile::Producer).value()).value() == *largest);

    const auto over = encode(unit, room / width, room % width + 1);
    REQUIRE_FALSE(over);
    CHECK(over.error().code == Errc::E_JSON_SIZE);
    CHECK(over.error().field == "payload");
  }
}

// The x-om-type limits that payload codecs will use.
TEST_CASE("typed integer fields enforce int64 and uint64") {
  const JsonObject object = decode_ingest(R"({"i":9223372036854775807,"j":9223372036854775808,"k":-9223372036854775808,
                                             "l":-9223372036854775809,"m":18446744073709551616,"s":"1"})").value();
  CHECK(int64_field(object, "i") == 9223372036854775807);
  CHECK(int64_field(object, "j").error() == Errc::E_FIELD_RANGE);
  CHECK(uint64_field(object, "j") == 9223372036854775808U);
  CHECK(int64_field(object, "k").has_value());
  CHECK(int64_field(object, "l").error() == Errc::E_FIELD_RANGE);
  CHECK(uint64_field(object, "k").error() == Errc::E_FIELD_RANGE);
  CHECK(uint64_field(object, "m").error() == Errc::E_FIELD_RANGE);
  CHECK(int64_field(object, "s").error() == Errc::E_FIELD_TYPE);
  CHECK(int64_field(object, "x").error() == Errc::E_FIELD_MISSING);
  CHECK(string_field(object, "s") == "1");
  CHECK(string_field(object, "i").error() == Errc::E_FIELD_TYPE);
}

TEST_CASE("time limits") {
  CHECK(parse_occurred_at("1970-01-01T00:00:00.000000000Z") == 0);
  CHECK(parse_occurred_at("2262-04-11T23:47:16.854775807Z") == 9223372036854775807);
  CHECK(format_occurred_at(9223372036854775807) == "2262-04-11T23:47:16.854775807Z");
  CHECK(format_occurred_at(-1).error() == Errc::E_FIELD_RANGE);
  for (const std::string_view bad : {"2026-12-12T04:00:60.000000000Z", "2026-12-12T24:00:00.000000000Z",
                                     "2026-12-12 04:00:00.000000000Z", "2026-12-12T04:00:00.000000000z"}) {
    CAPTURE(bad);
    CHECK(parse_occurred_at(bad).error() == Errc::E_FIELD_FORMAT);
  }
}

TEST_CASE("shared date, time and boundary-size cases") {
  static_assert(std::size(kDates) == 15 && std::size(kTimes) == 18 && std::size(kSizes) == 2);
  for (const auto& [text, error] : kDates) {
    CAPTURE(text);
    const auto result = BusinessDate::parse(text);
    REQUIRE(result.has_value() == error.empty());
    if (!result) CHECK(error_name(result.error()) == error);
  }
  for (const auto& [text, ns, error] : kTimes) {
    CAPTURE(text);
    const auto result = parse_occurred_at(text);
    REQUIRE(result.has_value() == error.empty());
    if (result) CHECK(*result == i64(ns));
    else CHECK(error_name(result.error()) == error);
  }
  for (const auto& [prefix, fill, count, suffix, size, error] : kSizes) {
    const auto bytes = std::string(prefix) + std::string(u64(count), fill.front()) + std::string(suffix);
    REQUIRE(bytes.size() == u64(size));
    const auto result = decode_envelope_bytes(bytes);
    REQUIRE(result.has_value() == error.empty());
    if (!result) CHECK(error_name(result.error().code) == error);
  }
}
