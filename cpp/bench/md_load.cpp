// Local open-loop tick and checkpoint measurements. The digest comes from
// the independent M3 fixture. Emit no timing samples for an incorrect book.
#include "book.hpp"
#include <chrono>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <iterator>
#include <onemarket/common/environment.hpp>

namespace {
using namespace md;
using Clock = std::chrono::steady_clock;
using Ns = std::chrono::nanoseconds;

struct Sample {
  Num due, start{}, finish{};
};

template <class Work>
void measure(std::string_view name, Num count, Num rate, Work work) {
  std::vector<Sample> samples;
  samples.reserve(static_cast<std::size_t>(count));
  for (Num i = 0; i < count; ++i)
    samples.push_back({i * 1000000000 / rate});
  const auto epoch = Clock::now();
  auto now = [&] {
    return std::chrono::duration_cast<Ns>(Clock::now() - epoch).count();
  };
  std::size_t i = 0;
  for (auto &s : samples) {
    do {
      s.start = now();
    } while (s.start < s.due);
    work(i++);
    s.finish = now();
  }
  std::cout << name << ' ' << rate << ' ' << count << '\n';
  for (const auto &s : samples)
    std::cout << s.due << ' ' << s.start << ' ' << s.finish << '\n';
}

void run(int argc, char **argv) {
  auto *env = std::getenv("ONEMARKET_ENV");
  require(env && parse_environment(env) && argc == 3, "expected DEV/SIM, pack and state hash");
  std::ifstream in(argv[1]);
  const std::string pack{std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>()};
  const Limits limits(decode_ingest(pack).value());
  std::vector<std::string> ticks;
  std::string line;
  while (std::getline(std::cin, line)) {
    require(ticks.size() < 14 && line.size() <= 2048, "oversized reference tape");
    ticks.push_back(line);
  }
  require(ticks.size() == 14 && std::cin.eof(), "wrong reference tape");
  Reader prefix(limits);
  for (std::size_t i = 0; i < 7; ++i)
    prefix.receive(ticks[i]);
  const auto snap = prefix.finish(true);
  const auto pin = to_hex(sha256(snap));
  auto verify = [&](Reader &r) {
    require(to_hex(sha256(r.finish())) == argv[2], "feed state drift");
  };
  Reader reader(limits);
  measure("md_tick", 2800, 20000, [&](std::size_t i) {
    const auto n = i % ticks.size();
    reader.receive(ticks[n]);
    if (n + 1 == ticks.size()) {
      verify(reader);
      reader = Reader(limits);
    }
  });
  measure("md_recovery", 1000, 2000, [&](std::size_t) {
    Reader recovered(limits);
    recovered.restore(snap, pin);
    for (std::size_t j = 7; j < ticks.size(); ++j)
      recovered.receive(ticks[j]);
    verify(recovered);
  });
}
} // namespace

int main(int argc, char **argv) {
  try {
    run(argc, argv);
    return std::cout.flush() ? 0 : 1;
  } catch (const std::exception &e) {
    std::cerr << e.what() << '\n';
    return 1;
  }
}
