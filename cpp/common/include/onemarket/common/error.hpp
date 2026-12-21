// Error codes shared by the common library. ADR-0002, ADR-0003 and ADR-0005
// define when each is returned. The notes here only summarize them.
#pragma once

#include <string_view>

namespace onemarket::common {

enum class Errc {
  // ADR-0002 section 2, OM-CJSON/1. The size limit is in section 1.
  E_JSON_SIZE,  // raw input, before parsing, and encoder output
  E_JSON_SYNTAX,
  E_JSON_UTF8,
  E_JSON_SURROGATE,
  E_JSON_NUL,
  E_JSON_KEY,
  E_JSON_DUP_KEY,
  E_JSON_NULL,
  E_JSON_NUMBER_FORM,
  E_JSON_RANGE,
  E_JSON_DEPTH,
  E_JSON_NOT_CANONICAL,  // canonical mode only: valid input, but not its canonical bytes

  // ADR-0002 sections 1 and 3, envelope fields.
  E_FIELD_RANGE,
  E_FIELD_MISSING,
  E_FIELD_UNKNOWN,   // producer profile only
  E_FIELD_TYPE,      // another JSON type
  E_FIELD_FORMAT,    // wrong pattern or length, or date and time digits out of range
  E_FIELD_CALENDAR,  // well-formed date that does not exist, year 0000 included

  // ADR-0003, fixed point.
  E_FP_OVERFLOW,
  E_FP_SYNTAX,
  E_FP_PRECISION,
  E_FP_OFF_TICK,
  E_FP_ARGUMENT,  // divisor < 1, tick value < 1, unset or unknown mode, exponent > 18
  E_FP_CURRENCY,  // malformed or mixed currency

  // ADR-0005 section 3, PRNG.
  E_PRNG_ARGUMENT,  // zero state, bad purpose, n = 0, lo > hi, num > den, den = 0, zero or overflowing sum
};

[[nodiscard]] constexpr std::string_view error_name(Errc code) noexcept {
  switch (code) {
    case Errc::E_JSON_SIZE: return "E_JSON_SIZE";
    case Errc::E_JSON_SYNTAX: return "E_JSON_SYNTAX";
    case Errc::E_JSON_UTF8: return "E_JSON_UTF8";
    case Errc::E_JSON_SURROGATE: return "E_JSON_SURROGATE";
    case Errc::E_JSON_NUL: return "E_JSON_NUL";
    case Errc::E_JSON_KEY: return "E_JSON_KEY";
    case Errc::E_JSON_DUP_KEY: return "E_JSON_DUP_KEY";
    case Errc::E_JSON_NULL: return "E_JSON_NULL";
    case Errc::E_JSON_NUMBER_FORM: return "E_JSON_NUMBER_FORM";
    case Errc::E_JSON_RANGE: return "E_JSON_RANGE";
    case Errc::E_JSON_DEPTH: return "E_JSON_DEPTH";
    case Errc::E_JSON_NOT_CANONICAL: return "E_JSON_NOT_CANONICAL";
    case Errc::E_FIELD_RANGE: return "E_FIELD_RANGE";
    case Errc::E_FIELD_MISSING: return "E_FIELD_MISSING";
    case Errc::E_FIELD_UNKNOWN: return "E_FIELD_UNKNOWN";
    case Errc::E_FIELD_TYPE: return "E_FIELD_TYPE";
    case Errc::E_FIELD_FORMAT: return "E_FIELD_FORMAT";
    case Errc::E_FIELD_CALENDAR: return "E_FIELD_CALENDAR";
    case Errc::E_FP_OVERFLOW: return "E_FP_OVERFLOW";
    case Errc::E_FP_SYNTAX: return "E_FP_SYNTAX";
    case Errc::E_FP_PRECISION: return "E_FP_PRECISION";
    case Errc::E_FP_OFF_TICK: return "E_FP_OFF_TICK";
    case Errc::E_FP_ARGUMENT: return "E_FP_ARGUMENT";
    case Errc::E_FP_CURRENCY: return "E_FP_CURRENCY";
    case Errc::E_PRNG_ARGUMENT: return "E_PRNG_ARGUMENT";
  }
  return "E_UNKNOWN";
}

}  // namespace onemarket::common
