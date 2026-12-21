package prng_test

import (
	"errors"
	"fmt"
	"math"
	"slices"
	"strings"
	"testing"

	"onemarket/go/common/internal/testvec"
	"onemarket/go/common/prng"
)

type distribution[T any] struct {
	Seed     uint64 `json:"master_seed"`
	Purpose  string
	Lo, Hi   int64
	Num, Den uint64
	Weights  []uint64
	Values   []T
	Draws    int `json:"draws_consumed"`
}
type vectors struct {
	Range    []distribution[int64]
	Chance   []distribution[bool]
	Weighted []distribution[int]
	Errors   []struct {
		Call, Error string
		Arguments   []uint64
	}
	Label string
	Core  struct {
		State   [4]uint64
		Outputs []uint64
	}
	Streams []struct {
		Seed    uint64 `json:"master_seed"`
		Purpose string
		State   []string `json:"state_hex_words"`
		Outputs []uint64
	}
	Bounded []struct {
		Seed    uint64 `json:"master_seed"`
		Purpose string
		N       uint64
		Values  []uint64
		Draws   int `json:"draws_consumed"`
	}
	Shuffle struct {
		Seed    uint64 `json:"master_seed"`
		Purpose string
		N       int
		Result  []int
	}
}

func load(t testing.TB) vectors {
	var v vectors
	testvec.Load(t, "test-vectors/prng.v1.json", &v)
	return v
}

func stream(t testing.TB, seed uint64, purpose string) *prng.Rand {
	t.Helper()
	r, err := prng.New(seed, purpose)
	if err != nil {
		t.Fatal(err)
	}
	return r
}

func TestVectors(t *testing.T) {
	v := load(t)
	ran := 0
	r, err := prng.FromState(v.Core.State)
	if err != nil {
		t.Fatal(err)
	}
	check := func(what string, r *prng.Rand, outputs []uint64) {
		for i, want := range outputs {
			if got := r.Uint64(); got != want {
				t.Errorf("%s output %d = %d, want %d", what, i, got, want)
			}
			ran++
		}
	}
	check("core", r, v.Core.Outputs)
	for _, s := range v.Streams {
		r := stream(t, s.Seed, s.Purpose)
		var state []string
		for _, word := range r.State() {
			state = append(state, fmt.Sprintf("%016x", word))
		}
		if !slices.Equal(state, s.State) {
			t.Errorf("%s state = %v, want %v", s.Purpose, state, s.State)
		}
		check(s.Purpose, r, s.Outputs)
	}
	testvec.Count(t, "outputs", ran, 6+3*5)

	ran = 0
	for _, b := range v.Bounded {
		r, plain := stream(t, b.Seed, b.Purpose), stream(t, b.Seed, b.Purpose)
		for i, want := range b.Values {
			if got, err := r.Bounded(b.N); err != nil || got != want {
				t.Errorf("bounded(%d) value %d = %d, %v; want %d", b.N, i, got, err, want)
			}
			ran++
		}
		for range b.Draws {
			plain.Uint64()
		}
		if r.State() != plain.State() {
			t.Errorf("bounded(%d) did not consume %d outputs", b.N, b.Draws)
		}
	}
	testvec.Count(t, "bounded", ran, 4*8)

	got := make([]int, v.Shuffle.N)
	for i := range got {
		got[i] = i
	}
	stream(t, v.Shuffle.Seed, v.Shuffle.Purpose).Shuffle(len(got), func(i, j int) { got[i], got[j] = got[j], got[i] })
	if len(got) != 10 || !slices.Equal(got, v.Shuffle.Result) {
		t.Errorf("shuffle = %v, want %v", got, v.Shuffle.Result)
	}
}

func TestArguments(t *testing.T) {
	r := stream(t, 1, "test")
	before := r.State()
	_, errState := prng.FromState([4]uint64{})
	_, errBound := r.Bounded(0)
	_, errRange := r.Range(1, 0)
	_, errDen := r.Chance(0, 0)
	_, errNone := r.Weighted(nil)
	_, errZero := r.Weighted([]uint64{0, 0})
	_, errSum := r.Weighted([]uint64{math.MaxUint64, 1})
	errs := []error{errState, errBound, errRange, errDen, errNone, errZero, errSum}
	for _, purpose := range []string{"", "A", "-a", "a b", "a\x00b", "a\n", strings.Repeat("a", 129)} {
		_, err := prng.New(1, purpose)
		errs = append(errs, err)
	}
	for i, err := range errs {
		if !errors.Is(err, prng.ErrArgument) {
			t.Errorf("case %d: %v", i, err)
		}
	}
	if r.State() != before {
		t.Error("a rejected call consumed output")
	}
	if hit, err := r.Chance(2, 1); hit || !errors.Is(err, prng.ErrArgument) || r.State() != before {
		t.Errorf("Chance(2, 1) = %v, %v", hit, err)
	}
	if _, err := prng.New(1, "workload.arrivals/instrument=123"); err != nil {
		t.Error(err)
	}
}

// Each distribution must follow the ADR formula over the raw outputs.
func TestPropertyDistributionsFollowTheRawStream(t *testing.T) {
	r, raw := stream(t, testvec.Seed, "test"), stream(t, testvec.Seed, "test")
	for range 50_000 {
		if got, err := r.Range(math.MinInt64, math.MaxInt64); err != nil || uint64(got) != raw.Uint64() {
			t.Fatalf("full range: %d, %v", got, err)
		}
		a, b := int64(raw.Uint64()), int64(raw.Uint64())
		r.Uint64()
		r.Uint64()
		lo, hi := min(a, b), max(a, b)
		got, err := r.Range(lo, hi)
		if err != nil || got < lo || got > hi {
			t.Fatalf("Range(%d, %d) = %d, %v", lo, hi, got, err)
		}
		if hi-lo != -1 { // unless the span is the whole range
			offset, _ := raw.Bounded(uint64(hi) - uint64(lo) + 1)
			if uint64(got)-uint64(lo) != offset {
				t.Fatalf("Range(%d, %d) = %d", lo, hi, got)
			}
		}

		weights := []uint64{r.Uint64() % 5, r.Uint64() % 5, 1 + r.Uint64()%5, r.Uint64() % 5}
		for range 4 {
			raw.Uint64()
		}
		index, err := r.Weighted(weights)
		x, _ := raw.Bounded(weights[0] + weights[1] + weights[2] + weights[3])
		var below uint64
		for _, w := range weights[:index] {
			below += w
		}
		if err != nil || x < below || x >= below+weights[index] {
			t.Fatalf("Weighted(%v) = %d for draw %d, %v", weights, index, x, err)
		}

		hit, err := r.Chance(3, 10)
		x, _ = raw.Bounded(10)
		if err != nil || hit != (x < 3) {
			t.Fatalf("Chance(3, 10) = %v for draw %d, %v", hit, x, err)
		}
	}
	if r.State() != raw.State() {
		t.Fatal("output consumption differs")
	}
}

func TestPropertyShuffleIsAPermutation(t *testing.T) {
	r := stream(t, testvec.Seed, "test")
	for n := range 200 {
		values := make([]int, n)
		for i := range values {
			values[i] = i
		}
		r.Shuffle(n, func(i, j int) { values[i], values[j] = values[j], values[i] })
		slices.Sort(values)
		for i, v := range values {
			if i != v {
				t.Fatalf("n=%d lost element %d", n, i)
			}
		}
	}
}

func checkDraws[T comparable](t *testing.T, v distribution[T], draw func(*prng.Rand) (T, error)) {
	t.Helper()
	r, raw := stream(t, v.Seed, v.Purpose), stream(t, v.Seed, v.Purpose)
	for i, want := range v.Values {
		if got, err := draw(r); err != nil || got != want {
			t.Errorf("%s[%d] = %v, %v, want %v", v.Purpose, i, got, err, want)
		}
	}
	for range v.Draws {
		raw.Uint64()
	}
	if r.State() != raw.State() {
		t.Errorf("%s consumed wrong number of draws", v.Purpose)
	}
}

func TestDerivedVectors(t *testing.T) {
	v := load(t)
	testvec.Count(t, "distributions", len(v.Range)+len(v.Chance)+len(v.Weighted), 10)
	for _, s := range v.Range {
		checkDraws(t, s, func(r *prng.Rand) (int64, error) { return r.Range(s.Lo, s.Hi) })
	}
	for _, s := range v.Chance {
		checkDraws(t, s, func(r *prng.Rand) (bool, error) { return r.Chance(s.Num, s.Den) })
	}
	for _, s := range v.Weighted {
		checkDraws(t, s, func(r *prng.Rand) (int, error) { return r.Weighted(s.Weights) })
	}
	r := stream(t, testvec.Seed, "fixture.errors")
	before := r.State()
	testvec.Count(t, "errors", len(v.Errors), 7)
	for _, s := range v.Errors {
		a := s.Arguments
		var err error
		switch s.Call {
		case "bounded":
			_, err = r.Bounded(a[0])
		case "range":
			_, err = r.Range(int64(a[0]), int64(a[1]))
		case "chance":
			_, err = r.Chance(a[0], a[1])
		case "weighted":
			_, err = r.Weighted(a)
		default:
			t.Fatal(s.Call)
		}
		if !errors.Is(err, prng.ErrArgument) || !errors.Is(err, prng.Error(s.Error)) || r.State() != before {
			t.Errorf("%+v: %v", s, err)
		}
	}
}
