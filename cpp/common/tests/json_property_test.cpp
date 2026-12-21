// Round trips against a separate writer, and mutated input.
#include <onemarket/common/json.hpp>

#include <map>
#include <set>

#include "vectors.hpp"

using namespace onemarket::common;
using namespace vectors;

namespace {

// One generated value, written twice: in canonical form and in some other
// valid spelling. This writer is the reference model; it shares no code with
// the encoder.
struct Doc {
  std::string canonical;
  std::string loose;
};

std::string space(TestRandom& random) {
  std::string out;
  while (random.below(3) == 0) out += " \t\n\r"[random.below(4)];
  return out;
}

std::string hex4(unsigned value, bool upper) {
  const std::string_view digits = upper ? "0123456789ABCDEF" : "0123456789abcdef";
  return {digits[value >> 12], digits[value >> 8 & 15], digits[value >> 4 & 15], digits[value & 15]};
}

struct Character {
  std::string_view raw;        // the UTF-8 bytes
  std::string_view canonical;  // how OM-CJSON/1 writes it
  unsigned first, second;      // UTF-16 units; second is 0 outside the surrogate range
};
constexpr Character kCharacters[] = {
    {"a", "a", 'a', 0},
    {"Z", "Z", 'Z', 0},
    {" ", " ", ' ', 0},
    {"/", "/", '/', 0},
    {"<", "<", '<', 0},
    {"\"", "\\\"", '"', 0},
    {"\\", "\\\\", '\\', 0},
    {"\b", "\\b", 8, 0},
    {"\t", "\\t", 9, 0},
    {"\n", "\\n", 10, 0},
    {"\f", "\\f", 12, 0},
    {"\r", "\\r", 13, 0},
    {"\x01", "\\u0001", 1, 0},
    {"\x0b", "\\u000b", 11, 0},
    {"\x1f", "\\u001f", 31, 0},
    {"\x7f", "\x7f", 0x7f, 0},
    {"\xc3\xa9", "\xc3\xa9", 0xe9, 0},
    {"\xe0\xa6\xa2", "\xe0\xa6\xa2", 0x9a2, 0},
    {"\xe2\x80\xa8", "\xe2\x80\xa8", 0x2028, 0},
    {"\xef\xbf\xbf", "\xef\xbf\xbf", 0xffff, 0},
    {"\xf0\x9f\x98\x80", "\xf0\x9f\x98\x80", 0xd83d, 0xde00},
    {"\xf4\x8f\xbf\xbf", "\xf4\x8f\xbf\xbf", 0xdbff, 0xdfff},
};

Doc string(TestRandom& random) {
  Doc out{"\"", "\""};
  for (std::size_t n = random.below(8); n > 0; --n) {
    const Character c = random.pick(kCharacters);
    out.canonical += c.canonical;
    const bool must_escape = c.raw != c.canonical;
    if (random.below(3) == 0) {
      out.loose += "\\u" + hex4(c.first, random.below(2) == 0);
      if (c.second != 0) out.loose += "\\u" + hex4(c.second, random.below(2) == 0);
    } else if (c.raw == "/" && random.below(2) == 0) {
      out.loose += "\\/";
    } else {
      out.loose += must_escape ? c.canonical : c.raw;
    }
  }
  out.canonical += '"';
  out.loose += '"';
  return out;
}

Doc integer(TestRandom& random) {
  constexpr std::string_view kEdges[] = {"0", "-1", "9007199254740993", "18446744073709551615", "-9223372036854775808",
                                         "170141183460469231731687303715884105727",
                                         "-170141183460469231731687303715884105728"};
  std::string text(random.pick(kEdges));
  if (random.below(2) == 0) {
    text = random.below(2) == 0 ? "-" : "";
    text += static_cast<char>('1' + static_cast<int>(random.below(9)));
    for (std::size_t n = random.below(38); n > 0; --n) text += static_cast<char>('0' + static_cast<int>(random.below(10)));
  }
  return {text, text};
}

Doc value(TestRandom& random, int depth);

Doc object(TestRandom& random, int depth) {
  std::map<std::string, Doc> sorted;
  std::vector<std::string> order;
  for (std::size_t n = random.below(5); n > 0; --n) {
    std::string key(1, "abc"[random.below(3)]);
    for (std::size_t k = random.below(3); k > 0; --k) key += "az09_"[random.below(5)];
    if (sorted.emplace(key, value(random, depth + 1)).second) order.push_back(key);
  }
  for (std::size_t i = order.size(); i > 1; --i) std::swap(order[i - 1], order[random.below(i)]);

  Doc out{"{", "{" + space(random)};
  for (const auto& [key, doc] : sorted) {
    out.canonical += (out.canonical.size() > 1 ? ",\"" : "\"") + key + "\":" + doc.canonical;
  }
  for (std::size_t i = 0; i < order.size(); ++i) {
    std::string key = order[i];
    if (random.below(4) == 0) key = "\\u" + hex4(static_cast<unsigned char>(key[0]), false) + key.substr(1);
    out.loose += (i > 0 ? "," + space(random) : "") + "\"" + key + "\"" + space(random) + ":" + space(random) +
                 sorted.at(order[i]).loose + space(random);
  }
  out.canonical += "}";
  out.loose += "}";
  return out;
}

Doc array(TestRandom& random, int depth) {
  Doc out{"[", "[" + space(random)};
  for (std::size_t n = random.below(5), i = 0; i < n; ++i) {
    const Doc item = value(random, depth + 1);
    out.canonical += (i > 0 ? "," : "") + item.canonical;
    out.loose += (i > 0 ? "," + space(random) : "") + item.loose + space(random);
  }
  out.canonical += "]";
  out.loose += "]";
  return out;
}

Doc value(TestRandom& random, int depth) {
  switch (random.below(depth < 6 ? 6 : 4)) {
    case 0: return {"true", "true"};
    case 1: return {"false", "false"};
    case 2: return integer(random);
    case 3: return string(random);
    case 4: return array(random, depth);
    default: return object(random, depth);
  }
}

Doc document(TestRandom& random) {
  Doc out = object(random, 1);
  out.loose = space(random) + out.loose + space(random);
  return out;
}

// Whatever the bytes, decoding either fails inside the input or yields a value
// whose encoding is canonical and stable.
bool decode_is_sound(std::string_view text) {
  const auto loose = decode_ingest(text);
  const auto strict = decode_canonical(text);
  if (!loose) {
    HOLDS(text, loose.error().offset <= text.size());
    HOLDS(text, !strict);
    HOLDS(text, strict.error().code == loose.error().code);
    return false;
  }
  const auto encoded = encode_canonical(*loose);
  HOLDS(text, encoded);
  const auto again = decode_canonical(*encoded);
  HOLDS(text, again);
  HOLDS(text, *again == *loose);
  HOLDS(text, strict.has_value() == (*encoded == text));
  return true;
}

std::string mutate(TestRandom& random, std::string text, const std::string& other) {
  constexpr std::string_view kTokens[] = {"null", "-", "0", ".", "e", ",", ":", "\"", "\\", "\\u", "\\ud83d", "\\u0000",
                                          "{", "}", "[", "]", "\xff", "\xed\xa0\x80", "\xef\xbb\xbf", "99999999999999999999"};
  for (std::size_t n = 1 + random.below(4); n > 0; --n) {
    const std::size_t at = random.below(text.size() + 1);
    const std::size_t length = random.below(6);
    switch (random.below(6)) {
      case 0: text.resize(at); break;
      case 1: text.erase(at, length); break;
      case 2: text.insert(at, random.pick(kTokens)); break;
      case 3: text.insert(at, text.substr(random.below(text.size() + 1), length)); break;
      case 4: text.insert(at, other.substr(random.below(other.size() + 1), 4 * length)); break;
      default:
        if (at < text.size()) text[at] = static_cast<char>(static_cast<unsigned char>(random.next() & 0xff));
    }
  }
  return text;
}

}  // namespace

TEST_CASE("encode(decode(x)) equals the reference writer, whatever the spelling of x") {
  TestRandom random(11);
  std::size_t respelled = 0;
  for (std::size_t i = 0; i < rounds(8'000); ++i) {
    const Doc doc = document(random);
    const auto object = decode_ingest(doc.loose);
    HOLDS(doc.loose, object);
    HOLDS(doc.loose, encode_canonical(*object) == doc.canonical);
    HOLDS(doc.loose, decode_canonical(doc.canonical) == *object);
    const auto strict = decode_canonical(doc.loose);
    HOLDS(doc.loose, strict.has_value() == (doc.loose == doc.canonical));
    if (!strict) {
      ++respelled;
      HOLDS(doc.loose, strict.error().code == Errc::E_JSON_NOT_CANONICAL);
    }
  }
  CHECK(respelled > rounds(4'000));
}

TEST_CASE("every truncation of a document is rejected") {
  for (const Sample& s : kSamples) {
    if (s.expect != "valid") continue;
    const std::string_view body = s.bytes.substr(0, s.bytes.rfind('}'));
    for (std::size_t n = 0; n <= body.size(); ++n) {
      REQUIRE_FALSE(decode_ingest(body.substr(0, n)));
    }
  }
}

TEST_CASE("mutated input never breaks the parser and reaches every error") {
  std::vector<std::string> seeds;
  for (const JsonAccept& v : kJsonAccept) seeds.push_back(unhex(v.input_hex));
  for (const JsonReject& v : kJsonReject) seeds.push_back(unhex(v.input_hex));
  for (const Sample& s : kSamples) seeds.emplace_back(s.bytes);
  TestRandom random(12);
  std::size_t accepted = 0;
  std::set<std::string_view> errors;
  for (std::size_t i = 0; i < rounds(60'000); ++i) {
    const std::string base = i % 2 == 0 ? random.pick(seeds) : document(random).loose;
    const std::string text = mutate(random, base, random.pick(seeds));
    if (decode_is_sound(text)) {
      ++accepted;
    } else {
      errors.insert(error_name(decode_ingest(text).error().code));
    }
  }
  CHECK(accepted > rounds(1'000));
  CHECK(errors.size() == 10);  // all ten codes of ADR-0002 section 2
}
