#pragma once
#include <cstdint>
#include <filesystem>
#include <functional>
#include <onemarket/common/sha256.hpp>
#include <string>
#include <vector>
namespace sim {
using namespace onemarket::common;
namespace fs = std::filesystem;
enum class Mode { Run, Resume, Replay };
struct Record {
  std::string bytes;
  Digest chain;
  bool boundary = false;
};
struct Checkpoint {
  std::size_t seq;
  std::string bytes;
};
struct Plan {
  Digest config;
  std::vector<Record> records;
  std::vector<Checkpoint> snapshots;
  explicit Plan(const std::string &genesis, std::int64_t start);
  void add(unsigned type, std::int64_t time, const std::string &payload);
  void checkpoint(const std::string &state);
};
std::vector<std::string> journal_inputs(const fs::path &, std::size_t);
using ValidateSnapshot = std::function<void(std::size_t, std::string_view)>;
// Invoked by the fault-injection test binary only.
using Hook = void (*)(const char *, std::size_t);
struct JournalStats {
  std::size_t groups{}, commits{}, segments{};
  std::int64_t write_ns{}, sync_ns{}, mark_ns{}, persist_ns{};
};
constexpr std::size_t max_commit_groups = 64;
JournalStats persist(const Plan &, const fs::path &, Mode, std::size_t capacity,
                     const ValidateSnapshot &, Hook hook = nullptr,
                     std::size_t commit_groups = 1, bool timing = false);
std::string read_file(const fs::path &, std::size_t limit);
} // namespace sim
