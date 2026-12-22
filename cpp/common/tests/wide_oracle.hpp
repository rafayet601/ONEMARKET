// A deliberately simple big integer: sign, and magnitude in base 10^9 held in
// 64-bit words. It shares no code and no 128-bit arithmetic with the library.
#pragma once

#include <algorithm>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

class Wide {
 public:
  Wide() = default;

  static Wide parse(std::string_view text) {
    Wide out;
    out.negative_ = text.starts_with('-');
    if (out.negative_) text.remove_prefix(1);
    while (!text.empty()) {
      const std::size_t take = std::min<std::size_t>(9, text.size());
      std::uint64_t limb = 0;
      for (const char c : text.substr(text.size() - take)) limb = limb * 10 + static_cast<std::uint64_t>(c - '0');
      out.limbs_.push_back(limb);
      text.remove_suffix(take);
    }
    out.trim();
    return out;
  }

  static Wide power_of_two(unsigned exponent) {
    Wide out = parse("1");
    for (unsigned i = 0; i < exponent; ++i) out = out + out;
    return out;
  }

  std::string to_string() const {
    if (limbs_.empty()) return "0";
    std::string out = negative_ ? "-" : "";
    out += std::to_string(limbs_.back());
    for (std::size_t i = limbs_.size() - 1; i-- > 0;) {
      const std::string part = std::to_string(limbs_[i]);
      out += std::string(9 - part.size(), '0') + part;
    }
    return out;
  }

  Wide operator-() const {
    Wide out = *this;
    out.negative_ = !negative_ && !limbs_.empty();
    return out;
  }
  Wide abs() const { return negative_ ? -*this : *this; }
  bool negative() const { return negative_; }
  bool odd() const { return !limbs_.empty() && limbs_[0] % 2 == 1; }

  friend Wide operator+(const Wide& a, const Wide& b) {
    if (a.negative_ == b.negative_) {
      Wide out = add(a, b);
      out.negative_ = a.negative_;
      return out;
    }
    const bool a_larger = compare(a, b) >= 0;
    Wide out = a_larger ? subtract(a, b) : subtract(b, a);
    out.negative_ = a_larger ? a.negative_ : b.negative_;
    out.trim();
    return out;
  }
  friend Wide operator-(const Wide& a, const Wide& b) { return a + -b; }
  friend Wide operator*(const Wide& a, const Wide& b) {
    Wide out;
    out.limbs_.assign(a.limbs_.size() + b.limbs_.size() + 1, 0);
    for (std::size_t i = 0; i < a.limbs_.size(); ++i) {
      for (std::size_t j = 0; j < b.limbs_.size(); ++j) {
        out.limbs_[i + j] += a.limbs_[i] * b.limbs_[j];
        out.limbs_[i + j + 1] += out.limbs_[i + j] / kBase;
        out.limbs_[i + j] %= kBase;
      }
    }
    for (std::size_t i = 0; i + 1 < out.limbs_.size(); ++i) {
      out.limbs_[i + 1] += out.limbs_[i] / kBase;
      out.limbs_[i] %= kBase;
    }
    out.negative_ = a.negative_ != b.negative_;
    out.trim();
    return out;
  }

  friend bool operator==(const Wide& a, const Wide& b) {
    if (a.negative_ != b.negative_ || a.limbs_.size() != b.limbs_.size()) return false;
    // Compare limbs directly: GCC 14 can warn on the empty-vector memcmp path.
    for (std::size_t i = 0; i < a.limbs_.size(); ++i) {
      if (a.limbs_[i] != b.limbs_[i]) return false;
    }
    return true;
  }
  friend bool operator<(const Wide& a, const Wide& b) { return (a - b).negative_; }
  friend bool operator<=(const Wide& a, const Wide& b) { return !(b < a); }

 private:
  static constexpr std::uint64_t kBase = 1'000'000'000;

  static std::uint64_t limb(const Wide& w, std::size_t i) { return i < w.limbs_.size() ? w.limbs_[i] : 0; }
  static int compare(const Wide& a, const Wide& b) {  // magnitudes
    for (std::size_t i = std::max(a.limbs_.size(), b.limbs_.size()); i-- > 0;) {
      if (limb(a, i) != limb(b, i)) return limb(a, i) < limb(b, i) ? -1 : 1;
    }
    return 0;
  }
  static Wide add(const Wide& a, const Wide& b) {  // magnitudes
    Wide out;
    std::uint64_t carry = 0;
    for (std::size_t i = 0; i < std::max(a.limbs_.size(), b.limbs_.size()) || carry != 0; ++i) {
      const std::uint64_t sum = limb(a, i) + limb(b, i) + carry;
      out.limbs_.push_back(sum % kBase);
      carry = sum / kBase;
    }
    return out;
  }
  static Wide subtract(const Wide& a, const Wide& b) {  // magnitudes, a >= b
    Wide out;
    std::uint64_t borrow = 0;
    for (std::size_t i = 0; i < a.limbs_.size(); ++i) {
      const std::uint64_t right = limb(b, i) + borrow;
      borrow = limb(a, i) < right ? 1 : 0;
      out.limbs_.push_back(limb(a, i) + borrow * kBase - right);
    }
    return out;
  }
  void trim() {
    while (!limbs_.empty() && limbs_.back() == 0) limbs_.pop_back();
    if (limbs_.empty()) negative_ = false;
  }

  bool negative_ = false;
  std::vector<std::uint64_t> limbs_;  // least significant first, no leading zero
};
