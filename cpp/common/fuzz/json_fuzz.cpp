// libFuzzer target for the OM-CJSON/1 parser. Build with ONEMARKET_FUZZ=ON and
// ONEMARKET_SANITIZE=ON; the corpus folder is seeded from the contract vectors.
#include <onemarket/common/envelope.hpp>
#include <onemarket/common/json.hpp>

#include <cstddef>
#include <cstdint>
#include <cstdlib>

using namespace onemarket::common;

namespace {

void require(bool condition) {
  if (!condition) std::abort();
}

}  // namespace

extern "C" int LLVMFuzzerTestOneInput(const std::uint8_t* data, std::size_t size) {
  const std::string_view text(reinterpret_cast<const char*>(data), size);
  const auto loose = decode_ingest(text);
  const auto strict = decode_canonical(text);
  if (!loose) {
    require(loose.error().offset <= size);
    require(!strict && strict.error().code == loose.error().code);
    return 0;
  }
  // Accepted input has exactly one canonical form, and that form is stable.
  const auto encoded = encode_canonical(*loose);
  require(encoded.has_value());
  const auto again = decode_canonical(*encoded);
  require(again.has_value() && *again == *loose);
  require(strict.has_value() == (*encoded == text));

  if (const auto envelope = parse_envelope(*loose, Profile::Producer)) {
    const auto bytes = encode_envelope(*envelope);
    require(bytes.has_value() && *bytes == *encoded);
  }
  return 0;
}
