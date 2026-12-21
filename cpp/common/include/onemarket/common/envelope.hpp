// The event and command envelope (ADR-0002 sections 1 and 5).
#pragma once

#include <cstdint>
#include <expected>
#include <string>
#include <string_view>

#include <onemarket/common/error.hpp>
#include <onemarket/common/json.hpp>
#include <onemarket/common/sha256.hpp>
#include <onemarket/common/time.hpp>
#include <onemarket/common/uuid.hpp>

namespace onemarket::common {

inline constexpr std::size_t kEnvelopeLimit = 65536;
[[nodiscard]] inline std::expected<JsonObject, JsonError> decode_envelope_bytes(std::string_view input) {
  if (input.size() > kEnvelopeLimit) return std::unexpected(JsonError{Errc::E_JSON_SIZE, kEnvelopeLimit});
  return decode_canonical(input);
}

struct Envelope {
  std::string schema;
  UuidV7 event_id;
  std::string source;
  std::uint64_t source_seq;
  BusinessDate business_date;
  std::int64_t occurred_at_ns;
  Digest rule_set_id;
  UuidV7 correlation_id;
  JsonObject payload;
};

struct FieldError {
  Errc code;
  std::string_view field;  // an envelope member name, or empty for E_FIELD_UNKNOWN
};

// Producer is closed. Consumer ignores unknown members, which the returned
// Envelope then lacks: keep the original bytes, never re-encode them.
enum class Profile { Producer, Consumer };

// What the producer of an envelope decides. event_id is derived.
struct EnvelopeInput {
  std::string schema;
  std::string source;
  std::uint64_t source_seq;
  BusinessDate business_date;
  std::int64_t occurred_at_ns;
  Digest rule_set_id;
  UuidV7 correlation_id;
  JsonObject payload;
};
[[nodiscard]] std::expected<Envelope, FieldError> build_envelope(const IdKey& key, EnvelopeInput input);

// Checks the nine envelope fields, including integer ranges and calendar dates.
// The payload belongs to the schema named in `schema` and is not checked here.
[[nodiscard]] std::expected<Envelope, FieldError> parse_envelope(const JsonObject& document, Profile profile);

// Canonical bytes. Fails on a field that parse_envelope would reject.
[[nodiscard]] std::expected<std::string, FieldError> encode_envelope(const Envelope& envelope);

// Typed access for envelope and payload codecs. The integer limits are those of
// x-om-type: E_FIELD_RANGE outside them, E_FIELD_MISSING, E_FIELD_TYPE.
[[nodiscard]] std::expected<std::uint64_t, Errc> uint64_field(const JsonObject& object, std::string_view key) noexcept;
[[nodiscard]] std::expected<std::int64_t, Errc> int64_field(const JsonObject& object, std::string_view key) noexcept;
[[nodiscard]] std::expected<std::string_view, Errc> string_field(const JsonObject& object,
                                                                 std::string_view key) noexcept;

// onemarket.<context>.<event>.v<major>, at most 128 bytes.
[[nodiscard]] bool is_schema_name(std::string_view text) noexcept;

}  // namespace onemarket::common
