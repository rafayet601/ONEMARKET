// Package fixedpoint implements ADR-0003: integer money, price and quantity with
// checked arithmetic. Nothing here wraps, saturates or uses floating point.
package fixedpoint

import (
	"fmt"
	"math/bits"
	"strconv"
)

// Error is a stable error code from ADR-0003. Match it with errors.Is.
type Error string

func (e Error) Error() string { return string(e) }

// Codes defined by ADR-0003.
const (
	ErrOverflow  Error = "E_FP_OVERFLOW"
	ErrSyntax    Error = "E_FP_SYNTAX"
	ErrPrecision Error = "E_FP_PRECISION"
	ErrOffTick   Error = "E_FP_OFF_TICK"
	ErrArgument  Error = "E_FP_ARGUMENT"
	ErrCurrency  Error = "E_FP_CURRENCY"
)

const signBit = 1 << 63

// Int128 is a two's complement 128-bit integer with value hi * 2^64 + lo.
type Int128 struct {
	hi int64
	lo uint64
}

// Limits of Int128.
var (
	MaxInt128 = Int128{hi: 1<<63 - 1, lo: 1<<64 - 1}
	MinInt128 = Int128{hi: -1 << 63}
)

// FromInt64 converts exactly.
func FromInt64(v int64) Int128 { return Int128{hi: v >> 63, lo: uint64(v)} }

// FromUint64 converts exactly.
func FromUint64(v uint64) Int128 { return Int128{lo: v} }

// MulInt64 returns the exact product, which always fits.
func MulInt64(a, b int64) Int128 {
	hi, lo := bits.Mul64(uint64(a), uint64(b))
	if a < 0 {
		hi -= uint64(b)
	}
	if b < 0 {
		hi -= uint64(a)
	}
	return Int128{hi: int64(hi), lo: lo}
}

// Sign returns -1, 0 or 1.
func (a Int128) Sign() int {
	switch {
	case a.hi < 0:
		return -1
	case a.hi == 0 && a.lo == 0:
		return 0
	default:
		return 1
	}
}

// Cmp returns -1, 0 or 1 as a is less than, equal to or greater than b.
func (a Int128) Cmp(b Int128) int {
	switch {
	case a == b:
		return 0
	case a.hi < b.hi || a.hi == b.hi && a.lo < b.lo:
		return -1
	default:
		return 1
	}
}

// Add returns a + b or ErrOverflow.
func (a Int128) Add(b Int128) (Int128, error) {
	lo, carry := bits.Add64(a.lo, b.lo, 0)
	hi, _ := bits.Add64(uint64(a.hi), uint64(b.hi), carry)
	r := Int128{hi: int64(hi), lo: lo}
	if (a.hi < 0) == (b.hi < 0) && (r.hi < 0) != (a.hi < 0) {
		return Int128{}, ErrOverflow
	}
	return r, nil
}

// Sub returns a - b or ErrOverflow.
func (a Int128) Sub(b Int128) (Int128, error) {
	lo, borrow := bits.Sub64(a.lo, b.lo, 0)
	hi, _ := bits.Sub64(uint64(a.hi), uint64(b.hi), borrow)
	r := Int128{hi: int64(hi), lo: lo}
	if (a.hi < 0) != (b.hi < 0) && (r.hi < 0) != (a.hi < 0) {
		return Int128{}, ErrOverflow
	}
	return r, nil
}

// Mul returns a * b or ErrOverflow.
func (a Int128) Mul(b Int128) (Int128, error) {
	x, y := a.magnitude(), b.magnitude()
	if x.hi != 0 && y.hi != 0 {
		return Int128{}, ErrOverflow
	}
	hi, lo := bits.Mul64(x.lo, y.lo)
	// At most one cross product is non-zero.
	over1, cross1 := bits.Mul64(x.hi, y.lo)
	over2, cross2 := bits.Mul64(x.lo, y.hi)
	hi, carry := bits.Add64(hi, cross1+cross2, 0)
	if over1 != 0 || over2 != 0 || carry != 0 {
		return Int128{}, ErrOverflow
	}
	return fromMagnitude((a.hi < 0) != (b.hi < 0), uint128{hi, lo})
}

// Int64 narrows, or returns ErrOverflow.
func (a Int128) Int64() (int64, error) {
	if v := int64(a.lo); a.hi == v>>63 {
		return v, nil
	}
	return 0, ErrOverflow
}

// Uint64 narrows, or returns ErrOverflow.
func (a Int128) Uint64() (uint64, error) {
	if a.hi != 0 {
		return 0, ErrOverflow
	}
	return a.lo, nil
}

// String is the shortest decimal form.
func (a Int128) String() string {
	const chunk = 10_000_000_000_000_000_000 // 10^19, the largest power in uint64
	q, r := a.magnitude().quoRem(uint128{lo: chunk})
	s := strconv.FormatUint(r.lo, 10)
	if q != (uint128{}) {
		// q is at most 2^127 / 10^19, which is below 2^64.
		s = strconv.FormatUint(q.lo, 10) + fmt.Sprintf("%019d", r.lo)
	}
	if a.hi < 0 {
		return "-" + s
	}
	return s
}

// ParseInt128 reads -?(0|[1-9][0-9]*) excluding -0. It returns ErrSyntax or
// ErrOverflow.
func ParseInt128(s string) (Int128, error) {
	digits, neg := s, false
	if digits != "" && digits[0] == '-' {
		digits, neg = digits[1:], true
	}
	if digits == "" || digits[0] == '0' && (neg || len(digits) > 1) {
		return Int128{}, ErrSyntax
	}
	for i := 0; i < len(digits); i++ {
		if digits[i] < '0' || digits[i] > '9' {
			return Int128{}, ErrSyntax
		}
	}
	var m uint128
	for i := 0; i < len(digits); i++ {
		over, hi := bits.Mul64(m.hi, 10)
		carryMul, lo := bits.Mul64(m.lo, 10)
		lo, carry := bits.Add64(lo, uint64(digits[i]-'0'), 0)
		hi, carry = bits.Add64(hi, carryMul, carry)
		if over != 0 || carry != 0 {
			return Int128{}, ErrOverflow
		}
		m = uint128{hi, lo}
	}
	return fromMagnitude(neg, m)
}

// uint128 holds magnitudes, because the magnitude of MinInt128 is not an Int128.
type uint128 struct{ hi, lo uint64 }

func (a Int128) magnitude() uint128 {
	m := uint128{uint64(a.hi), a.lo}
	if a.hi < 0 {
		lo, borrow := bits.Sub64(0, m.lo, 0)
		hi, _ := bits.Sub64(0, m.hi, borrow)
		m = uint128{hi, lo}
	}
	return m
}

func fromMagnitude(neg bool, m uint128) (Int128, error) {
	if !neg {
		if m.hi >= signBit {
			return Int128{}, ErrOverflow
		}
		return Int128{int64(m.hi), m.lo}, nil
	}
	if m.hi > signBit || m.hi == signBit && m.lo != 0 {
		return Int128{}, ErrOverflow
	}
	lo, borrow := bits.Sub64(0, m.lo, 0)
	hi, _ := bits.Sub64(0, m.hi, borrow)
	return Int128{int64(hi), lo}, nil
}

func (m uint128) cmp(o uint128) int {
	switch {
	case m == o:
		return 0
	case m.hi < o.hi || m.hi == o.hi && m.lo < o.lo:
		return -1
	default:
		return 1
	}
}

func (m uint128) sub(o uint128) uint128 {
	lo, borrow := bits.Sub64(m.lo, o.lo, 0)
	hi, _ := bits.Sub64(m.hi, o.hi, borrow)
	return uint128{hi, lo}
}

// quoRem divides by d, which must not be zero.
func (m uint128) quoRem(d uint128) (q, r uint128) {
	if d.hi == 0 {
		// Dividing the high word first keeps bits.Div64 from panicking.
		q.hi, r.lo = m.hi/d.lo, m.hi%d.lo
		q.lo, r.lo = bits.Div64(r.lo, m.lo, d.lo)
		return q, r
	}
	// The quotient fits 64 bits. Estimate it from the top word of the normalized
	// divisor; after the decrement the estimate is exact or one too small.
	n := uint(bits.LeadingZeros64(d.hi))
	top := d.hi<<n | d.lo>>(64-n)
	est, _ := bits.Div64(m.hi>>1, m.hi<<63|m.lo>>1, top)
	est >>= 63 - n
	if est != 0 {
		est--
	}
	hi, lo := bits.Mul64(est, d.lo)
	r = m.sub(uint128{hi + est*d.hi, lo})
	if r.cmp(d) >= 0 {
		est++
		r = r.sub(d)
	}
	return uint128{lo: est}, r
}
