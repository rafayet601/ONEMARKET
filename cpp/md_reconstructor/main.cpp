#include "book.hpp"
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <onemarket/common/environment.hpp>

namespace {
std::string read_file(const char *path, std::size_t limit) {
  std::ifstream in(path, std::ios::binary);
  std::string data(limit + 1, '\0');
  in.read(data.data(), static_cast<std::streamsize>(data.size()));
  md::require(in.eof() && !in.bad(), "missing or oversized file");
  data.resize(static_cast<std::size_t>(in.gcount()));
  return data;
}
} // namespace
int main(int argc, char **argv) {
  try {
    auto *env = std::getenv("ONEMARKET_ENV");
    md::require(env && md::parse_environment(env), "DEV or SIM required");
    md::require(
        argc == 3 || argc == 5,
        "usage: md-reconstructor PACK replay|observe|checkpoint|recover "
        "[SNAPSHOT SHA256]");
    std::string_view mode = argv[2];
    const bool observe = mode == "observe";
    md::require(
        (argc == 3 && (mode == "replay" || observe || mode == "checkpoint")) ||
            (argc == 5 && mode == "recover"),
        "bad action");
    md::Reader reader{
        md::Limits(md::decode_ingest(read_file(argv[1], 65536)).value())};
    if (mode == "recover")
      reader.restore(read_file(argv[3], 1048576), argv[4]);
    char line[2048];
    while (std::cin.getline(line, sizeof(line))) {
      md::require(!std::cin.eof(), "truncated tick");
      reader.receive({line, static_cast<std::size_t>(std::cin.gcount() - 1)});
      if (observe) {
        // Historical sequence diagnostics only. The book stays private until
        // finish() has validated the entire stream, including CLOSE and EOF.
        std::cout << "{\"next\":" << reader.next()
                  << ",\"buffered\":" << reader.buffered()
                  << ",\"gapped\":" << (reader.gapped() ? "true" : "false")
                  << ",\"live_valid\":false}\n";
        md::require(std::cout.flush().good(), "observation output failed");
      }
    }
    md::require(std::cin.eof() && !std::cin.bad(),
                "unreadable or oversized tick");
    std::cout << reader.finish(mode == "checkpoint") << '\n';
    return std::cout.flush() ? 0 : 1;
  } catch (const std::exception &e) {
    std::cerr << "INVALID: " << e.what() << '\n';
    return 1;
  }
}
