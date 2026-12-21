package fixedpoint

import (
	"fmt"
	"strconv"
	"strings"
)

// MaxExponent bounds minor_exponent (ADR-0003 section 2): 10^19 does not fit int64.
const MaxExponent = 18

func checkExponent(exponent int) error {
	if exponent < 0 || exponent > MaxExponent {
		return fmt.Errorf("%w: minor exponent %d", ErrArgument, exponent)
	}
	return nil
}

// ParseMinor reads decimal text as minor units under ADR-0003 section 5. The
// checks run in the documented order: grammar, precision, range.
func ParseMinor(text string, exponent int) (int64, error) {
	if err := checkExponent(exponent); err != nil {
		return 0, err
	}
	digits, neg := strings.CutPrefix(text, "-")
	whole, fraction, hasPoint := strings.Cut(digits, ".")
	if !allDigits(whole) || len(whole) > 1 && whole[0] == '0' || hasPoint && !allDigits(fraction) {
		return 0, ErrSyntax
	}
	if neg && strings.Trim(digits, "0.") == "" {
		return 0, ErrSyntax
	}
	if len(fraction) > exponent {
		return 0, ErrPrecision
	}
	minor := strings.TrimLeft(whole+fraction+strings.Repeat("0", exponent-len(fraction)), "0")
	if minor == "" {
		return 0, nil
	}
	if neg {
		minor = "-" + minor
	}
	wide, err := ParseInt128(minor)
	if err != nil {
		return 0, err
	}
	return wide.Int64()
}

func allDigits(s string) bool {
	for i := 0; i < len(s); i++ {
		if s[i] < '0' || s[i] > '9' {
			return false
		}
	}
	return s != ""
}

// FormatMinor writes minor units with exactly exponent fractional digits.
func FormatMinor(minor int64, exponent int) (string, error) {
	if err := checkExponent(exponent); err != nil {
		return "", err
	}
	digits, neg := strings.CutPrefix(strconv.FormatInt(minor, 10), "-")
	if short := exponent + 1 - len(digits); short > 0 {
		digits = strings.Repeat("0", short) + digits
	}
	point := len(digits) - exponent
	out := digits[:point]
	if exponent > 0 {
		out += "." + digits[point:]
	}
	if neg {
		out = "-" + out
	}
	return out, nil
}
