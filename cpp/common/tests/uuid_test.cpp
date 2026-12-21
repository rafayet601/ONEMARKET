#include <onemarket/common/uuid.hpp>

#include "vectors.hpp"

using namespace onemarket::common;
using namespace vectors;

static_assert(std::size(kUuids) == 7);

TEST_CASE("UUIDv7 vectors") {
  const IdKey key(u64(kUuidMasterSeed));
  CHECK(to_hex(key.bytes()) == kUuidIdKeyHex);
  for (const UuidRow& v : kUuids) {
    CAPTURE(v.uuid);
    const auto id = key.derive(v.domain, v.source, u64(v.seq), i64(v.logical_time_ns));
    REQUIRE(id);
    CHECK(id->to_string() == v.uuid);
    CHECK(UuidV7::parse(v.uuid) == *id);
  }
}

TEST_CASE("derivation rejects malformed input") {
  const IdKey key(1);
  for (const std::string_view domain : {"", "Event", "1event", "a-b"}) {
    CHECK(key.derive(domain, "oms", 1, 0).error() == Errc::E_FIELD_FORMAT);
  }
  CHECK(key.derive(std::string(32, 'a'), "oms", 1, 0));
  CHECK(key.derive(std::string(33, 'a'), "oms", 1, 0).error() == Errc::E_FIELD_FORMAT);
  for (const std::string_view source : {"", "Oms", "-oms", "oms-", "a--b", "a_b", "1a"}) {
    CAPTURE(source);
    CHECK(key.derive("event", source, 1, 0).error() == Errc::E_FIELD_FORMAT);
  }
  CHECK(key.derive("event", std::string(64, 'a'), 1, 0));
  CHECK(key.derive("event", std::string(65, 'a'), 1, 0).error() == Errc::E_FIELD_FORMAT);
  CHECK(key.derive("event", "oms", 1, -1).error() == Errc::E_FIELD_RANGE);
}

TEST_CASE("parsing accepts only lowercase version 7 text") {
  CHECK(UuidV7::parse("01a26868-5e7b-72d9-8278-ef6a8ae92cdb"));
  for (const std::string_view bad : {
           "", "01a26868-5e7b-72d9-8278-ef6a8ae92cd", "01a26868-5e7b-72d9-8278-ef6a8ae92cdb0",
           "01A26868-5e7b-72d9-8278-ef6a8ae92cdb", "01a26868-5e7b-42d9-8278-ef6a8ae92cdb",
           "01a26868-5e7b-72d9-c278-ef6a8ae92cdb", "01a26868-5e7b-72d9-7278-ef6a8ae92cdb",
           "01a268685-e7b-72d9-8278-ef6a8ae92cdb", "01a2686805e7b-72d9-8278-ef6a8ae92cdb",
           "01a26868-5e7b-72d9-8278-ef6a8ae92cdg", "{1a26868-5e7b-72d9-8278-ef6a8ae92cd}"}) {
    CAPTURE(bad);
    CHECK(UuidV7::parse(bad).error() == Errc::E_FIELD_FORMAT);
  }
}
