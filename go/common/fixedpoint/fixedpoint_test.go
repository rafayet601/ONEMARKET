package fixedpoint_test

import (
	"errors"
	"math"
	"testing"

	fp "onemarket/go/common/fixedpoint"
)

func TestParseMinorEdges(t *testing.T) {
	for _, tt := range []struct {
		text     string
		exponent int
		want     int64
		err      error
	}{
		{"-92233720368547758.08", 2, math.MinInt64, nil},
		{"-92233720368547758.09", 2, 0, fp.ErrOverflow},
		{"9223372036854775807", 0, math.MaxInt64, nil},
		{"9.223372036854775807", 18, math.MaxInt64, nil},
		{"10", 18, 0, fp.ErrOverflow},
		{"99999999999999999999999999999999999999999999", 0, 0, fp.ErrOverflow},
		{"1.0", 0, 0, fp.ErrPrecision},
		{"1.", 0, 0, fp.ErrSyntax},
		// The grammar check comes before precision and range.
		{"-0.0000", 2, 0, fp.ErrSyntax},
		{"99999999999999999999999999999999999999999999.001", 2, 0, fp.ErrPrecision},
		{"-", 2, 0, fp.ErrSyntax},
		{"--1", 2, 0, fp.ErrSyntax},
		{"1.2.3", 2, 0, fp.ErrSyntax},
		{"१", 2, 0, fp.ErrSyntax},
		{"1", -1, 0, fp.ErrArgument},
		{"1", 19, 0, fp.ErrArgument},
	} {
		got, err := fp.ParseMinor(tt.text, tt.exponent)
		if got != tt.want || !errors.Is(err, tt.err) {
			t.Errorf("ParseMinor(%q, %d) = %d, %v; want %d, %v", tt.text, tt.exponent, got, err, tt.want, tt.err)
		}
	}
}

func TestFormatMinor(t *testing.T) {
	for _, tt := range []struct {
		minor    int64
		exponent int
		want     string
	}{
		{0, 2, "0.00"}, {1, 2, "0.01"}, {-1, 2, "-0.01"}, {-150, 2, "-1.50"}, {10425, 2, "104.25"},
		{7, 0, "7"}, {math.MinInt64, 2, "-92233720368547758.08"}, {math.MinInt64, 18, "-9.223372036854775808"},
	} {
		if got, err := fp.FormatMinor(tt.minor, tt.exponent); got != tt.want || err != nil {
			t.Errorf("FormatMinor(%d, %d) = %q, %v; want %q", tt.minor, tt.exponent, got, err, tt.want)
		}
	}
	if _, err := fp.FormatMinor(1, 19); !errors.Is(err, fp.ErrArgument) {
		t.Errorf("exponent 19: %v", err)
	}
}

func TestDivRoundArguments(t *testing.T) {
	one, zero := fp.FromInt64(1), fp.Int128{}
	for _, tt := range []struct {
		d    fp.Int128
		mode fp.Mode
	}{{zero, fp.Down}, {fp.FromInt64(-1), fp.Down}, {one, 0}, {one, fp.HalfEven + 1}} {
		if _, err := fp.DivRound(one, tt.d, tt.mode); !errors.Is(err, fp.ErrArgument) {
			t.Errorf("DivRound(1, %v, %v): %v", tt.d, tt.mode, err)
		}
	}
	if _, err := fp.ParseMode("half_up"); !errors.Is(err, fp.ErrArgument) {
		t.Errorf("ParseMode: %v", err)
	}
}

func TestInt64ChecksAtTheLimits(t *testing.T) {
	q := fp.NewQtyUnits
	if _, err := q(math.MaxInt64).Add(q(1)); err != fp.ErrOverflow {
		t.Errorf("max + 1: %v", err)
	}
	if _, err := q(math.MinInt64).Sub(q(1)); err != fp.ErrOverflow {
		t.Errorf("min - 1: %v", err)
	}
	if _, err := q(0).Sub(q(math.MinInt64)); err != fp.ErrOverflow {
		t.Errorf("0 - min: %v", err)
	}
	if got, err := q(-1).Sub(q(math.MinInt64)); err != nil || got.Int64() != math.MaxInt64 {
		t.Errorf("-1 - min = %v, %v", got, err)
	}
	p := fp.NewPriceTicks
	if _, err := p(math.MinInt64).Add(p(-1)); err != fp.ErrOverflow {
		t.Errorf("price min + -1: %v", err)
	}
	if got, err := p(5).Sub(p(7)); err != nil || got != p(-2) {
		t.Errorf("5 - 7 = %v, %v", got, err)
	}
}

func TestMoney(t *testing.T) {
	bdt, usd := currency(t, "BDT"), currency(t, "USD")
	a, b := fp.NewMoney(math.MaxInt64, bdt), fp.NewMoney(1, bdt)
	if _, err := a.Add(b); !errors.Is(err, fp.ErrOverflow) {
		t.Errorf("stored overflow: %v", err)
	}
	if _, err := fp.NewMoney(math.MinInt64, bdt).Sub(b); !errors.Is(err, fp.ErrOverflow) {
		t.Errorf("stored underflow: %v", err)
	}
	sum, err := a.Total().Add(b.Total())
	if err != nil || sum.Minor().String() != "9223372036854775808" {
		t.Errorf("wide sum = %v, %v", sum.Minor(), err)
	}
	if _, err := sum.Narrow(); !errors.Is(err, fp.ErrOverflow) {
		t.Errorf("narrow: %v", err)
	}
	if diff, err := sum.Sub(b.Total()); err != nil || diff != a.Total() {
		t.Errorf("wide difference = %v, %v", diff, err)
	}
	other := fp.NewMoney(1, usd)
	for name, err := range map[string]error{
		"Add":       second(b.Add(other)),
		"Sub":       second(b.Sub(other)),
		"Total.Add": second(b.Total().Add(other.Total())),
		"Total.Sub": second(b.Total().Sub(other.Total())),
		"unset":     second(fp.Money{}.Add(fp.Money{})),
	} {
		if !errors.Is(err, fp.ErrCurrency) {
			t.Errorf("%s: %v", name, err)
		}
	}
	for _, code := range []string{"", "bdt", "BD", "BDTX", "B1T"} {
		if _, err := fp.NewCurrency(code); !errors.Is(err, fp.ErrCurrency) || errors.Is(err, fp.ErrArgument) {
			t.Errorf("currency %q: %v", code, err)
		}
	}
}

// A bad call is ErrArgument even when the arithmetic would overflow as well
// (ADR-0003 section 3).
func TestBadArgumentsComeBeforeOverflow(t *testing.T) {
	bdt := currency(t, "BDT")
	tick, err := fp.NewTickValue(math.MaxInt64, bdt)
	if err != nil {
		t.Fatal(err)
	}
	price, qty := fp.NewPriceTicks(math.MaxInt64), fp.NewQtyUnits(math.MaxInt64)
	one, err := fp.NewTickValue(1, bdt)
	if err != nil {
		t.Fatal(err)
	}
	amount, err := fp.Notional(price, qty, one)
	if err != nil {
		t.Fatal(err)
	}
	huge := fp.Ppm(math.MaxInt64)
	for name, c := range map[string]struct{ got, want error }{
		"valid call overflows":    {second(fp.ApplyRate(amount, huge, fp.Down)), fp.ErrOverflow},
		"ApplyRate mode 0":        {second(fp.ApplyRate(amount, huge, 0)), fp.ErrArgument},
		"ApplyRate mode 99":       {second(fp.ApplyRate(amount, huge, 99)), fp.ErrArgument},
		"DivRound mode 99":        {second(fp.DivRound(fp.MinInt128, fp.FromInt64(1), 99)), fp.ErrArgument},
		"DivRound mode 0, exact":  {second(fp.DivRound(fp.FromInt64(4), fp.FromInt64(2), 0)), fp.ErrArgument},
		"valid notional overflow": {second(fp.Notional(price, qty, tick)), fp.ErrOverflow},
		"Notional unset tick":     {second(fp.Notional(price, qty, fp.TickValue{})), fp.ErrArgument},
	} {
		if !errors.Is(c.got, c.want) {
			t.Errorf("%s: %v, want %v", name, c.got, c.want)
		}
	}
}

// A result must carry the currency it came from. Two currencies, so that a constant
// cannot pass.
func TestResultsKeepTheirCurrency(t *testing.T) {
	for _, code := range []string{"BDT", "USD"} {
		want := currency(t, code)
		tick, err := fp.NewTickValue(1, want)
		if err != nil {
			t.Fatal(err)
		}
		notional, err := fp.Notional(fp.NewPriceTicks(10425), fp.NewQtyUnits(500), tick)
		if err != nil || notional.Currency() != want {
			t.Errorf("Notional in %s: currency %q, %v", code, notional.Currency(), err)
		}
		// Each step starts from a known currency, so one fault cannot hide another.
		amount := fp.NewMoney(5212500, want).Total()
		if amount.Currency() != want {
			t.Errorf("Total in %s: currency %q", code, amount.Currency())
		}
		for _, rate := range []fp.Rate{fp.Ppm(225), fp.Bps(1)} {
			if fee, err := fp.ApplyRate(amount, rate, fp.HalfUp); err != nil || fee.Currency() != want {
				t.Errorf("ApplyRate in %s: currency %q, %v", code, fee.Currency(), err)
			}
		}
		if stored, err := amount.Narrow(); err != nil || stored != fp.NewMoney(5212500, want) {
			t.Errorf("Narrow in %s: currency %q, %v", code, stored.Currency(), err)
		}
	}
}

func second[T any](_ T, err error) error { return err }

func TestUnsetTickValueIsRejected(t *testing.T) {
	if _, err := fp.NewTickValue(0, currency(t, "BDT")); !errors.Is(err, fp.ErrArgument) {
		t.Errorf("NewTickValue(0): %v", err)
	}
	if _, err := fp.Notional(fp.NewPriceTicks(1), fp.NewQtyUnits(1), fp.TickValue{}); !errors.Is(err, fp.ErrArgument) {
		t.Errorf("Notional: %v", err)
	}
	if _, err := fp.ParsePrice("1", 2, fp.TickValue{}); !errors.Is(err, fp.ErrArgument) {
		t.Errorf("ParsePrice: %v", err)
	}
}

// The expected values are the last rounding row of ADR-0003 section 8.
func TestApplyRate(t *testing.T) {
	amount := fp.NewMoney(5212500, currency(t, "BDT")).Total()
	down, err1 := fp.ApplyRate(amount, fp.Ppm(225), fp.Down)
	up, err2 := fp.ApplyRate(amount, fp.Ppm(225), fp.HalfUp)
	if err1 != nil || err2 != nil || down.Minor() != fp.FromInt64(1172) || up.Minor() != fp.FromInt64(1173) {
		t.Errorf("225 ppm = %v %v, %v %v", down, err1, up, err2)
	}
	if got, err := fp.ApplyRate(amount, fp.Bps(100), fp.Down); err != nil || got.Minor() != fp.FromInt64(52125) {
		t.Errorf("100 bps = %v, %v", got, err)
	}
	if _, err := fp.ApplyRate(amount, fp.Rate{}, fp.Down); !errors.Is(err, fp.ErrArgument) {
		t.Errorf("unset rate: %v", err)
	}
	if _, err := fp.ApplyRate(amount, fp.Ppm(1), 0); !errors.Is(err, fp.ErrArgument) {
		t.Errorf("unset mode: %v", err)
	}
}
