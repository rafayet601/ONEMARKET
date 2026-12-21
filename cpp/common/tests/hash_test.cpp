// SHA-256 and CRC-32C: published answers, then every value in journal.v1.json
// and rule-pack.v1.json. The journal reader and writer belong to the services;
// journal_layout.hpp decodes the vector bytes field by field for these tests.
#include <onemarket/common/crc32c.hpp>
#include <onemarket/common/envelope.hpp>
#include <onemarket/common/json.hpp>
#include <onemarket/common/sha256.hpp>

#include "journal_layout.hpp"
#include "vectors.hpp"

using namespace onemarket::common;
using namespace vectors;
using namespace journal_layout;

namespace {

std::string hex(std::string_view text) { return to_hex(sha256(text)); }

// Record header without its checksum: ADR-0005 section 5, bytes 0 to 27.
std::string record_prefix(const JournalRecord& r) {
  return le(u64(r.payload_len), 4) + le(u64(r.record_type), 2) + le(1, 2) + le(u64(r.local_seq), 8) +
         le(u64(r.logical_time_ns), 8) + le(u64(r.writer_epoch), 4);
}

// The last four bytes of `structure` are the checksum of the bytes before them.
void check_trailing_crc(std::string_view structure) {
  const std::uint32_t crc = crc32c(bytes(structure.substr(0, structure.size() - 4)));
  CHECK(le(crc, 4) == structure.substr(structure.size() - 4));
}

std::string segment_file(const JournalSegment& s) {
  std::string file = unhex(s.prefix_hex);
  REQUIRE(file.size() <= u64(s.capacity));
  file.resize(static_cast<std::size_t>(u64(s.capacity)), '\0');
  return file;
}

// The position of kJournalSegments[i] in its layout. Layouts differ in capacity.
std::size_t segment_index(std::size_t i) {
  std::size_t index = 0;
  while (i-- > 0 && kJournalSegments[i].capacity == kJournalSegments[i + 1].capacity) ++index;
  return index;
}

std::string padded_name(std::string_view prefix, std::uint64_t number, std::size_t digits, std::string_view suffix) {
  const std::string text = std::to_string(number);
  return std::string(prefix) + std::string(digits - text.size(), '0') + text + std::string(suffix);
}

// One wrong field: the bytes to write at `offset`, and the field to be blamed.
struct Forgery {
  std::string_view field;
  std::size_t offset;
  std::string bytes;
};

std::string forged(std::string file, const Forgery& f) {
  REQUIRE(file.substr(f.offset, f.bytes.size()) != f.bytes);
  return file.replace(f.offset, f.bytes.size(), f.bytes);
}

}  // namespace

TEST_CASE("SHA-256 published answers") {
  CHECK(hex("") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
  CHECK(hex("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
  CHECK(hex("abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq") ==
        "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1");
  CHECK(hex("abcdefghbcdefghicdefghijdefghijkefghijklfghijklmghijklmn"
            "hijklmnoijklmnopjklmnopqklmnopqrlmnopqrsmnopqrstnopqrstu") ==
        "cf5b16a778af8380036ce59e7b0492370b249b11e8f07a51afac45037afee9d1");
  CHECK(hex(std::string(1'000'000, 'a')) == "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0");
}

TEST_CASE("SHA-256 of 200 bytes does not depend on how updates split it") {
  // Bytes 0 to 199. Expected value from shasum -a 256.
  constexpr std::string_view kExpected = "1901da1c9f699b48f6b2636e65cbf73abf99d0441ef67f5c540a42f7051dec6f";
  std::vector<std::uint8_t> message;
  for (unsigned i = 0; i < 200; ++i) message.push_back(static_cast<std::uint8_t>(i));
  const std::span<const std::uint8_t> all(message);
  for (std::size_t split = 0; split <= all.size(); ++split) {
    CAPTURE(split);
    CHECK(to_hex(Sha256().update(all.first(split)).update(all.subspan(split)).finish()) == kExpected);
  }
  Sha256 one_by_one;
  for (std::size_t i = 0; i < all.size(); ++i) one_by_one.update(all.subspan(i, 1));
  CHECK(to_hex(one_by_one.finish()) == kExpected);
}

TEST_CASE("SHA-256 padding at every length around the block boundary") {
  // SHA-256 over the concatenated digests of 0 to 130 bytes of 'a', computed
  // with Python hashlib.
  Sha256 all;
  for (std::size_t n = 0; n <= 130; ++n) all.update(sha256(std::string(n, 'a')));
  CHECK(to_hex(all.finish()) == "f908a43fc8456c583aacde0fb2627959f8513dc76d0c03979b7f945a7dd78f22");
}

TEST_CASE("CRC-32C check value") {
  CHECK(crc32c(bytes("123456789")) == 0xe3069283);
  CHECK(crc32c({}) == 0);
  const auto text = bytes("123456789");
  for (std::size_t split = 0; split <= text.size(); ++split) {
    const std::span<const std::uint8_t> all(text);
    CHECK(Crc32c().update(all.first(split)).update(all.subspan(split)).value() == 0xe3069283);
  }
}

static_assert(std::size(kJournalRecords) == 3);
static_assert(std::size(kJournalChain) == 4);
static_assert(std::size(kJournalSegments) == 3);

TEST_CASE("journal vector: checksums and chain") {
  CHECK(hex(kJournalRecords[0].payload) == kConfigId);
  std::string chain = to_hex(Sha256().update(std::string_view("onemarket.journal.v1\0", 21)).update(unhex(kConfigId)).finish());
  CHECK(chain == kJournalChain[0]);
  for (std::size_t i = 0; i < std::size(kJournalRecords); ++i) {
    const JournalRecord& r = kJournalRecords[i];
    CAPTURE(r.local_seq);
    CHECK(r.payload.size() == u64(r.payload_len));
    const std::string prefix = record_prefix(r);
    const std::uint32_t crc = Crc32c().update(bytes(prefix)).update(bytes(r.payload)).value();
    CHECK(crc == number<std::uint32_t>(r.crc32c, 16));
    // ADR-0005 section 11: the full header, CRC included, and the payload
    // without padding.
    const std::string record = prefix + le(crc, 4) + std::string(r.payload);
    CHECK(hex(record) == r.record_sha256);
    chain = to_hex(Sha256().update(unhex(chain)).update(record).finish());
    CHECK(chain == kJournalChain[i + 1]);
    CHECK(decode_canonical(r.payload).has_value());
  }
}

TEST_CASE("journal vector: segment files") {
  for (const JournalSegment& s : kJournalSegments) {
    CAPTURE(s.capacity);
    CAPTURE(s.file);
    CHECK(s.journal_hash == kJournalChain[3]);
    const std::string file = segment_file(s);
    check_trailing_crc(std::string_view(file).substr(0, 128));
    CHECK(hex(file) == s.sha256);
  }
}

TEST_CASE("journal vector: the structured records follow ADR-0005 section 5") {
  const auto genesis = decode_canonical(kJournalRecords[0].payload);
  REQUIRE(genesis);
  CHECK(int64_field(*genesis, "start_time_ns") == i64(kJournalRecords[0].logical_time_ns));
  for (std::size_t i = 0; i < kRecordCount; ++i) {
    const JournalRecord& r = kJournalRecords[i];
    CAPTURE(r.local_seq);
    CHECK(r.record_type == std::to_string(i + 1));  // GENESIS, INPUT, EVENT
    CHECK(u64(r.local_seq) == i + 1);
    CHECK(u64(r.writer_epoch) == 1);
    if (i > 0) CHECK(i64(r.logical_time_ns) >= i64(kJournalRecords[i - 1].logical_time_ns));
  }
}

TEST_CASE("journal vector: every segment and record field") {
  for (std::size_t i = 0; i < std::size(kJournalSegments); ++i) {
    const JournalSegment& s = kJournalSegments[i];
    const std::size_t capacity = u64(s.capacity);
    const std::size_t index = segment_index(i);
    CAPTURE(capacity);
    CAPTURE(index);
    const auto plan = plan_segments(capacity);
    REQUIRE(index < plan.size());
    CHECK(s.file == padded_name("", index, 16, ".journal"));
    CHECK(check_segment(segment_file(s), index, capacity) == "");
    const bool last = i + 1 == std::size(kJournalSegments) || segment_index(i + 1) == 0;
    CHECK(last == (index + 1 == plan.size()));
    if (last) CHECK(plan.back().used == u64(s.used_in_last));
  }
}

TEST_CASE("a resealed segment with one wrong field is refused") {
  const std::string config_id = unhex(kConfigId);
  for (std::size_t i = 0; i < std::size(kJournalSegments); ++i) {
    const std::size_t capacity = u64(kJournalSegments[i].capacity);
    const std::size_t index = segment_index(i);
    CAPTURE(capacity);
    CAPTURE(index);
    const std::string good = segment_file(kJournalSegments[i]);
    const Segment plan = plan_segments(capacity).at(index);

    for (const Forgery& f : std::vector<Forgery>{{"magic", 0, "OMJRNL02"},
                                                 {"format_version", 8, le(2, 2)},
                                                 {"header_len", 10, le(136, 2)},
                                                 {"flags", 12, le(1, 4)},
                                                 {"segment_index", 16, le(index + 1, 8)},
                                                 {"first_local_seq", 24, le(99, 8)},
                                                 {"prev_chain", 32, unhex(kJournalChain[plan.first + 1])},
                                                 {"config_id", 64, unhex(kJournalChain[0])},
                                                 {"segment_capacity", 96, le(capacity + 8, 8)},
                                                 {"reserved", 104, le(1, 1)},
                                                 {"reserved", 123, le(1, 1)}}) {
      CAPTURE(f.field);
      std::string bad = forged(good, f);
      CHECK(check_segment(bad, index, capacity) == "header_crc");
      reseal(bad, 128);
      CHECK(check_segment(bad, index, capacity) == f.field);
    }
    std::string swapped = forged(forged(good, {"", 32, config_id}), {"", 64, good.substr(32, 32)});
    reseal(swapped, 128);
    CHECK(check_segment(swapped, index, capacity) == "prev_chain");
    // No byte of the header is ignored.
    for (std::size_t at = 0; at < 124; ++at) {
      CAPTURE(at);
      std::string bad = good;
      bad[at] ^= 1;
      reseal(bad, 128);
      CHECK(check_segment(bad, index, capacity) != "");
    }

    std::size_t at = 128;
    for (std::size_t r = plan.first; r < plan.end; ++r) {
      CAPTURE(r);
      const std::size_t end = at + 32 + kJournalRecords[r].payload.size();
      for (const Forgery& f : std::vector<Forgery>{{"record_type", at + 4, le(4, 2)},
                                                   {"payload_codec", at + 6, le(2, 2)},
                                                   {"local_seq", at + 8, le(r + 2, 8)},
                                                   {"logical_time_ns", at + 16, le(0, 8)},
                                                   {"writer_epoch", at + 24, le(2, 4)},
                                                   {"payload", at + 32, "["}}) {
        CAPTURE(f.field);
        std::string bad = forged(good, f);
        CHECK(check_segment(bad, index, capacity) == "record_crc");
        reseal_record(bad, at, r);
        CHECK(check_segment(bad, index, capacity) == f.field);
      }
      CHECK(check_segment(forged(good, {"", at, le(1, 4)}), index, capacity) == "payload_len");
      // Padding is outside the checksum. Every record in the vector has some.
      const std::size_t next = at + padded_size(r);
      REQUIRE(end < next);
      for (std::size_t pad = end; pad < next; ++pad) {
        CHECK(check_segment(forged(good, {"", pad, "\1"}), index, capacity) == "padding");
      }
      at = next;
    }
    CHECK(at == plan.used);
    for (const std::size_t tail : {at, capacity - 1}) {
      CHECK(check_segment(forged(good, {"", tail, "\1"}), index, capacity) == "unused capacity");
    }
    CHECK(check_segment(good.substr(0, capacity - 8), index, capacity) == "file size");
  }
}

TEST_CASE("journal vector: state, snapshot and durable mark") {
  const auto state = decode_canonical(kState.text);
  REQUIRE(state);
  CHECK(hex(kState.text) == kState.hash);

  const std::string snapshot = unhex(kSnapshot.text);
  CHECK(hex(snapshot) == kSnapshot.hash);
  REQUIRE(snapshot.size() > 136);
  check_trailing_crc(std::string_view(snapshot).substr(0, 136));
  CHECK(snapshot.substr(136) == kState.text);

  // The state is the one after the last record, with one event emitted so far.
  const std::uint64_t seq = uint64_field(*state, "last_local_seq").value();
  CHECK(seq == kRecordCount);
  CHECK(int64_field(*state, "last_logical_time_ns") == i64(kJournalRecords[kRecordCount - 1].logical_time_ns));
  CHECK(uint64_field(*state, "next_source_seq") == 2);
  CHECK(kSnapshotFile == padded_name("snap-", seq, 20, ".omsnap"));
  CHECK(check_snapshot(snapshot, seq, kState.text) == "");

  static_assert(std::size(kDurableMarks) == 2);
  for (const auto& v : kDurableMarks) {
    const auto mark = unhex(v.hex);
    REQUIRE(mark.size() == 64);
    REQUIRE(u64(v.seq) < std::size(kJournalChain));
    CHECK(v.chain == kJournalChain[u64(v.seq)]);
    CHECK(mark.substr(0, 60) == "OMDMRK01" + le(1, 2) + le(64, 2) + le(0, 4) +
          le(u64(v.seq), 8) + unhex(v.chain) + le(0, 4));
    check_trailing_crc(mark);
    CHECK(ends_group(u64(v.seq)));
    CHECK(check_mark(mark) == "");
  }
  // GENESIS, then the INPUT with its EVENT.
  CHECK(kDurableMarks[0].seq == "1");
  CHECK(kDurableMarks[1].seq == "3");
}

TEST_CASE("a resealed snapshot with one wrong field is refused") {
  const std::string good = unhex(kSnapshot.text);
  const auto check = [](std::string_view file) { return check_snapshot(file, kRecordCount, kState.text); };
  REQUIRE(check(good) == "");
  for (const Forgery& f : std::vector<Forgery>{{"magic", 0, "OMSNAP02"},
                                               {"format_version", 8, le(2, 2)},
                                               {"header_len", 10, le(128, 2)},
                                               {"flags", 12, le(1, 4)},
                                               {"local_seq", 16, le(1, 8)},
                                               {"chain", 24, unhex(kJournalChain[2])},
                                               {"config_id", 56, unhex(kJournalChain[0])},
                                               {"state_hash", 88, unhex(kConfigId)},
                                               {"body_len", 120, le(kState.text.size() + 1, 8)},
                                               {"reserved", 128, le(1, 4)}}) {
    CAPTURE(f.field);
    std::string bad = forged(good, f);
    CHECK(check(bad) == "header_crc");
    reseal(bad, 136);
    CHECK(check(bad) == f.field);
  }
  std::string swapped = forged(forged(good, {"", 24, good.substr(56, 32)}), {"", 56, good.substr(24, 32)});
  reseal(swapped, 136);
  CHECK(check(swapped) == "chain");
  for (std::size_t at = 0; at < 132; ++at) {
    CAPTURE(at);
    std::string bad = good;
    bad[at] ^= 1;
    reseal(bad, 136);
    CHECK(check(bad) != "");
  }
  // The body has no checksum of its own. state_hash covers it.
  CHECK(check(forged(good, {"", 136, "["})) == "body");
  CHECK(check(good.substr(0, good.size() - 1)) == "body");
  CHECK(check(good + '\0') == "body");
  CHECK(check(good.substr(0, 135)) == "file size");
  // A snapshot between an INPUT and its EVENT, otherwise consistent.
  std::string inside = forged(forged(good, {"", 16, le(2, 8)}), {"", 24, unhex(kJournalChain[2])});
  reseal(inside, 136);
  CHECK(check_snapshot(inside, 2, kState.text) == "group boundary");
}

TEST_CASE("an invalid durable mark is refused") {
  for (const DurableMark& v : kDurableMarks) {
    CAPTURE(v.seq);
    const std::string good = unhex(v.hex);
    REQUIRE(check_mark(good) == "");
    for (const Forgery& f : std::vector<Forgery>{{"magic", 0, "OMDMRK02"},
                                                 {"version", 8, le(2, 2)},
                                                 {"version", 8, le(0, 2)},
                                                 {"length", 10, le(60, 2)},
                                                 {"zero at 12", 12, le(1, 1)},
                                                 {"zero at 12", 15, le(1, 1)},
                                                 {"local_seq", 16, le(0, 8)},
                                                 {"local_seq", 16, le(kRecordCount + 1, 8)},
                                                 {"chain", 24, unhex(kJournalChain[0])},
                                                 {"zero at 56", 56, le(1, 1)},
                                                 {"zero at 56", 59, le(1, 1)}}) {
      CAPTURE(f.field);
      std::string bad = forged(good, f);
      CHECK(check_mark(bad) == "crc");
      reseal(bad, 64);
      CHECK(check_mark(bad) == f.field);
    }
    for (std::size_t at = 0; at < 64; ++at) {
      CAPTURE(at);
      std::string bad = good;
      bad[at] ^= 1;
      CHECK(check_mark(bad) == "crc");
      if (at >= 60) continue;
      reseal(bad, 64);
      CHECK(check_mark(bad) != "");
    }
    CHECK(check_mark("") == "file size");
    CHECK(check_mark(good.substr(0, 63)) == "file size");
    CHECK(check_mark(good + '\0') == "file size");

    // The right chain for sequence 2, which is inside the group of records 2 and 3.
    std::string inside = forged(forged(good, {"", 16, le(2, 8)}), {"", 24, unhex(kJournalChain[2])});
    reseal(inside, 64);
    CHECK(check_mark(inside) == "group boundary");
  }
}

static_assert(std::size(kMarkReject) == 22);

TEST_CASE("negative mark vectors: each is refused for its own defect") {
  for (const MarkReject& v : kMarkReject) {
    CAPTURE(v.name);
    // The vector names the defect, check_mark the field. "reserved-12-low" and
    // its like also name the offset.
    std::string field(v.defect);
    if (v.defect == "size") field = "file size";
    if (v.defect == "sequence") field = "local_seq";
    if (v.defect == "boundary") field = "group boundary";
    if (v.defect == "reserved") field = "zero at " + std::string(v.name.substr(9, 2));
    CHECK(check_mark(unhex(v.hex)) == field);
  }
}

static_assert(std::size(kRulePacks) == 3);

TEST_CASE("rule pack vectors: canonical bytes and rule_set_id from the readable pack") {
  const auto file = decode_ingest(kRulePackFile);
  REQUIRE(file);
  const JsonArray& packs = *file->find("packs")->as_array();
  REQUIRE(packs.size() == std::size(kRulePacks));
  for (std::size_t i = 0; i < packs.size(); ++i) {
    CAPTURE(i);
    const Json* pack = packs[i].as_object()->find("pack");
    REQUIRE(pack != nullptr);
    const auto canonical = encode_canonical(*pack->as_object());
    REQUIRE(canonical);
    CHECK(*canonical == kRulePacks[i].text);
    CHECK(format_rule_set_id(sha256(*canonical)) == kRulePacks[i].hash);
    CHECK(parse_rule_set_id(kRulePacks[i].hash) == sha256(*canonical));
  }
}

TEST_CASE("rule_set_id text is strict") {
  const std::string good(kRulePacks[0].hash);
  std::string upper = good;
  upper[7] = 'E';
  for (const std::string& bad : {std::string(), good.substr(0, 70), good + "0", upper, "SHA256:" + good.substr(7),
                                 good.substr(7), "sha256:" + std::string(64, 'g')}) {
    CAPTURE(bad);
    CHECK(parse_rule_set_id(bad).error() == Errc::E_FIELD_FORMAT);
  }
}
