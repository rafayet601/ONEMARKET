#include <onemarket/common/envelope.hpp>

#include <algorithm>
#include <array>
#include <utility>

#include "ascii.hpp"

namespace onemarket::common {
namespace {

constexpr std::array<std::string_view, 9> kFields = {
    "business_date", "correlation_id", "event_id", "occurred_at", "payload",
    "rule_set_id",   "schema",         "source",   "source_seq"};

std::unexpected<FieldError> fail(Errc code, std::string_view field) noexcept {
  return std::unexpected(FieldError{code, field});
}

template <class T>
std::expected<T, Errc> integer_field(const JsonObject& object, std::string_view key) noexcept {
  const Json* value = object.find(key);
  if (value == nullptr) return std::unexpected(Errc::E_FIELD_MISSING);
  const Int128* integer = value->as_integer();
  if (integer == nullptr) return std::unexpected(Errc::E_FIELD_TYPE);
  return integer->narrow<T>().transform_error([](Errc) { return Errc::E_FIELD_RANGE; });
}

// The fields whose C++ type does not already guarantee validity.
std::expected<void, FieldError> check(const Envelope& envelope) noexcept {
  if (!is_schema_name(envelope.schema)) return fail(Errc::E_FIELD_FORMAT, "schema");
  if (!is_source_name(envelope.source)) return fail(Errc::E_FIELD_FORMAT, "source");
  if (envelope.source_seq == 0) return fail(Errc::E_FIELD_RANGE, "source_seq");
  if (envelope.occurred_at_ns < 0) return fail(Errc::E_FIELD_RANGE, "occurred_at");
  return {};
}

// [a-z][a-z0-9_]*, removed from the front of `text`.
bool take_segment(std::string_view& text) noexcept {
  if (text.empty() || !is_lower(text[0])) return false;
  const auto end = std::ranges::find_if_not(text, [](char c) { return is_lower(c) || is_digit(c) || c == '_'; });
  text.remove_prefix(static_cast<std::size_t>(end - text.begin()));
  return true;
}

bool take_literal(std::string_view& text, std::string_view literal) noexcept {
  if (!text.starts_with(literal)) return false;
  text.remove_prefix(literal.size());
  return true;
}

}  // namespace

bool is_schema_name(std::string_view text) noexcept {
  return text.size() <= 128 && take_literal(text, "onemarket.") && take_segment(text) && take_literal(text, ".") &&
         take_segment(text) && take_literal(text, ".v") && !text.empty() && text[0] != '0' &&
         std::ranges::all_of(text, is_digit);
}

std::expected<std::uint64_t, Errc> uint64_field(const JsonObject& object, std::string_view key) noexcept {
  return integer_field<std::uint64_t>(object, key);
}

std::expected<std::int64_t, Errc> int64_field(const JsonObject& object, std::string_view key) noexcept {
  return integer_field<std::int64_t>(object, key);
}

std::expected<std::string_view, Errc> string_field(const JsonObject& object, std::string_view key) noexcept {
  const Json* value = object.find(key);
  if (value == nullptr) return std::unexpected(Errc::E_FIELD_MISSING);
  const std::string* string = value->as_string();
  if (string == nullptr) return std::unexpected(Errc::E_FIELD_TYPE);
  return *string;
}

std::expected<Envelope, FieldError> build_envelope(const IdKey& key, EnvelopeInput input) {
  auto event_id = key.derive("event", input.source, input.source_seq, input.occurred_at_ns);
  if (!event_id) {
    return fail(event_id.error(), event_id.error() == Errc::E_FIELD_RANGE ? "occurred_at" : "source");
  }
  Envelope out{.schema = std::move(input.schema),
               .event_id = *event_id,
               .source = std::move(input.source),
               .source_seq = input.source_seq,
               .business_date = input.business_date,
               .occurred_at_ns = input.occurred_at_ns,
               .rule_set_id = input.rule_set_id,
               .correlation_id = input.correlation_id,
               .payload = std::move(input.payload)};
  if (const auto valid = check(out); !valid) return std::unexpected(valid.error());
  return out;
}

std::expected<Envelope, FieldError> parse_envelope(const JsonObject& document, Profile profile) {
  if (profile == Profile::Producer) {
    for (const JsonMember& member : document.members()) {
      if (!std::ranges::contains(kFields, member.key)) return fail(Errc::E_FIELD_UNKNOWN, "");
    }
  }

  // Reads a text field and converts it; the first failure wins.
  std::expected<void, FieldError> status;
  const auto text = [&](std::string_view field, auto convert) {
    auto value = string_field(document, field).and_then(convert);
    if (!value && status) status = fail(value.error(), field);
    return value;
  };
  const auto plain = [](std::string_view s) -> std::expected<std::string_view, Errc> { return s; };

  const auto schema = text("schema", plain);
  const auto event_id = text("event_id", UuidV7::parse);
  const auto source = text("source", plain);
  const auto source_seq = uint64_field(document, "source_seq");
  if (!source_seq && status) status = fail(source_seq.error(), "source_seq");
  const auto business_date = text("business_date", BusinessDate::parse);
  const auto occurred_at = text("occurred_at", parse_occurred_at);
  const auto rule_set_id = text("rule_set_id", parse_rule_set_id);
  const auto correlation_id = text("correlation_id", UuidV7::parse);
  const Json* payload = document.find("payload");
  if (status && payload == nullptr) status = fail(Errc::E_FIELD_MISSING, "payload");
  if (status && payload->as_object() == nullptr) status = fail(Errc::E_FIELD_TYPE, "payload");
  if (!status) return std::unexpected(status.error());

  Envelope out{.schema = std::string(*schema),
               .event_id = *event_id,
               .source = std::string(*source),
               .source_seq = *source_seq,
               .business_date = *business_date,
               .occurred_at_ns = *occurred_at,
               .rule_set_id = *rule_set_id,
               .correlation_id = *correlation_id,
               .payload = *payload->as_object()};
  if (const auto valid = check(out); !valid) return std::unexpected(valid.error());
  return out;
}

std::expected<std::string, FieldError> encode_envelope(const Envelope& envelope) {
  if (const auto valid = check(envelope); !valid) return std::unexpected(valid.error());
  const auto occurred_at = format_occurred_at(envelope.occurred_at_ns);
  if (!occurred_at) return fail(occurred_at.error(), "occurred_at");

  std::vector<JsonMember> members;
  members.reserve(kFields.size());
  const auto add = [&](std::string_view key, Json value) { members.push_back({std::string(key), std::move(value)}); };
  add("business_date", Json::string(envelope.business_date.to_string()));
  add("correlation_id", Json::string(envelope.correlation_id.to_string()));
  add("event_id", Json::string(envelope.event_id.to_string()));
  add("occurred_at", Json::string(*occurred_at));
  add("payload", Json::object(envelope.payload));
  add("rule_set_id", Json::string(format_rule_set_id(envelope.rule_set_id)));
  add("schema", Json::string(envelope.schema));
  add("source", Json::string(envelope.source));
  add("source_seq", Json::integer(envelope.source_seq));

  auto bytes = JsonObject::from_members(std::move(members)).and_then(encode_canonical);
  // Every field above is ASCII by now, so only the payload can fail.
  if (!bytes) return fail(bytes.error(), "payload");
  if (bytes->size() > kEnvelopeLimit) return fail(Errc::E_JSON_SIZE, "payload");
  return *std::move(bytes);
}

}  // namespace onemarket::common
