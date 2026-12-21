#include "book.hpp"
#include <doctest/doctest.h>
#include <fstream>
#include <iterator>
using namespace md;

namespace {
std::string load(const std::string &file) {
  std::ifstream in(std::string(FIXTURES) + file);
  if (!in)
    throw std::runtime_error(file);
  return {std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>()};
}
Reader reader() {
  return Reader(Limits(decode_ingest(load("/sim/syn-book.r1.json")).value()));
}
std::string tick(Seq seq) {
  auto e =
      parse_envelope(decode_canonical(load("/../../contracts/events/samples/"
                                           "valid.md-tick.canonical.json"))
                         .value(),
                     Profile::Producer)
          .value();
  e.source_seq = seq;
  e.event_id =
      IdKey(20261212).derive("event", e.source, seq, e.occurred_at_ns).value();
  return encode_envelope(e).value();
}
} // namespace

TEST_CASE("a filled gap stays invalid until explicit recovery") {
  auto r = reader();
  for (Seq i = window + 1; i > 1; --i) {
    r.receive(tick(i));
    r.receive(tick(i));
    CHECK(r.next() == 1);
    CHECK(r.buffered() <= window);
  }
  CHECK(r.buffered() == window);
  r.receive(tick(1));
  CHECK(r.next() == window + 2);
  CHECK(r.buffered() == 0);
  CHECK(r.gapped());
  CHECK_THROWS(r.finish(true));
}
TEST_CASE("reject overflow, conflicting duplicates and incomplete sessions "
          "permanently") {
  auto r = reader();
  CHECK_THROWS(r.receive(tick(window + 2)));
  CHECK(r.buffered() == 0);
  CHECK_THROWS(r.receive(tick(1)));
  auto other = reader();
  other.receive(tick(1));
  auto bad = tick(1);
  bad.replace(bad.find("1010"), 4, "1020");
  CHECK_THROWS(other.receive(bad));
  CHECK_THROWS(other.finish(true));
  auto stale = reader();
  stale.receive(tick(1));
  CHECK_THROWS(stale.finish());
  CHECK_THROWS(stale.finish(true));
}
TEST_CASE("a pinned prefix is a strict lower sequence boundary") {
  auto r = reader();
  r.receive(tick(1));
  auto snapshot = r.finish(true);
  auto restored = reader();
  restored.restore(snapshot, to_hex(sha256(snapshot)));
  CHECK(restored.next() == 2);
  CHECK_THROWS(restored.receive(tick(1)));
  auto forged = reader();
  CHECK_THROWS(forged.restore(snapshot + " ", to_hex(sha256(snapshot))));
  CHECK_THROWS(forged.receive(tick(2)));
}
