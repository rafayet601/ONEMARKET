// Offline second check. All inputs come from the locked OMS reservation path.
#include <cstdlib>
#include <iostream>
#include <onemarket/common/environment.hpp>
#include <onemarket/common/sha256.hpp>
#include <sstream>
#include <string>
namespace {
std::string decision(std::istream &input) {
  std::string rule, side, extra;
  std::int64_t price, qty, low, high, tick, lot, maximum, minor, cash, shares;
  bool entitled, live, allowed;
  if (!(input >> rule >> side >> price >> qty >> low >> high >> tick >> lot >>
        maximum >> minor >> cash >> shares >> entitled >> live >> allowed) ||
      input >> extra || !onemarket::common::parse_rule_set_id(rule))
    return {};
  const bool valid = entitled && live && allowed && low > 0 && price >= low &&
                     price <= high && tick > 0 && price % tick == 0 &&
                     qty > 0 && qty <= maximum && lot > 0 && qty % lot == 0 &&
                     minor > 0 && cash >= 0 && shares >= 0;
  const bool resources =
      valid && ((side == "BUY" && qty <= cash / minor / price) ||
                (side == "SELL" && qty <= shares));
  return rule + (resources ? " ALLOW\n" : " DENY\n");
}
} // namespace

int main(int argc, char **argv) {
  const auto *env = std::getenv("ONEMARKET_ENV");
  if (!env || !onemarket::common::parse_environment(env))
    return 2;
  if (argc == 1) {
    auto result = decision(std::cin);
    if (result.empty())
      return 2;
    std::cout << result;
    return 0;
  }
  if (argc != 2 || std::string_view(argv[1]) != "--batch")
    return 2;

  // One outstanding request on a private pipe. Echo each input to bind the
  // decision to the exact held resources and controls checked by the OMS.
  char line[512];
  unsigned sequence = 0;
  while (std::cin.getline(line, sizeof(line))) {
    if (std::cin.eof() || ++sequence > 2048 ||
        static_cast<std::size_t>(std::cin.gcount()) !=
            std::string_view(line).size() + 1)
      return 2;
    std::istringstream frame(line);
    auto result = decision(frame);
    if (result.empty())
      return 2;
    std::cout << sequence << ' ' << line << ' ' << result << std::flush;
    if (!std::cout)
      return 2;
  }
  return std::cin.eof() && !std::cin.bad() && std::cin.gcount() == 0 ? 0 : 2;
}
