#include <onemarket/common/json.hpp>
#include <onemarket/common/sha256.hpp>

#include "vectors.hpp"

using namespace onemarket::common;
using namespace vectors;

namespace {

std::string ingest_error(std::string_view text) {
  const auto result = decode_ingest(text);
  return result ? "accepted" : std::string(error_name(result.error().code));
}

std::string nested(std::size_t depth, bool arrays) {
  const std::string open = arrays ? "[" : "{\"a\":";
  std::string out = "{\"a\":";
  for (std::size_t i = 1; i < depth; ++i) out += i + 1 < depth ? open : (arrays ? "[" : "{");
  for (std::size_t i = 1; i < depth; ++i) out += arrays ? "]" : "}";
  return out + "}";
}

std::string encode_error(Json value) {
  JsonObject object;
  REQUIRE(object.insert("a", std::move(value)));
  const auto result = encode_canonical(object);
  return result ? *result : std::string(error_name(result.error()));
}

}  // namespace

// Row counts of canonical-json.v1.json, so that no case disappears unnoticed.
static_assert(std::size(kJsonAccept) == 8);
static_assert(std::size(kJsonReject) == 27);
static_assert(std::size(kNotCanonical) == 6);

TEST_CASE("strict-only rejection vectors") {
  for (const auto& v : kNotCanonical) {
    CAPTURE(v.name);
    const auto input = unhex(v.input_hex);
    REQUIRE(decode_ingest(input));
    const auto strict = decode_canonical(input);
    REQUIRE_FALSE(strict);
    CHECK(error_name(strict.error().code) == v.error);
  }
}

TEST_CASE("accept vectors: ingest, encode, hash, canonical") {
  for (const JsonAccept& v : kJsonAccept) {
    CAPTURE(v.name);
    const std::string input = unhex(v.input_hex);
    const std::string canonical = unhex(v.canonical_hex);
    CHECK(input == v.input);
    CHECK(canonical == v.canonical);

    const auto object = decode_ingest(input);
    REQUIRE(object);
    const auto encoded = encode_canonical(*object);
    REQUIRE(encoded);
    CHECK(*encoded == canonical);
    CHECK(to_hex(sha256(*encoded)) == v.sha256);

    const auto again = decode_canonical(canonical);
    REQUIRE(again);
    CHECK(*again == *object);
    if (input != canonical) {
      const auto strict = decode_canonical(input);
      REQUIRE_FALSE(strict);
      CHECK(strict.error().code == Errc::E_JSON_NOT_CANONICAL);
    }
  }
}

TEST_CASE("reject vectors: the named error in both modes") {
  for (const JsonReject& v : kJsonReject) {
    CAPTURE(v.name);
    const std::string input = unhex(v.input_hex);
    CHECK(ingest_error(input) == v.error);
    const auto strict = decode_canonical(input);
    REQUIRE_FALSE(strict);
    CHECK(error_name(strict.error().code) == v.error);
  }
}

TEST_CASE("nesting depth 32 is accepted, 33 is not, for objects and arrays") {
  for (const bool arrays : {false, true}) {
    CAPTURE(arrays);
    CHECK(ingest_error(nested(32, arrays)) == "accepted");
    CHECK(ingest_error(nested(33, arrays)) == "E_JSON_DEPTH");
    CHECK(ingest_error(nested(100'000, arrays)) == "E_JSON_DEPTH");
  }
}

TEST_CASE("int128 limits") {
  CHECK(ingest_error(R"({"a":170141183460469231731687303715884105727})") == "accepted");
  CHECK(ingest_error(R"({"a":-170141183460469231731687303715884105728})") == "accepted");
  CHECK(ingest_error(R"({"a":-170141183460469231731687303715884105729})") == "E_JSON_RANGE");
  CHECK(ingest_error(R"({"a":1701411834604692317316873037158841057270})") == "E_JSON_RANGE");
  // 2^128 and 2^128 + 1 would wrap to 0 and 1.
  CHECK(ingest_error(R"({"a":340282366920938463463374607431768211456})") == "E_JSON_RANGE");
  CHECK(ingest_error(R"({"a":340282366920938463463374607431768211457})") == "E_JSON_RANGE");
}

TEST_CASE("defects the vectors do not cover") {
  for (const auto& [text, error] : std::initializer_list<std::pair<std::string_view, std::string_view>>{
           {"", "E_JSON_SYNTAX"},
           {" ", "E_JSON_SYNTAX"},
           {"{", "E_JSON_SYNTAX"},
           {R"({"a")", "E_JSON_SYNTAX"},
           {R"({"a":)", "E_JSON_SYNTAX"},
           {R"({"a":1)", "E_JSON_SYNTAX"},
           {R"({"a":"x)", "E_JSON_SYNTAX"},
           {R"({"a":[1)", "E_JSON_SYNTAX"},
           {R"({"a":[1,]})", "E_JSON_SYNTAX"},
           {R"({"a":[,1]})", "E_JSON_SYNTAX"},
           {R"({,"a":1})", "E_JSON_SYNTAX"},
           {R"({"a":1 "b":2})", "E_JSON_SYNTAX"},
           {R"({'a':1})", "E_JSON_SYNTAX"},
           {R"({a:1})", "E_JSON_SYNTAX"},
           {R"({"a":-})", "E_JSON_SYNTAX"},
           {R"({"a":.5})", "E_JSON_SYNTAX"},
           {R"({"a":0x10})", "E_JSON_SYNTAX"},
           {R"({"a":tru})", "E_JSON_SYNTAX"},
           {R"({"a":True})", "E_JSON_SYNTAX"},
           {R"({"a":"\x41"})", "E_JSON_SYNTAX"},
           {R"({"a":"\u12g4"})", "E_JSON_SYNTAX"},
           {R"({"a":"\)", "E_JSON_SYNTAX"},
           {R"({"a":/**/1})", "E_JSON_SYNTAX"},
           {"{}{}", "E_JSON_SYNTAX"},
           {"{\"a\":\f1}", "E_JSON_SYNTAX"},
           {R"({"a":-01})", "E_JSON_NUMBER_FORM"},
           {R"({"a":00})", "E_JSON_NUMBER_FORM"},
           {R"({"a":1E+2})", "E_JSON_NUMBER_FORM"},
           {R"({"":1})", "E_JSON_KEY"},
           {R"({"_a":1})", "E_JSON_KEY"},
           {R"({"a-b":1})", "E_JSON_KEY"},
           {R"({"1a":1})", "E_JSON_KEY"},
           {R"({"a":[{"b":1,"b":2}]})", "E_JSON_DUP_KEY"},
           {R"({"a":[null]})", "E_JSON_NULL"},
           {R"({"a":"\ud83dx"})", "E_JSON_SURROGATE"},
           {R"({"a":"\ud83d\ud83d"})", "E_JSON_SURROGATE"},
           {R"({"a":"\ud83d\n"})", "E_JSON_SURROGATE"},
           {"{\"a\":\"\xc0\x80\"}", "E_JSON_UTF8"},          // overlong NUL
           {"{\"a\":\"\xc1\xbf\"}", "E_JSON_UTF8"},          // overlong U+007F
           {"{\"a\":\"\xe0\x9f\xbf\"}", "E_JSON_UTF8"},      // overlong U+07FF
           {"{\"a\":\"\xf0\x8f\xbf\xbf\"}", "E_JSON_UTF8"},  // overlong U+FFFF
           {"{\"a\":\"\xf4\x90\x80\x80\"}", "E_JSON_UTF8"},  // U+110000
           {"{\"a\":\"\x80\"}", "E_JSON_UTF8"},
           {"{\"a\":\"\xe2\x80\"}", "E_JSON_UTF8"},
       }) {
    CAPTURE(text);
    CHECK(ingest_error(text) == error);
  }
  CHECK(ingest_error(std::string_view("{\"a\":\"\0\"}", 9)) == "E_JSON_NUL");
  CHECK(ingest_error(std::string_view("{}\0", 3)) == "E_JSON_SYNTAX");
}

TEST_CASE("key length 64 is accepted, 65 is not") {
  CHECK(ingest_error("{\"" + std::string(64, 'a') + "\":1}") == "accepted");
  CHECK(ingest_error("{\"" + std::string(65, 'a') + "\":1}") == "E_JSON_KEY");
}

TEST_CASE("UTF-8 boundary characters pass through raw") {
  const std::string text = "{\"a\":\"\x7f\xc2\x80\xdf\xbf\xe0\xa0\x80\xed\x9f\xbf\xee\x80\x80\xef\xbf\xbf\xf0\x90\x80\x80\xf4\x8f\xbf\xbf\"}";
  CHECK(decode_canonical(text).has_value());
  CHECK(encode_canonical(*decode_ingest(
            R"({"a":"\u007F\u0080\u07FF\u0800\uD7FF\uE000\uFFFF\uD800\uDC00\uDBFF\uDFFF"})")) == text);
}

TEST_CASE("canonical mode rejects valid input in any other spelling") {
  for (const std::string_view text : {R"({ "a":1})", R"({"a":1} )", R"({"b":1,"a":2})", R"({"a":"\/"})",
                                      R"({"a":"\u0041"})", R"({"a":"\u000a"})", R"({"a":"\u001F"})", R"({"\u0061":1})"}) {
    CAPTURE(text);
    REQUIRE(decode_ingest(text));
    const auto strict = decode_canonical(text);
    REQUIRE_FALSE(strict);
    CHECK(strict.error().code == Errc::E_JSON_NOT_CANONICAL);
    CHECK(strict.error().offset <= text.size());
  }
}

TEST_CASE("a built object keeps the key rules and the encoder checks the rest") {
  JsonObject object;
  CHECK(object.insert("b", Json::integer(1)));
  CHECK(object.insert("a", Json::boolean(true)));
  CHECK(object.insert("a", Json::integer(2)).error() == Errc::E_JSON_DUP_KEY);
  CHECK(object.insert("A", Json::integer(2)).error() == Errc::E_JSON_KEY);
  CHECK(encode_canonical(object) == R"({"a":true,"b":1})");

  CHECK(encode_error(Json::string("\xff")) == "E_JSON_UTF8");
  CHECK(encode_error(Json::string("\xed\xa0\x80")) == "E_JSON_UTF8");
  CHECK(encode_error(Json::string(std::string(1, '\0'))) == "E_JSON_NUL");
  Json deep = Json::integer(1);
  for (int i = 0; i < 31; ++i) deep = Json::array({deep});
  CHECK(encode_error(deep).starts_with("{\"a\":[["));
  CHECK(encode_error(Json::array({deep})) == "E_JSON_DEPTH");
}
