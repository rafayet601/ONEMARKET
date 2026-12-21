// Test-only decoder of the ADR-0005 file layouts: segments and records (section
// 5), the durable mark (section 7) and snapshots (section 10). Offsets and
// constants come from the ADR tables, everything else from the structured values
// of journal.v1.json. Nothing is expected because the opaque bytes say so.
//
// A check returns the name of the first wrong field, or "" when all are right.
// Checksums are tested first, so a resealed forgery must be caught by its field.
#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <iterator>
#include <string>
#include <string_view>
#include <vector>

#include <onemarket/common/crc32c.hpp>
#include <onemarket/common/sha256.hpp>

#include "vectors.hpp"

namespace journal_layout {

using vectors::Text;

inline constexpr std::size_t kSegmentHeader = 128;
inline constexpr std::size_t kRecordHeader = 32;
inline constexpr std::size_t kSnapshotHeader = 136;
inline constexpr std::size_t kMarkSize = 64;
inline constexpr std::size_t kRecordCount = std::size(vectors::kJournalRecords);

inline std::string le(std::uint64_t value, std::size_t size) {
  std::string out;
  for (std::size_t i = 0; i < size; ++i) out.push_back(static_cast<char>(static_cast<unsigned char>(value >> (8 * i))));
  return out;
}

inline std::uint64_t read_le(Text bytes, std::size_t offset, std::size_t size) {
  std::uint64_t out = 0;
  for (std::size_t i = size; i-- > 0;) out = out << 8 | static_cast<unsigned char>(bytes[offset + i]);
  return out;
}

inline bool all_zero(Text bytes) { return bytes.find_first_not_of('\0') == Text::npos; }

// CRC-32C of `first` then `second`, as stored.
inline std::string stored_crc(Text first, Text second = {}) {
  onemarket::common::Crc32c crc;
  return le(crc.update(vectors::bytes(first)).update(vectors::bytes(second)).value(), 4);
}

// Recomputes the checksum in the last four bytes of the first `size` bytes.
inline void reseal(std::string& file, std::size_t size) {
  file.replace(size - 4, 4, stored_crc(Text(file).substr(0, size - 4)));
}

inline std::uint64_t payload_len(std::size_t i) { return vectors::kJournalRecords[i].payload.size(); }
inline std::size_t padded_size(std::size_t i) { return (kRecordHeader + payload_len(i) + 7) / 8 * 8; }

inline void reseal_record(std::string& file, std::size_t at, std::size_t i) {
  const Text record = Text(file).substr(at);
  file.replace(at + 28, 4, stored_crc(record.substr(0, 28), record.substr(kRecordHeader, payload_len(i))));
}

// Records [first, end) of one segment and the bytes they need with the header.
struct Segment {
  std::size_t first, end, used;
};

// The roll rule of section 5: a record that does not fit starts a new segment.
inline std::vector<Segment> plan_segments(std::size_t capacity) {
  std::vector<Segment> out{{0, 0, kSegmentHeader}};
  for (std::size_t i = 0; i < kRecordCount; ++i) {
    if (out.back().used + padded_size(i) > capacity) out.push_back({i, i, kSegmentHeader});
    out.back().used += padded_size(i);
    out.back().end = i + 1;
  }
  return out;
}

// Record i + 1 at `at`, whose sequence is i + 1 in every segment.
inline std::string check_record(Text file, std::size_t at, std::size_t i) {
  const vectors::JournalRecord& want = vectors::kJournalRecords[i];
  const Text header = file.substr(at, kRecordHeader);
  if (read_le(header, 0, 4) != payload_len(i)) return "payload_len";
  const Text payload = file.substr(at + kRecordHeader, want.payload.size());
  if (header.substr(28, 4) != stored_crc(header.substr(0, 28), payload)) return "record_crc";
  if (read_le(header, 4, 2) != vectors::u64(want.record_type)) return "record_type";
  if (read_le(header, 6, 2) != 1) return "payload_codec";
  if (read_le(header, 8, 8) != i + 1) return "local_seq";
  if (read_le(header, 16, 8) != vectors::u64(want.logical_time_ns)) return "logical_time_ns";
  if (read_le(header, 24, 4) != 1) return "writer_epoch";
  if (payload != want.payload) return "payload";
  const std::size_t end = kRecordHeader + want.payload.size();
  if (!all_zero(file.substr(at + end, padded_size(i) - end))) return "padding";
  return "";
}

// The whole file of segment `index` in the layout with this capacity.
inline std::string check_segment(Text file, std::size_t index, std::size_t capacity) {
  const Segment want = plan_segments(capacity).at(index);
  if (file.size() != capacity) return "file size";
  const Text header = file.substr(0, kSegmentHeader);
  if (header.substr(124) != stored_crc(header.substr(0, 124))) return "header_crc";
  if (header.substr(0, 8) != "OMJRNL01") return "magic";
  if (read_le(header, 8, 2) != 1) return "format_version";
  if (read_le(header, 10, 2) != kSegmentHeader) return "header_len";
  if (read_le(header, 12, 4) != 0) return "flags";
  if (read_le(header, 16, 8) != index) return "segment_index";
  if (read_le(header, 24, 8) != want.first + 1) return "first_local_seq";
  if (header.substr(32, 32) != vectors::unhex(vectors::kJournalChain[want.first])) return "prev_chain";
  if (header.substr(64, 32) != vectors::unhex(vectors::kConfigId)) return "config_id";
  if (read_le(header, 96, 8) != capacity) return "segment_capacity";
  if (!all_zero(header.substr(104, 20))) return "reserved";
  std::size_t at = kSegmentHeader;
  for (std::size_t i = want.first; i < want.end; ++i) {
    if (const std::string wrong = check_record(file, at, i); !wrong.empty()) return wrong;
    at += padded_size(i);
  }
  if (!all_zero(file.substr(at))) return "unused capacity";
  return "";
}

// The vector holds a complete journal, so a group ends where no EVENT follows.
inline bool ends_group(std::uint64_t seq) {
  return seq >= 1 && seq <= kRecordCount && (seq == kRecordCount || vectors::kJournalRecords[seq].record_type != "3");
}

// A snapshot of the state after `seq`, whose document is `state`.
inline std::string check_snapshot(Text file, std::uint64_t seq, Text state) {
  if (file.size() < kSnapshotHeader) return "file size";
  const Text header = file.substr(0, kSnapshotHeader);
  if (header.substr(132) != stored_crc(header.substr(0, 132))) return "header_crc";
  if (header.substr(0, 8) != "OMSNAP01") return "magic";
  if (read_le(header, 8, 2) != 1) return "format_version";
  if (read_le(header, 10, 2) != kSnapshotHeader) return "header_len";
  if (read_le(header, 12, 4) != 0) return "flags";
  if (read_le(header, 16, 8) != seq) return "local_seq";
  if (!ends_group(seq)) return "group boundary";
  if (header.substr(24, 32) != vectors::unhex(vectors::kJournalChain[seq])) return "chain";
  if (header.substr(56, 32) != vectors::unhex(vectors::kConfigId)) return "config_id";
  const onemarket::common::Digest hash = onemarket::common::sha256(state);
  if (!std::ranges::equal(vectors::bytes(header.substr(88, 32)), hash)) return "state_hash";
  if (read_le(header, 120, 8) != state.size()) return "body_len";
  if (read_le(header, 128, 4) != 0) return "reserved";
  if (file.substr(kSnapshotHeader) != state) return "body";
  return "";
}

// A mark may name any complete group, so its sequence is read, not expected.
inline std::string check_mark(Text mark) {
  if (mark.size() != kMarkSize) return "file size";
  if (mark.substr(60) != stored_crc(mark.substr(0, 60))) return "crc";
  if (mark.substr(0, 8) != "OMDMRK01") return "magic";
  if (read_le(mark, 8, 2) != 1) return "version";
  if (read_le(mark, 10, 2) != kMarkSize) return "length";
  if (read_le(mark, 12, 4) != 0) return "zero at 12";
  const std::uint64_t seq = read_le(mark, 16, 8);
  if (seq < 1 || seq > kRecordCount) return "local_seq";
  if (!ends_group(seq)) return "group boundary";
  if (mark.substr(24, 32) != vectors::unhex(vectors::kJournalChain[seq])) return "chain";
  if (read_le(mark, 56, 4) != 0) return "zero at 56";
  return "";
}

}  // namespace journal_layout
