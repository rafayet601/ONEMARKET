package fixedpoint

import "fmt"

// Mode is a rounding mode. The zero value is invalid, so a forgotten mode is an
// error rather than a default.
type Mode uint8

// Rounding modes of ADR-0003 section 4.
const (
	Down Mode = iota + 1
	Up
	Floor
	Ceiling
	HalfUp
	HalfEven
)

var modeNames = [...]string{Down: "DOWN", Up: "UP", Floor: "FLOOR", Ceiling: "CEILING", HalfUp: "HALF_UP", HalfEven: "HALF_EVEN"}

func (m Mode) String() string {
	if m < Down || m > HalfEven {
		return "INVALID"
	}
	return modeNames[m]
}

// ParseMode reads a mode name as a rule pack spells it.
func ParseMode(name string) (Mode, error) {
	for m := Down; m <= HalfEven; m++ {
		if modeNames[m] == name {
			return m, nil
		}
	}
	return 0, fmt.Errorf("%w: rounding mode %q", ErrArgument, name)
}

func (m Mode) check() error {
	if m < Down || m > HalfEven {
		return fmt.Errorf("%w: rounding mode %d", ErrArgument, m)
	}
	return nil
}

// DivRound returns n / d rounded by mode. It requires d > 0 and a valid mode,
// and cannot overflow.
func DivRound(n, d Int128, mode Mode) (Int128, error) {
	if d.Sign() <= 0 {
		return Int128{}, fmt.Errorf("%w: divisor must be positive", ErrArgument)
	}
	if err := mode.check(); err != nil {
		return Int128{}, err
	}
	neg := n.hi < 0
	divisor := d.magnitude()
	q, r := n.magnitude().quoRem(divisor)
	exact := r == uint128{}
	// Comparing r with d - r, not 2r with d, cannot overflow.
	half := r.cmp(divisor.sub(r))
	var away bool
	switch mode {
	case Down:
	case Up:
		away = !exact
	case Floor:
		away = !exact && neg
	case Ceiling:
		away = !exact && !neg
	case HalfUp:
		away = half >= 0
	case HalfEven:
		away = half > 0 || half == 0 && q.lo&1 == 1
	}
	if away {
		// A remainder implies d >= 2, so q is at most 2^126 here.
		q.lo++
		if q.lo == 0 {
			q.hi++
		}
	}
	return fromMagnitude(neg, q)
}
