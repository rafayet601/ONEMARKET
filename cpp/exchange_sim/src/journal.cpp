#include "journal.hpp"
#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <dirent.h>
#include <fcntl.h>
#include <format>
#include <memory>
#include <onemarket/common/crc32c.hpp>
#include <stdexcept>
#include <sys/file.h>
#include <sys/stat.h>
#include <system_error>
#include <unistd.h>
#include <utility>
namespace sim {
namespace {
void require(bool ok, const std::string &msg) {
  if (!ok)
    throw std::runtime_error(msg);
}
void check(bool ok, const char *op) {
  if (!ok)
    throw std::system_error(errno, std::generic_category(), op);
}
class File {
public:
  int fd;
  File(const fs::path &p, int flags, int dir = AT_FDCWD)
      : fd(::openat(dir, p.c_str(), flags | O_NOFOLLOW | O_CLOEXEC, 0600)) {
    check(fd >= 0, "open");
  }
  File(const File &) = delete;
  File &operator=(const File &) = delete;
  ~File() {
    if (fd >= 0)
      ::close(fd);
  }
  void finish(Hook hook = nullptr, std::size_t seq = 0) {
    check(::close(std::exchange(fd, -1)) == 0, "close");
    if (hook)
      hook("after-segment-close", seq);
  }
  void write(std::size_t offset, std::string_view bytes) const {
    while (!bytes.empty()) {
      auto n =
          ::pwrite(fd, bytes.data(), bytes.size(), static_cast<off_t>(offset));
      if (n < 0 && errno == EINTR)
        continue;
      check(n > 0, "pwrite");
      offset += static_cast<std::size_t>(n);
      bytes.remove_prefix(static_cast<std::size_t>(n));
    }
  }
  void sync() const {
#ifdef __APPLE__
    check(::fcntl(fd, F_FULLFSYNC) == 0, "full sync");
#else
    check(::fdatasync(fd) == 0, "data sync");
#endif
  }
};
void dirsync(int fd) { check(::fsync(fd) == 0, "directory sync"); }
std::string le(std::uint64_t n, unsigned width = 8) {
  std::string s;
  for (unsigned i = 0; i < width; ++i) {
    s.push_back(static_cast<char>(n & 255U));
    n >>= 8;
  }
  return s;
}
std::string raw(const Digest &d) { return {d.begin(), d.end()}; }
std::string crc(std::string_view bytes) {
  return le(crc32c({reinterpret_cast<const std::uint8_t *>(bytes.data()),
                    bytes.size()}),
            4);
}
std::string header(std::string magic, unsigned size) {
  return magic + le(1, 2) + le(size, 2) + le(0, 4);
}
std::string seal(std::string body) { return body + crc(body); }
Digest initial(const Digest &config) {
  return Sha256()
      .update(std::string_view("onemarket.journal.v1\0", 21))
      .update(config)
      .finish();
}
std::string mark(const Plan &p, std::size_t seq) {
  return seal(header("OMDMRK01", 64) + le(seq) +
              raw(p.records.at(seq - 1).chain) + le(0, 4));
}
std::string segment_name(std::size_t n) {
  return std::format("{:016}.journal", n);
}
std::string snapshot_name(std::size_t seq) {
  return std::format("snap-{:020}.omsnap", seq);
}
bool entry(int dir, const std::string &name, std::uint64_t *size = nullptr) {
  struct stat st{};
  if (::fstatat(dir, name.c_str(), &st, AT_SYMLINK_NOFOLLOW) != 0) {
    check(errno == ENOENT, "stat journal entry");
    return false;
  }
  require(S_ISREG(st.st_mode) && st.st_nlink == 1 && st.st_size >= 0,
          "unexpected journal entry");
  if (size)
    *size = static_cast<std::uint64_t>(st.st_size);
  return true;
}
void install_new(int dir, const std::string &tmp, const std::string &name) {
#ifdef __APPLE__
  check(::renameatx_np(dir, tmp.c_str(), dir, name.c_str(), RENAME_EXCL) == 0,
        "install journal file");
#elif defined(__linux__)
  check(::renameat2(dir, tmp.c_str(), dir, name.c_str(), RENAME_NOREPLACE) == 0,
        "install journal file");
#else
  throw std::runtime_error("exclusive journal publication unavailable");
#endif
}
void publish(const std::string &name, const std::string &bytes, int dir,
             Hook mark_hook = nullptr, std::size_t seq = 0) {
  const bool mark_file = name == "durable.mark";
  if (!mark_file && entry(dir, name))
    return; // Preserve even an invalid snapshot for independent inspection.
  const auto tmp = name + ".tmp";
  // Only remove an abandoned temporary entry in the locked run directory.
  if (::unlinkat(dir, tmp.c_str(), 0) != 0)
    check(errno == ENOENT, "unlink temporary");
  File f(tmp, O_WRONLY | O_CREAT | O_EXCL, dir);
  f.write(0, bytes);
  f.sync();
  f.finish();
  if (mark_file)
    check(::renameat(dir, tmp.c_str(), dir, name.c_str()) == 0, "publish mark");
  else
    install_new(dir, tmp, name);
  if (mark_hook)
    mark_hook("after-mark-rename", seq);
  dirsync(dir);
}
struct Segment {
  std::string prefix;
  std::size_t begin, end;
};
// An interrupted allocation must never look like a numbered journal.
// Publish only a fully initialized file, and never overwrite an existing one.
void install_segment(const std::string &name, const Segment &part,
                     std::size_t capacity, int dir, Hook hook) {
  const auto tmp = name + ".tmp";
  File f(tmp, O_WRONLY | O_CREAT | O_EXCL, dir);
  if (hook)
    hook("after-segment-create", part.begin + 1);
  f.write(0, std::string(capacity, 0));
  if (hook)
    hook("after-segment-allocate", part.begin + 1);
  f.write(0, part.prefix);
  f.sync();
  f.finish();
  if (hook)
    hook("after-segment-sync", part.begin + 1);
  install_new(dir, tmp, name);
  if (hook)
    hook("after-segment-install", part.begin + 1);
  dirsync(dir);
}
std::vector<Segment> layout(const Plan &p, std::size_t capacity) {
  require(capacity >= 1024 && capacity <= 67108864 && capacity % 8 == 0,
          "segment capacity");
  std::vector<Segment> parts;
  for (std::size_t i = 0; i < p.records.size();) {
    auto chain = i ? p.records[i - 1].chain : initial(p.config);
    auto h =
        seal(header("OMJRNL01", 128) + le(parts.size()) + le(i + 1) +
             raw(chain) + raw(p.config) + le(capacity) + std::string(20, 0));
    auto begin = i;
    auto used = h.size();
    while (i < p.records.size() && used + p.records[i].bytes.size() <= capacity)
      used += p.records[i++].bytes.size();
    require(i > begin, "record exceeds segment");
    parts.push_back({h, begin, i});
  }
  return parts;
}
struct Prefix {
  std::size_t records = 0, segments = 0, durable = 0;
  std::string pending;
};
std::string read_at(int dir, const fs::path &path, std::size_t limit);
// The trusted script independently determines all lengths and bytes. Never
// use a length, offset or sequence from an untrusted segment for allocation.
Prefix inspect(const Plan &p, int dir, const std::vector<Segment> &parts,
               std::size_t capacity, const ValidateSnapshot &validate) {
  Prefix found;
  std::vector<std::pair<std::string, std::uint64_t>> snapshots;
  // Keep every lookup relative to the locked directory, even if a caller
  // moves the run and reuses its original pathname while this writer runs.
  File cursor(".", O_RDONLY | O_DIRECTORY, dir);
  auto close_dir = [](DIR *d) { ::closedir(d); };
  std::unique_ptr<DIR, decltype(close_dir)> stream(::fdopendir(cursor.fd));
  check(stream != nullptr, "open journal directory");
  cursor.fd = -1; // fdopendir took ownership.
  for (;;) {
    errno = 0;
    auto *e = ::readdir(stream.get());
    if (!e) {
      check(errno == 0, "list journal directory");
      break;
    }
    const std::string name(e->d_name);
    if (name == "." || name == "..")
      continue;
    std::uint64_t size{};
    require(entry(dir, name, &size), "missing journal entry");
    if (name.ends_with(".journal"))
      ++found.segments;
    else if (name.ends_with(".journal.tmp")) {
      require(found.pending.empty(), "multiple pending segments");
      found.pending = name;
    } else if (name.ends_with(".omsnap")) {
      require(snapshots.size() < p.snapshots.size(), "too many snapshots");
      snapshots.emplace_back(name, size);
    } else
      require(name == "durable.mark" || name == "durable.mark.tmp" ||
                  name.ends_with(".omsnap.tmp"),
              "unexpected file");
  }
  require(found.segments > 0 && found.segments <= parts.size(),
          "invalid segment count");
  for (std::size_t k = 0; k < found.segments; ++k) {
    const auto &part = parts[k];
    const auto data = read_at(dir, segment_name(k), capacity);
    require(data.size() == capacity && data.starts_with(part.prefix) &&
                found.records == part.begin,
            "invalid segment header, config or sequence");
    std::size_t pos = 128;
    while (found.records < part.end) {
      const auto &r = p.records[found.records];
      if (data.compare(pos, r.bytes.size(), r.bytes) != 0)
        break;
      pos += r.bytes.size();
      ++found.records;
    }
    require(data.find_first_not_of('\0', pos) == std::string::npos,
            "corrupt or divergent record, padding or tail");
  }
  const auto m = read_at(dir, "durable.mark", 64);
  for (std::size_t n = 1; n <= found.records; ++n) {
    if (p.records[n - 1].boundary && m == mark(p, n))
      found.durable = n;
  }
  require(found.durable > 0, "missing, damaged or ahead durable mark");
  for (const auto &[name, size] : snapshots) {
    auto it = std::ranges::find_if(p.snapshots, [&](const auto &cp) {
      return snapshot_name(cp.seq) == name;
    });
    require(it != p.snapshots.end() && it->seq <= found.records,
            "snapshot beyond journal or unrecognized");
    auto saved = size > it->bytes.size() ? std::string{}
                                         : read_at(dir, name, it->bytes.size());
    if (saved != it->bytes)
      std::fprintf(stderr,
                   "Ignoring invalid snapshot %s, using verified replay\n",
                   name.c_str());
    else
      validate(it->seq, std::string_view(saved).substr(136));
  }
  if (!found.pending.empty()) {
    require(found.segments < parts.size() &&
                found.pending == segment_name(found.segments) + ".tmp" &&
                found.records == parts[found.segments].begin,
            "unexpected pending segment");
    const auto bytes = read_at(dir, found.pending, capacity);
    const auto &header = parts[found.segments].prefix;
    // Allocation writes only zeros. A partial header can appear only after
    // allocation completes. A pending file must never contain a record.
    auto last = bytes.find_last_not_of('\0');
    require(last == std::string::npos ||
                (bytes.size() == capacity && last < header.size() &&
                 bytes.compare(0, last + 1, header, 0, last + 1) == 0),
            "invalid pending segment");
  }
  return found;
}
std::string read_at(int dir, const fs::path &path, std::size_t limit) {
  File f(path, O_RDONLY | O_NONBLOCK, dir);
  struct stat st{};
  check(::fstat(f.fd, &st) == 0, "stat");
  require(S_ISREG(st.st_mode) && st.st_size >= 0 &&
              static_cast<std::uint64_t>(st.st_size) <= limit,
          "invalid file or size");
  std::string out(static_cast<std::size_t>(st.st_size), 0);
  for (std::size_t pos = 0; pos < out.size();) {
    auto n = ::read(f.fd, out.data() + pos, out.size() - pos);
    if (n < 0 && errno == EINTR)
      continue;
    check(n > 0, "read");
    pos += static_cast<std::size_t>(n);
  }
  return out;
}
} // namespace
std::string read_file(const fs::path &path, std::size_t limit) {
  return read_at(AT_FDCWD, path, limit);
}
// Recover the script from GENESIS and INPUT alone. This pass only extracts
// candidates. persist() must still compare every regenerated byte under lock.
std::vector<std::string> journal_inputs(const fs::path &dir,
                                        std::size_t capacity) {
  require(capacity >= 1024 && capacity <= 67108864 && capacity % 8 == 0,
          "segment capacity");
  std::vector<std::string> inputs;
  std::size_t count = 0, total = 0;
  File source(dir, O_RDONLY | O_DIRECTORY);
  for (std::size_t i = 0; entry(source.fd, segment_name(i)); ++i) {
    require(i < 12289 && capacity <= 134217728 - total, "oversized run");
    total += capacity;
    auto segment = read_at(source.fd, segment_name(i), capacity);
    require(segment.size() == capacity, "short segment");
    std::string_view data(segment);
    data.remove_prefix(128);
    auto number = [](std::string_view bytes) {
      std::size_t value = 0;
      for (auto it = bytes.rbegin(); it != bytes.rend(); ++it)
        value = value * 256 + static_cast<unsigned char>(*it);
      return value;
    };
    while (data.size() >= 32 &&
           data.substr(0, 4) != std::string_view("\0\0\0\0", 4)) {
      const auto size = number(data.substr(0, 4));
      const auto type = number(data.substr(4, 2));
      require(size > 0 && size <= 65536 &&
                  ((size + 7) / 8) * 8 <= data.size() - 32,
              "invalid record length");
      const auto payload = data.substr(32, size);
      require(data.substr(28, 4) ==
                  crc(std::string(data.substr(0, 28)) + std::string(payload)),
              "invalid record checksum");
      require((count == 0 ? type == 1 : type == 2 || type == 3) &&
                  ++count <= 12289,
              "invalid record sequence");
      if (type != 3) {
        require(inputs.size() < 4097 && size <= 2048, "invalid script record");
        inputs.emplace_back(payload);
      }
      data.remove_prefix(32 + ((size + 7) / 8) * 8);
    }
  }
  require(!inputs.empty(), "missing genesis");
  return inputs;
}
Plan::Plan(const std::string &genesis, std::int64_t start)
    : config(sha256(genesis)) {
  add(1, start, genesis);
  records.back().boundary = true;
}
void Plan::add(unsigned type, std::int64_t time, const std::string &payload) {
  require(!payload.empty() && payload.size() <= 65536, "envelope size");
  auto head = le(payload.size(), 4) + le(type, 2) + le(1, 2) +
              le(records.size() + 1) + le(static_cast<std::uint64_t>(time)) +
              le(1, 4);
  auto record = head + crc(head + payload) + payload;
  auto chain =
      Sha256()
          .update(records.empty() ? initial(config) : records.back().chain)
          .update(record)
          .finish();
  record.append((8 - record.size() % 8) % 8, 0);
  records.push_back({std::move(record), chain});
}
void Plan::checkpoint(const std::string &state) {
  auto head = header("OMSNAP01", 136) + le(records.size()) +
              raw(records.back().chain) + raw(config) + raw(sha256(state)) +
              le(state.size()) + le(0, 4);
  snapshots.push_back({records.size(), seal(head) + state});
}
JournalStats persist(const Plan &p, const fs::path &dir, Mode mode,
                     std::size_t capacity, const ValidateSnapshot &validate,
                     Hook hook, std::size_t commit_groups, bool timing) {
  require(commit_groups > 0 && commit_groups <= max_commit_groups,
          "invalid commit group bound");
  using Clock = std::chrono::steady_clock;
  auto elapsed = [](Clock::time_point start) {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() -
                                                                start)
        .count();
  };
  auto measure = [&](std::int64_t &ns, auto action) {
    if (!timing) {
      action();
      return;
    }
    const auto start = Clock::now();
    action();
    ns += elapsed(start);
  };
  const auto start = timing ? Clock::now() : Clock::time_point{};
  JournalStats stats;
  const auto parts = layout(p, capacity);
  stats.segments = parts.size();
  auto run = dir;
  while (run.has_relative_path() && !run.has_filename())
    run = run.parent_path();
  require(run.has_filename(), "missing journal directory name");
  File parent(run.has_parent_path() ? run.parent_path() : fs::path("."),
              O_RDONLY | O_DIRECTORY);
  if (mode == Mode::Run) {
    check(::mkdirat(parent.fd, run.filename().c_str(), 0700) == 0,
          "create fresh run directory");
    dirsync(parent.fd);
  }
  File lock(run.filename(), O_RDONLY | O_DIRECTORY, parent.fd);
  check(::flock(lock.fd, LOCK_EX | LOCK_NB) == 0, "lock journal");
  const Prefix found = mode == Mode::Run
                           ? Prefix{}
                           : inspect(p, lock.fd, parts, capacity, validate);
  // A previously interrupted rename can be visible before the containing
  // directory has been synced. Stabilize the verified mark before using it.
  if (mode != Mode::Run) {
    if (hook)
      hook("before-reopen-dirsync", found.durable);
    dirsync(lock.fd);
  }
  if (mode == Mode::Replay) {
    require(found.records == p.records.size() && found.durable == found.records,
            "incomplete run, resume required");
    return stats;
  }
  if (!found.pending.empty())
    check(::unlinkat(lock.fd, found.pending.c_str(), 0) == 0,
          "discard pending segment");
  // A crash can leave the mark published but its checkpoint absent.
  for (const auto &cp : p.snapshots)
    if (cp.seq <= found.durable)
      publish(snapshot_name(cp.seq), cp.bytes, lock.fd);
  for (std::size_t k = 0; k < parts.size(); ++k) {
    auto path = segment_name(k);
    const auto &part = parts[k];
    if (part.end <= found.durable)
      continue;
    if (k >= found.segments)
      install_segment(path, part, capacity, lock.fd, hook);
    File f(path, O_RDWR, lock.fd);
    // Commit at the last complete group in a segment. If a group straddles
    // the roll, flush its prefix too, without publishing a partial mark.
    auto last = part.end;
    while (last > part.begin && !p.records[last - 1].boundary)
      --last;
    std::size_t pos = 128, pending = 0;
    for (auto i = part.begin; i < part.end; ++i) {
      const auto &r = p.records[i];
      if (i >= found.records)
        measure(stats.write_ns, [&] { f.write(pos, r.bytes); });
      pos += r.bytes.size();
      if (!r.boundary || i < found.durable)
        continue;
      const auto cp = std::ranges::find_if(
          p.snapshots, [&](const auto &entry) { return entry.seq == i + 1; });
      // GENESIS stands alone. Never let a snapshot get ahead of its mark.
      if (i != 0) {
        ++pending;
        if (pending < commit_groups && i + 1 != last && cp == p.snapshots.end())
          continue;
      }
      if (hook)
        hook("before-sync", i + 1);
      measure(stats.sync_ns, [&] { f.sync(); });
      if (hook)
        hook("after-sync", i + 1);
      measure(stats.mark_ns, [&] {
        publish("durable.mark", mark(p, i + 1), lock.fd, hook, i + 1);
      });
      if (hook)
        hook("after-mark", i + 1);
      stats.groups += pending;
      ++stats.commits;
      pending = 0;
      if (cp != p.snapshots.end())
        publish(snapshot_name(cp->seq), cp->bytes, lock.fd);
    }
    if (last != part.end)
      measure(stats.sync_ns, [&] { f.sync(); });
    // A delayed write error at close must stop rollover or final success.
    f.finish(hook, part.end);
  }
  if (timing)
    stats.persist_ns = elapsed(start);
  return stats;
}
} // namespace sim
