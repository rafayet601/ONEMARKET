#include <onemarket/common/json.hpp>

#include <algorithm>
#include <cstdint>
#include <utility>

#include "ascii.hpp"

namespace onemarket::common {
namespace {

// ^[a-z][a-z0-9_]{0,63}$
bool is_key(std::string_view text) noexcept {
  return !text.empty() && text.size() <= 64 && is_lower(text[0]) &&
         std::ranges::all_of(text, [](char c) { return is_lower(c) || is_digit(c) || c == '_'; });
}

// Length of the well-formed UTF-8 sequence at the start of `text`, or 0.
// Rejects overlong forms, surrogates and anything above U+10FFFF.
std::size_t utf8_length(std::string_view text) noexcept {
  const auto at = [&](std::size_t i) -> unsigned { return i < text.size() ? static_cast<unsigned char>(text[i]) : 0U; };
  const auto in = [&](std::size_t i, unsigned lo, unsigned hi) { return at(i) >= lo && at(i) <= hi; };
  if (text.empty()) return 0;
  const unsigned lead = at(0);
  if (lead < 0x80) return 1;
  if (lead >= 0xc2 && lead <= 0xdf) return in(1, 0x80, 0xbf) ? 2 : 0;
  if (lead >= 0xe0 && lead <= 0xef) {
    const unsigned lo = lead == 0xe0 ? 0xa0 : 0x80;
    const unsigned hi = lead == 0xed ? 0x9f : 0xbf;
    return in(1, lo, hi) && in(2, 0x80, 0xbf) ? 3 : 0;
  }
  if (lead >= 0xf0 && lead <= 0xf4) {
    const unsigned lo = lead == 0xf0 ? 0x90 : 0x80;
    const unsigned hi = lead == 0xf4 ? 0x8f : 0xbf;
    return in(1, lo, hi) && in(2, 0x80, 0xbf) && in(3, 0x80, 0xbf) ? 4 : 0;
  }
  return 0;
}

void append_utf8(std::string& out, std::uint32_t code_point) {
  const auto put = [&](std::uint32_t byte) { out.push_back(static_cast<char>(static_cast<unsigned char>(byte))); };
  if (code_point < 0x80) {
    put(code_point);
  } else if (code_point < 0x800) {
    put(0xc0 | (code_point >> 6));
    put(0x80 | (code_point & 0x3f));
  } else if (code_point < 0x10000) {
    put(0xe0 | (code_point >> 12));
    put(0x80 | ((code_point >> 6) & 0x3f));
    put(0x80 | (code_point & 0x3f));
  } else {
    put(0xf0 | (code_point >> 18));
    put(0x80 | ((code_point >> 12) & 0x3f));
    put(0x80 | ((code_point >> 6) & 0x3f));
    put(0x80 | (code_point & 0x3f));
  }
}

constexpr std::unexpected<Errc> fail(Errc code) noexcept { return std::unexpected(code); }

// Recursive descent. Recursion stops at kMaxJsonDepth. On failure, pos_ is the
// reported offset.
class Parser {
 public:
  explicit Parser(std::string_view text) noexcept : text_(text) {}

  std::expected<JsonObject, JsonError> document() {
    skip_space();
    std::expected<JsonObject, Errc> root = fail(Errc::E_JSON_SYNTAX);
    if (peek() == '{') {
      root = object(1);
    }
    if (root) {
      skip_space();
      if (pos_ != text_.size()) {
        root = fail(Errc::E_JSON_SYNTAX);
      }
    }
    if (!root) {
      return std::unexpected(JsonError{root.error(), pos_});
    }
    return *std::move(root);
  }

 private:
  // -1 at the end of input, so a NUL byte is not mistaken for it.
  [[nodiscard]] int peek(std::size_t ahead = 0) const noexcept {
    return pos_ + ahead < text_.size() ? static_cast<unsigned char>(text_[pos_ + ahead]) : -1;
  }
  bool take(char c) noexcept {
    if (peek() != c) return false;
    ++pos_;
    return true;
  }
  void skip_space() noexcept {
    while (peek() == ' ' || peek() == '\t' || peek() == '\n' || peek() == '\r') ++pos_;
  }
  bool take_word(std::string_view word) noexcept {
    if (!text_.substr(pos_).starts_with(word)) return false;
    pos_ += word.size();
    return true;
  }

  // `depth` is the nesting level of the value itself if it is a container.
  std::expected<Json, Errc> value(int depth) {
    switch (peek()) {
      case '{': return object(depth).transform([](JsonObject&& v) { return Json::object(std::move(v)); });
      case '[': return array(depth).transform([](JsonArray&& v) { return Json::array(std::move(v)); });
      case '"': return string().transform([](std::string&& v) { return Json::string(std::move(v)); });
      case 't':
        if (take_word("true")) return Json::boolean(true);
        break;
      case 'f':
        if (take_word("false")) return Json::boolean(false);
        break;
      case 'n':
        if (take_word("null")) return fail(Errc::E_JSON_NULL);
        break;
      case '-': case '0': case '1': case '2': case '3': case '4':
      case '5': case '6': case '7': case '8': case '9':
        return number().transform([](Int128 v) { return Json::integer(v); });
      default: break;
    }
    return fail(Errc::E_JSON_SYNTAX);
  }

  std::expected<JsonObject, Errc> object(int depth) {
    if (depth > kMaxJsonDepth) return fail(Errc::E_JSON_DEPTH);
    ++pos_;  // '{'
    std::vector<JsonMember> members;
    skip_space();
    if (take('}')) return JsonObject{};
    do {
      skip_space();
      if (peek() != '"') return fail(Errc::E_JSON_SYNTAX);
      auto key = string();
      if (!key) return fail(key.error());
      if (!is_key(*key)) return fail(Errc::E_JSON_KEY);
      skip_space();
      if (!take(':')) return fail(Errc::E_JSON_SYNTAX);
      skip_space();
      auto item = value(depth + 1);
      if (!item) return fail(item.error());
      members.push_back({*std::move(key), *std::move(item)});
      skip_space();
    } while (take(','));
    if (!take('}')) return fail(Errc::E_JSON_SYNTAX);
    return JsonObject::from_members(std::move(members));
  }

  std::expected<JsonArray, Errc> array(int depth) {
    if (depth > kMaxJsonDepth) return fail(Errc::E_JSON_DEPTH);
    ++pos_;  // '['
    JsonArray items;
    skip_space();
    if (take(']')) return items;
    do {
      skip_space();
      auto item = value(depth + 1);
      if (!item) return fail(item.error());
      items.push_back(*std::move(item));
      skip_space();
    } while (take(','));
    if (!take(']')) return fail(Errc::E_JSON_SYNTAX);
    return items;
  }

  std::expected<Int128, Errc> number() {
    const bool negative = take('-');
    const std::size_t start = pos_;
    while (peek() >= '0' && peek() <= '9') ++pos_;
    const std::string_view digits = text_.substr(start, pos_ - start);
    if (digits.empty()) return fail(Errc::E_JSON_SYNTAX);
    if (peek() == '.' || peek() == 'e' || peek() == 'E' || (digits.size() > 1 && digits[0] == '0') ||
        (negative && digits == "0")) {
      return fail(Errc::E_JSON_NUMBER_FORM);
    }
    return Int128::from_digits(digits, negative).transform_error([](Errc) { return Errc::E_JSON_RANGE; });
  }

  std::expected<std::string, Errc> string() {
    ++pos_;  // '"'
    std::string out;
    for (;;) {
      const int c = peek();
      if (c == '"') {
        ++pos_;
        return out;
      }
      if (c == 0) return fail(Errc::E_JSON_NUL);
      if (c < 0x20) return fail(Errc::E_JSON_SYNTAX);  // control character, or end of input
      if (c == '\\') {
        if (const auto done = escape(out); !done) return fail(done.error());
        continue;
      }
      const std::size_t length = utf8_length(text_.substr(pos_));
      if (length == 0) return fail(Errc::E_JSON_UTF8);
      out.append(text_.substr(pos_, length));
      pos_ += length;
    }
  }

  std::expected<void, Errc> escape(std::string& out) {
    constexpr std::string_view kFrom = "\"\\/bfnrt";
    constexpr std::string_view kTo = "\"\\/\b\f\n\r\t";
    const int kind = peek(1);
    if (kind == 'u') return unicode_escape(out);
    const std::size_t index = kind <= 0 ? kFrom.npos : kFrom.find(static_cast<char>(kind));
    if (index == kFrom.npos) return fail(Errc::E_JSON_SYNTAX);
    out.push_back(kTo[index]);
    pos_ += 2;
    return {};
  }

  std::expected<void, Errc> unicode_escape(std::string& out) {
    const int first = hex4();
    if (first < 0) return fail(Errc::E_JSON_SYNTAX);
    if (first == 0) return fail(Errc::E_JSON_NUL);
    auto code_point = static_cast<std::uint32_t>(first);
    pos_ += 6;
    if (first >= 0xdc00 && first <= 0xdfff) return fail(Errc::E_JSON_SURROGATE);
    if (first >= 0xd800 && first <= 0xdbff) {
      const int second = hex4();
      if (second < 0xdc00 || second > 0xdfff) return fail(Errc::E_JSON_SURROGATE);
      code_point = 0x10000 + ((code_point - 0xd800) << 10) + (static_cast<std::uint32_t>(second) - 0xdc00);
      pos_ += 6;
    }
    append_utf8(out, code_point);
    return {};
  }

  // The value of a \uXXXX escape at pos_, or -1.
  [[nodiscard]] int hex4() const noexcept {
    if (peek() != '\\' || peek(1) != 'u') return -1;
    int out = 0;
    for (std::size_t i = 2; i < 6; ++i) {
      const int c = peek(i);
      int digit = 0;
      if (c >= '0' && c <= '9') {
        digit = c - '0';
      } else if (c >= 'a' && c <= 'f') {
        digit = c - 'a' + 10;
      } else if (c >= 'A' && c <= 'F') {
        digit = c - 'A' + 10;
      } else {
        return -1;
      }
      out = out * 16 + digit;
    }
    return out;
  }

  std::string_view text_;
  std::size_t pos_ = 0;
};

std::expected<void, Errc> append_string(std::string& out, std::string_view text) {
  constexpr std::string_view kHex = "0123456789abcdef";
  out.push_back('"');
  while (!text.empty()) {
    const std::size_t length = utf8_length(text);
    if (length == 0) return fail(Errc::E_JSON_UTF8);
    const char c = text[0];
    switch (c) {
      case '\0': return fail(Errc::E_JSON_NUL);
      case '"': out += "\\\""; break;
      case '\\': out += "\\\\"; break;
      case '\b': out += "\\b"; break;
      case '\t': out += "\\t"; break;
      case '\n': out += "\\n"; break;
      case '\f': out += "\\f"; break;
      case '\r': out += "\\r"; break;
      default:
        if (length == 1 && c < 0x20) {
          out += "\\u00";
          out.push_back(kHex[static_cast<std::size_t>(c >> 4)]);
          out.push_back(kHex[static_cast<std::size_t>(c & 15)]);
        } else {
          out.append(text.substr(0, length));
        }
    }
    text.remove_prefix(length);
  }
  out.push_back('"');
  return {};
}

std::expected<void, Errc> append_object(std::string& out, const JsonObject& object, int depth);

std::expected<void, Errc> append_value(std::string& out, const Json& value, int depth) {
  if (const bool* boolean = value.as_boolean()) {
    out += *boolean ? "true" : "false";
    return {};
  }
  if (const Int128* integer = value.as_integer()) {
    integer->append_to(out);
    return {};
  }
  if (const std::string* string = value.as_string()) {
    return append_string(out, *string);
  }
  if (const JsonObject* object = value.as_object()) {
    return append_object(out, *object, depth);
  }
  if (depth > kMaxJsonDepth) return fail(Errc::E_JSON_DEPTH);
  out.push_back('[');
  const char* separator = "";
  for (const Json& item : *value.as_array()) {
    out += std::exchange(separator, ",");
    if (const auto done = append_value(out, item, depth + 1); !done) return done;
  }
  out.push_back(']');
  return {};
}

std::expected<void, Errc> append_object(std::string& out, const JsonObject& object, int depth) {
  if (depth > kMaxJsonDepth) return fail(Errc::E_JSON_DEPTH);
  out.push_back('{');
  const char* separator = "";
  for (const JsonMember& member : object.members()) {
    out += std::exchange(separator, ",");
    out.push_back('"');
    out += member.key;  // checked on insertion: nothing to escape
    out += "\":";
    if (const auto done = append_value(out, member.value, depth + 1); !done) return done;
  }
  out.push_back('}');
  return {};
}

}  // namespace

JsonObject::JsonObject() noexcept = default;
JsonObject::JsonObject(const JsonObject&) = default;
JsonObject::JsonObject(JsonObject&&) noexcept = default;
JsonObject& JsonObject::operator=(const JsonObject&) = default;
JsonObject& JsonObject::operator=(JsonObject&&) noexcept = default;
JsonObject::~JsonObject() = default;

Json::Json(Data data) : data_(std::move(data)) {}
Json Json::boolean(bool value) { return Json(Data(value)); }
Json Json::integer(Int128 value) { return Json(Data(value)); }
Json Json::string(std::string value) { return Json(Data(std::move(value))); }
Json Json::array(JsonArray value) { return Json(Data(std::move(value))); }
Json Json::object(JsonObject value) { return Json(Data(std::move(value))); }

std::expected<void, Errc> JsonObject::insert(std::string_view key, Json value) {
  if (!is_key(key)) return fail(Errc::E_JSON_KEY);
  const auto at = std::ranges::lower_bound(members_, key, {}, &JsonMember::key);
  if (at != members_.end() && at->key == key) return fail(Errc::E_JSON_DUP_KEY);
  members_.insert(at, JsonMember{std::string(key), std::move(value)});
  return {};
}

std::expected<JsonObject, Errc> JsonObject::from_members(std::vector<JsonMember> members) {
  if (!std::ranges::all_of(members, is_key, &JsonMember::key)) return fail(Errc::E_JSON_KEY);
  std::ranges::sort(members, {}, &JsonMember::key);
  if (std::ranges::adjacent_find(members, {}, &JsonMember::key) != members.end()) {
    return fail(Errc::E_JSON_DUP_KEY);
  }
  JsonObject out;
  out.members_ = std::move(members);
  return out;
}

const Json* JsonObject::find(std::string_view key) const noexcept {
  const auto at = std::ranges::lower_bound(members_, key, {}, &JsonMember::key);
  return at != members_.end() && at->key == key ? &at->value : nullptr;
}

bool operator==(const JsonObject& a, const JsonObject& b) noexcept { return a.members_ == b.members_; }

std::expected<JsonObject, JsonError> decode_ingest(std::string_view text) { return Parser(text).document(); }

std::expected<JsonObject, JsonError> decode_canonical(std::string_view text) {
  auto object = decode_ingest(text);
  if (object) {
    const auto encoded = encode_canonical(*object);
    if (!encoded) return std::unexpected(JsonError{encoded.error(), 0});
    if (*encoded != text) {
      const auto where = std::ranges::mismatch(*encoded, text).in2 - text.begin();
      return std::unexpected(JsonError{Errc::E_JSON_NOT_CANONICAL, static_cast<std::size_t>(where)});
    }
  }
  return object;
}

std::expected<std::string, Errc> encode_canonical(const JsonObject& object) {
  std::string out;
  if (const auto done = append_object(out, object, 1); !done) return fail(done.error());
  return out;
}

}  // namespace onemarket::common
