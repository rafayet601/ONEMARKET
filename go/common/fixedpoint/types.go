package fixedpoint

import "fmt"

// The types below are structs, not named integers. A named integer would accept
// untyped constants and would compile a bare +, which wraps silently in Go.

// PriceTicks is a count of ticks. The tick rule gives its value.
type PriceTicks struct{ v int64 }

// QtyUnits is a count of single tradable units, never lots.
type QtyUnits struct{ v int64 }

// NewPriceTicks wraps a raw tick count.
func NewPriceTicks(v int64) PriceTicks { return PriceTicks{v} }

// NewQtyUnits wraps a raw unit count.
func NewQtyUnits(v int64) QtyUnits { return QtyUnits{v} }

// Int64 returns the raw tick count.
func (p PriceTicks) Int64() int64 { return p.v }

// Int64 returns the raw unit count.
func (q QtyUnits) Int64() int64 { return q.v }

// Add returns p + o or ErrOverflow.
func (p PriceTicks) Add(o PriceTicks) (PriceTicks, error) {
	v, err := add64(p.v, o.v)
	return PriceTicks{v}, err
}

// Sub returns p - o or ErrOverflow.
func (p PriceTicks) Sub(o PriceTicks) (PriceTicks, error) {
	v, err := sub64(p.v, o.v)
	return PriceTicks{v}, err
}

// Add returns q + o or ErrOverflow.
func (q QtyUnits) Add(o QtyUnits) (QtyUnits, error) {
	v, err := add64(q.v, o.v)
	return QtyUnits{v}, err
}

// Sub returns q - o or ErrOverflow.
func (q QtyUnits) Sub(o QtyUnits) (QtyUnits, error) {
	v, err := sub64(q.v, o.v)
	return QtyUnits{v}, err
}

func add64(a, b int64) (int64, error) {
	r := a + b
	if (a^r)&(b^r) < 0 {
		return 0, ErrOverflow
	}
	return r, nil
}

func sub64(a, b int64) (int64, error) {
	r := a - b
	if (a^b)&(a^r) < 0 {
		return 0, ErrOverflow
	}
	return r, nil
}

// Currency is a three-letter uppercase code. The zero value is invalid.
type Currency struct{ code string }

// NewCurrency checks the shape of code. It does not check that the currency
// exists.
func NewCurrency(code string) (Currency, error) {
	if len(code) != 3 {
		return Currency{}, fmt.Errorf("%w: currency %q", ErrCurrency, code)
	}
	for i := 0; i < 3; i++ {
		if code[i] < 'A' || code[i] > 'Z' {
			return Currency{}, fmt.Errorf("%w: currency %q", ErrCurrency, code)
		}
	}
	return Currency{code}, nil
}

func (c Currency) String() string { return c.code }

func (c Currency) match(o Currency) error {
	if c.code == "" || c != o {
		return fmt.Errorf("%w: %q and %q", ErrCurrency, c.code, o.code)
	}
	return nil
}

// Money is a stored amount of int64 minor units in one currency.
type Money struct {
	minor    int64
	currency Currency
}

// NewMoney wraps raw minor units.
func NewMoney(minor int64, currency Currency) Money { return Money{minor, currency} }

// Minor returns the raw minor units.
func (m Money) Minor() int64 { return m.minor }

// Currency returns the currency.
func (m Money) Currency() Currency { return m.currency }

// Total widens m for intermediate arithmetic.
func (m Money) Total() MoneyTotal { return MoneyTotal{FromInt64(m.minor), m.currency} }

// Add returns m + o, ErrCurrency or ErrOverflow.
func (m Money) Add(o Money) (Money, error) {
	if err := m.currency.match(o.currency); err != nil {
		return Money{}, err
	}
	v, err := add64(m.minor, o.minor)
	if err != nil {
		return Money{}, err
	}
	return Money{v, m.currency}, nil
}

// Sub returns m - o, ErrCurrency or ErrOverflow.
func (m Money) Sub(o Money) (Money, error) {
	if err := m.currency.match(o.currency); err != nil {
		return Money{}, err
	}
	v, err := sub64(m.minor, o.minor)
	if err != nil {
		return Money{}, err
	}
	return Money{v, m.currency}, nil
}

// MoneyTotal is an intermediate amount of 128-bit minor units.
type MoneyTotal struct {
	minor    Int128
	currency Currency
}

// Minor returns the raw minor units.
func (t MoneyTotal) Minor() Int128 { return t.minor }

// Currency returns the currency.
func (t MoneyTotal) Currency() Currency { return t.currency }

// Add returns t + o, ErrCurrency or ErrOverflow.
func (t MoneyTotal) Add(o MoneyTotal) (MoneyTotal, error) {
	if err := t.currency.match(o.currency); err != nil {
		return MoneyTotal{}, err
	}
	v, err := t.minor.Add(o.minor)
	if err != nil {
		return MoneyTotal{}, err
	}
	return MoneyTotal{v, t.currency}, nil
}

// Sub returns t - o, ErrCurrency or ErrOverflow.
func (t MoneyTotal) Sub(o MoneyTotal) (MoneyTotal, error) {
	if err := t.currency.match(o.currency); err != nil {
		return MoneyTotal{}, err
	}
	v, err := t.minor.Sub(o.minor)
	if err != nil {
		return MoneyTotal{}, err
	}
	return MoneyTotal{v, t.currency}, nil
}

// Narrow converts to a stored amount or returns ErrOverflow.
func (t MoneyTotal) Narrow() (Money, error) {
	v, err := t.minor.Int64()
	if err != nil {
		return Money{}, err
	}
	return Money{v, t.currency}, nil
}

// TickValue is tick_value_minor: minor units per tick per unit of quantity. The
// zero value is invalid.
type TickValue struct {
	minor    int64
	currency Currency
}

// NewTickValue requires minor >= 1.
func NewTickValue(minor int64, currency Currency) (TickValue, error) {
	if minor < 1 {
		return TickValue{}, fmt.Errorf("%w: tick value %d", ErrArgument, minor)
	}
	return TickValue{minor, currency}, nil
}

// Notional returns price * qty * tick exactly, or ErrOverflow. It never rounds.
func Notional(price PriceTicks, qty QtyUnits, tick TickValue) (MoneyTotal, error) {
	if tick.minor < 1 {
		return MoneyTotal{}, fmt.Errorf("%w: tick value %d", ErrArgument, tick.minor)
	}
	v, err := MulInt64(price.v, qty.v).Mul(FromInt64(tick.minor))
	if err != nil {
		return MoneyTotal{}, err
	}
	return MoneyTotal{v, tick.currency}, nil
}

// ParsePrice reads decimal text as ticks. A value between ticks is ErrOffTick.
func ParsePrice(text string, exponent int, tick TickValue) (PriceTicks, error) {
	if tick.minor < 1 {
		return PriceTicks{}, fmt.Errorf("%w: tick value %d", ErrArgument, tick.minor)
	}
	minor, err := ParseMinor(text, exponent)
	if err != nil {
		return PriceTicks{}, err
	}
	if minor%tick.minor != 0 {
		return PriceTicks{}, ErrOffTick
	}
	return PriceTicks{minor / tick.minor}, nil
}

// Rate is a numerator over a fixed scale. The zero value is invalid.
type Rate struct{ num, scale int64 }

// Bps is a rate in ten-thousandths.
func Bps(n int64) Rate { return Rate{n, 10_000} }

// Ppm is a rate in millionths.
func Ppm(n int64) Rate { return Rate{n, 1_000_000} }

// ApplyRate multiplies before dividing, and rounds once by mode. A bad mode is
// ErrArgument even if the product would overflow.
func ApplyRate(amount MoneyTotal, rate Rate, mode Mode) (MoneyTotal, error) {
	if err := mode.check(); err != nil {
		return MoneyTotal{}, err
	}
	product, err := amount.minor.Mul(FromInt64(rate.num))
	if err != nil {
		return MoneyTotal{}, err
	}
	v, err := DivRound(product, FromInt64(rate.scale), mode)
	if err != nil {
		return MoneyTotal{}, err
	}
	return MoneyTotal{v, amount.currency}, nil
}
