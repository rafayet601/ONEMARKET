// Package prng is the seeded generator of ADR-0005 section 3: xoshiro256** with
// purpose-separated streams. It is for generators of inputs only. A state machine
// must never draw from it, and it has no security property.
package prng

import (
	"encoding/binary"
	"fmt"
	"math/bits"
	"regexp"

	"onemarket/go/common/digest"
)

// Error is a stable error code from ADR-0005. Match it with errors.Is.
type Error string

func (e Error) Error() string { return string(e) }

// ErrArgument reports an invalid seed state, purpose, bound, range, probability or
// weight. It is the only error of this package.
const ErrArgument Error = "E_PRNG_ARGUMENT"

var purposePattern = regexp.MustCompile(`^[a-z0-9][a-z0-9._/=-]{0,127}$`)

// Rand is one stream. It is not safe for concurrent use.
type Rand struct{ s [4]uint64 }

// New returns the stream for one purpose of a run. Give each independent use its
// own purpose, so that adding a consumer never shifts another stream.
func New(masterSeed uint64, purpose string) (*Rand, error) {
	if !purposePattern.MatchString(purpose) {
		return nil, fmt.Errorf("%w: purpose %q", ErrArgument, purpose)
	}
	d := digest.Domain("onemarket.prng.v1", []byte(purpose), []byte{0}, digest.LE64(masterSeed))
	var s [4]uint64
	for i := range s {
		s[i] = binary.LittleEndian.Uint64(d[8*i:])
	}
	return fromState(s)
}

func fromState(s [4]uint64) (*Rand, error) {
	if s == [4]uint64{} {
		return nil, fmt.Errorf("%w: all-zero state", ErrArgument)
	}
	return &Rand{s}, nil
}

// Uint64 returns the next output.
func (r *Rand) Uint64() uint64 {
	s := &r.s
	result := bits.RotateLeft64(s[1]*5, 7) * 9
	t := s[1] << 17
	s[2] ^= s[0]
	s[3] ^= s[1]
	s[1] ^= s[2]
	s[0] ^= s[3]
	s[2] ^= t
	s[3] = bits.RotateLeft64(s[3], 45)
	return result
}

// Bounded returns an unbiased value in [0, n). n must not be 0. Every attempt
// consumes exactly one output, including when n is 1.
func (r *Rand) Bounded(n uint64) (uint64, error) {
	if n == 0 {
		return 0, fmt.Errorf("%w: bound is 0", ErrArgument)
	}
	return r.bounded(n), nil
}

func (r *Rand) bounded(n uint64) uint64 {
	threshold := (0 - n) % n
	for {
		if x := r.Uint64(); x >= threshold {
			return x % n
		}
	}
}

// Range returns an unbiased value in [lo, hi].
func (r *Rand) Range(lo, hi int64) (int64, error) {
	if lo > hi {
		return 0, fmt.Errorf("%w: range [%d, %d]", ErrArgument, lo, hi)
	}
	span := uint64(hi) - uint64(lo) + 1
	if span == 0 { // the whole int64 range
		return int64(r.Uint64()), nil
	}
	return int64(uint64(lo) + r.bounded(span)), nil
}

// Chance returns true with probability num/den. Requires 0 <= num <= den and den > 0.
func (r *Rand) Chance(num, den uint64) (bool, error) {
	if den == 0 || num > den {
		return false, fmt.Errorf("%w: probability %d/%d", ErrArgument, num, den)
	}
	return r.bounded(den) < num, nil
}

// Weighted returns an index chosen in proportion to its weight. The sum must be
// positive and fit uint64.
func (r *Rand) Weighted(weights []uint64) (int, error) {
	var total, carry uint64
	for _, w := range weights {
		if total, carry = bits.Add64(total, w, 0); carry != 0 {
			return 0, fmt.Errorf("%w: weights overflow", ErrArgument)
		}
	}
	if total == 0 {
		return 0, fmt.Errorf("%w: weights sum to 0", ErrArgument)
	}
	x := r.bounded(total)
	for i, w := range weights {
		if x < w {
			return i, nil
		}
		x -= w
	}
	panic("prng: unreachable, x is below the sum of weights")
}

// Shuffle permutes n elements through swap. It does nothing if n is below 2.
func (r *Rand) Shuffle(n int, swap func(i, j int)) {
	for i := n - 1; i > 0; i-- {
		swap(i, int(r.bounded(uint64(i)+1)))
	}
}
