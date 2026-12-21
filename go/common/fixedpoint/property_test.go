package fixedpoint_test

import (
	"errors"
	"math"
	"math/big"
	"testing"

	fp "onemarket/go/common/fixedpoint"
	"onemarket/go/common/internal/testvec"
	"onemarket/go/common/prng"
)

const iterations = 200_000

var (
	two64   = new(big.Int).Lsh(big.NewInt(1), 64)
	maxWide = new(big.Int).Sub(new(big.Int).Lsh(big.NewInt(1), 127), big.NewInt(1))
	minWide = new(big.Int).Neg(new(big.Int).Lsh(big.NewInt(1), 127))
)

func mustParse(t testing.TB, s string) fp.Int128 {
	t.Helper()
	v, err := fp.ParseInt128(s)
	if err != nil {
		t.Fatalf("%s: %v", s, err)
	}
	return v
}

// randomWide returns a value of random bit length, close to a power of two about
// half of the time, so that carries, word boundaries and limits are all hit.
func randomWide(t testing.TB, r *prng.Rand) (fp.Int128, *big.Int) {
	x := new(big.Int).SetUint64(r.Uint64())
	x.Mul(x, two64).Add(x, new(big.Int).SetUint64(r.Uint64()))
	shift, _ := r.Bounded(129)
	x.Rsh(x, uint(shift))
	choice := r.Uint64()
	if choice&1 == 0 {
		delta := int64(choice>>8&7) - 3
		x.Lsh(big.NewInt(1), uint(choice>>16&127)).Add(x, big.NewInt(delta))
	}
	if choice&2 == 0 {
		x.Neg(x)
	}
	if x.Cmp(maxWide) > 0 {
		x.Set(maxWide)
	}
	if x.Cmp(minWide) < 0 {
		x.Set(minWide)
	}
	return mustParse(t, x.String()), x
}

func checkWide(t *testing.T, what string, got fp.Int128, err error, want *big.Int) {
	t.Helper()
	if want.Cmp(maxWide) > 0 || want.Cmp(minWide) < 0 {
		if !errors.Is(err, fp.ErrOverflow) {
			t.Fatalf("%s = %v, %v; want overflow", what, got, err)
		}
		return
	}
	if err != nil || got.String() != want.String() {
		t.Fatalf("%s = %v, %v; want %v", what, got, err, want)
	}
}

func TestPropertyInt128MatchesBig(t *testing.T) {
	r := testvec.Rand(t, "int128")
	for range iterations {
		a, x := randomWide(t, r)
		b, y := randomWide(t, r)
		if a.String() != x.String() {
			t.Fatalf("String = %s, want %s", a, x)
		}
		sum, err := a.Add(b)
		checkWide(t, x.String()+" + "+y.String(), sum, err, new(big.Int).Add(x, y))
		diff, err := a.Sub(b)
		checkWide(t, x.String()+" - "+y.String(), diff, err, new(big.Int).Sub(x, y))
		product, err := a.Mul(b)
		checkWide(t, x.String()+" * "+y.String(), product, err, new(big.Int).Mul(x, y))
		if a.Cmp(b) != x.Cmp(y) || a.Sign() != x.Sign() {
			t.Fatalf("Cmp or Sign of %v and %v", x, y)
		}
		n, err := a.Int64()
		if x.IsInt64() != (err == nil) || err == nil && n != x.Int64() {
			t.Fatalf("Int64(%v) = %d, %v", x, n, err)
		}
		u, err := a.Uint64()
		if x.IsUint64() != (err == nil) || err == nil && u != x.Uint64() {
			t.Fatalf("Uint64(%v) = %d, %v", x, u, err)
		}
	}
}

func TestPropertyInt64ProductsMatchBig(t *testing.T) {
	r := testvec.Rand(t, "mul64")
	edges := []int64{math.MinInt64, math.MinInt64 + 1, -1, 0, 1, math.MaxInt64}
	check := func(a, b int64) {
		want := new(big.Int).Mul(big.NewInt(a), big.NewInt(b))
		if got := fp.MulInt64(a, b); got.String() != want.String() {
			t.Fatalf("%d * %d = %v, want %v", a, b, got, want)
		}
	}
	for _, a := range edges {
		for _, b := range edges {
			check(a, b)
		}
	}
	for range iterations {
		check(int64(r.Uint64()), int64(r.Uint64()))
	}
}

func TestPropertyParseRejectsOutOfRange(t *testing.T) {
	r := testvec.Rand(t, "parse-range")
	for range iterations {
		x := new(big.Int).SetUint64(r.Uint64() >> 1)
		x.Mul(x, two64).Add(x, new(big.Int).SetUint64(r.Uint64()))
		scale, _ := r.Bounded(5)
		x.Lsh(x, uint(scale))
		if r.Uint64()&1 == 0 {
			x.Neg(x)
		}
		got, err := fp.ParseInt128(x.String())
		checkWide(t, "parse "+x.String(), got, err, x)
	}
}

// oracle rounds by the textbook definition, using the nearest integers on each
// side, rather than the remainder rule that the code uses.
func oracle(n, d *big.Int, mode fp.Mode) *big.Int {
	floor, m := new(big.Int).DivMod(n, d, new(big.Int)) // Euclidean, so floor for d > 0
	if m.Sign() == 0 {
		return floor
	}
	ceiling := new(big.Int).Add(floor, big.NewInt(1))
	toward, away := floor, ceiling
	if n.Sign() < 0 {
		toward, away = ceiling, floor
	}
	// Compare the distance to floor, m, with the distance to ceiling, d - m.
	half := new(big.Int).Lsh(m, 1).Cmp(d)
	switch mode {
	case fp.Down:
		return toward
	case fp.Up:
		return away
	case fp.Floor:
		return floor
	case fp.Ceiling:
		return ceiling
	}
	switch {
	case half < 0:
		return floor
	case half > 0:
		return ceiling
	case mode == fp.HalfUp:
		return away
	case floor.Bit(0) == 0:
		return floor
	default:
		return ceiling
	}
}

func TestPropertyDivRoundMatchesBig(t *testing.T) {
	r := testvec.Rand(t, "div-round")
	ties := 0
	for i := range iterations {
		a, n := randomWide(t, r)
		b, d := randomWide(t, r)
		if i%2 == 0 { // small values, so that exact results and ties are common
			small, _ := r.Range(-60, 60)
			divisor, _ := r.Range(1, 12)
			n, d = big.NewInt(small), big.NewInt(divisor)
			a, b = fp.FromInt64(small), fp.FromInt64(divisor)
		}
		if d.Sign() <= 0 {
			continue
		}
		if new(big.Int).Rem(new(big.Int).Lsh(n, 1), d).Sign() == 0 && new(big.Int).Rem(n, d).Sign() != 0 {
			ties++
		}
		for mode := fp.Down; mode <= fp.HalfEven; mode++ {
			got, err := fp.DivRound(a, b, mode)
			if want := oracle(n, d, mode); err != nil || got.String() != want.String() {
				t.Fatalf("%v / %v %v = %v, %v; want %v", n, d, mode, got, err, want)
			}
		}
	}
	if ties < 1000 {
		t.Fatalf("only %d ties exercised", ties)
	}
}

func TestPropertyNotionalMatchesBig(t *testing.T) {
	r := testvec.Rand(t, "notional")
	bdt := currency(t, "BDT")
	overflows := 0
	for range iterations {
		shift := uint(r.Uint64() & 63)
		p, q, v := int64(r.Uint64())>>shift, int64(r.Uint64()), int64(r.Uint64()>>1>>(shift/2))|1
		tick, err := fp.NewTickValue(v, bdt)
		if err != nil {
			t.Fatal(err)
		}
		want := new(big.Int).Mul(big.NewInt(p), big.NewInt(q))
		want.Mul(want, big.NewInt(v))
		got, err := fp.Notional(fp.NewPriceTicks(p), fp.NewQtyUnits(q), tick)
		if err != nil {
			overflows++
		}
		checkWide(t, "notional", got.Minor(), err, want)
	}
	if overflows == 0 || overflows == iterations {
		t.Fatalf("%d overflows, want a mix", overflows)
	}
}

func TestPropertyDecimalRoundTrip(t *testing.T) {
	r := testvec.Rand(t, "decimal")
	check := func(minor int64, exponent int) {
		text, err := fp.FormatMinor(minor, exponent)
		if err != nil {
			t.Fatal(err)
		}
		if got, err := fp.ParseMinor(text, exponent); err != nil || got != minor {
			t.Fatalf("%d at %d became %q, then %d, %v", minor, exponent, text, got, err)
		}
		// The text must denote minor / 10^exponent exactly.
		scale := new(big.Int).Exp(big.NewInt(10), big.NewInt(int64(exponent)), nil)
		ratio, ok := new(big.Rat).SetString(text)
		if !ok || ratio.Cmp(new(big.Rat).SetFrac(big.NewInt(minor), scale)) != 0 {
			t.Fatalf("%d at %d formatted as %q", minor, exponent, text)
		}
	}
	for exponent := 0; exponent <= fp.MaxExponent; exponent++ {
		for _, minor := range []int64{math.MinInt64, -1, 0, 1, math.MaxInt64} {
			check(minor, exponent)
		}
	}
	for range iterations {
		exponent, _ := r.Bounded(fp.MaxExponent + 1)
		check(int64(r.Uint64())>>(r.Uint64()&63), int(exponent))
	}
}

func FuzzParseMinor(f *testing.F) {
	for _, v := range load(f).Decimal {
		f.Add(v.Text, v.Exponent)
	}
	f.Fuzz(func(t *testing.T, text string, exponent int) {
		minor, err := fp.ParseMinor(text, exponent)
		if err != nil {
			return
		}
		want, ok := new(big.Rat).SetString(text)
		scale := new(big.Int).Exp(big.NewInt(10), big.NewInt(int64(exponent)), nil)
		if !ok || want.Cmp(new(big.Rat).SetFrac(big.NewInt(minor), scale)) != 0 {
			t.Fatalf("ParseMinor(%q, %d) = %d", text, exponent, minor)
		}
	})
}
