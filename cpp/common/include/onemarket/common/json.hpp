// OM-CJSON/1 (ADR-0002 section 2): strict parser and canonical encoder for the
// float-free JSON subset that journals, events and rule packs use.
#pragma once

#include <concepts>
#include <cstddef>
#include <expected>
#include <string>
#include <string_view>
#include <variant>
#include <vector>

#include <onemarket/common/error.hpp>
#include <onemarket/common/int128.hpp>

namespace onemarket::common {

class Json;
struct JsonMember;
using JsonArray = std::vector<Json>;

// Members in ascending key order, with valid and distinct keys.
class JsonObject {
 public:
  // Defaulted in json.cpp, because JsonMember is still incomplete here.
  JsonObject() noexcept;
  JsonObject(const JsonObject&);
  JsonObject(JsonObject&&) noexcept;
  JsonObject& operator=(const JsonObject&);
  JsonObject& operator=(JsonObject&&) noexcept;
  ~JsonObject();

  // E_JSON_KEY or E_JSON_DUP_KEY; the object is then unchanged.
  std::expected<void, Errc> insert(std::string_view key, Json value);

  // Sorts once, so it suits large input. Same errors as insert.
  [[nodiscard]] static std::expected<JsonObject, Errc> from_members(std::vector<JsonMember> members);

  [[nodiscard]] const Json* find(std::string_view key) const noexcept;
  [[nodiscard]] const std::vector<JsonMember>& members() const noexcept { return members_; }

  friend bool operator==(const JsonObject&, const JsonObject&) noexcept;

 private:
  std::vector<JsonMember> members_;
};

// One value. There is no null and no fractional number. Built through named
// functions because a constructor taking bool would also accept a pointer.
class Json {
 public:
  [[nodiscard]] static Json boolean(bool value);
  [[nodiscard]] static Json integer(Int128 value);
  template <std::integral T>
  [[nodiscard]] static Json integer(T value) {
    return integer(Int128(value));
  }
  [[nodiscard]] static Json string(std::string value);
  [[nodiscard]] static Json array(JsonArray value);
  [[nodiscard]] static Json object(JsonObject value);

  // Null pointer when the value has another type.
  [[nodiscard]] const bool* as_boolean() const noexcept { return std::get_if<bool>(&data_); }
  [[nodiscard]] const Int128* as_integer() const noexcept { return std::get_if<Int128>(&data_); }
  [[nodiscard]] const std::string* as_string() const noexcept { return std::get_if<std::string>(&data_); }
  [[nodiscard]] const JsonArray* as_array() const noexcept { return std::get_if<JsonArray>(&data_); }
  [[nodiscard]] const JsonObject* as_object() const noexcept { return std::get_if<JsonObject>(&data_); }

  friend bool operator==(const Json&, const Json&) noexcept = default;

 private:
  using Data = std::variant<bool, Int128, std::string, JsonArray, JsonObject>;
  explicit Json(Data data);
  Data data_;
};

struct JsonMember {
  std::string key;
  Json value;
  friend bool operator==(const JsonMember&, const JsonMember&) noexcept = default;
};

struct JsonError {
  Errc code;
  std::size_t offset;  // byte position where the defect was noticed; diagnostic only
};

inline constexpr int kMaxJsonDepth = 32;

// Accepts insignificant whitespace, any key order and any valid escape. Memory
// is proportional to the input, so the caller bounds the input size.
[[nodiscard]] std::expected<JsonObject, JsonError> decode_ingest(std::string_view text);

// Additionally requires `text` to be the canonical encoding of its value. For
// journals, rule packs and snapshots.
[[nodiscard]] std::expected<JsonObject, JsonError> decode_canonical(std::string_view text);

// Fails with E_JSON_UTF8 or E_JSON_NUL on a bad string and E_JSON_DEPTH on deep
// nesting, so everything it returns passes decode_canonical.
[[nodiscard]] std::expected<std::string, Errc> encode_canonical(const JsonObject& object);

}  // namespace onemarket::common
