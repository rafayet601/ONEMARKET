package fixedpoint_test

import (
	"encoding/json"
	"errors"
	"strconv"
	"testing"

	fp "onemarket/go/common/fixedpoint"
	"onemarket/go/common/internal/testvec"
)

type vectors struct {
	Currency       []struct{ Text, Error string }
	RoundingErrors []struct {
		N, D        int64
		Mode, Error string
	} `json:"rounding_errors"`
	Label    string
	Notional []struct {
		Price  int64           `json:"price_ticks"`
		Qty    int64           `json:"qty_units"`
		Tick   int64           `json:"tick_value_minor"`
		Wide   json.RawMessage `json:"int128"`
		Narrow json.RawMessage `json:"int64"`
	}
	Rounding []map[string]json.Number
	Decimal  []struct {
		Text     string
		Exponent int `json:"minor_exponent"`
		Minor    json.RawMessage
	}
	Ticks []struct {
		Text     string
		Exponent int             `json:"minor_exponent"`
		Tick     int64           `json:"tick_value_minor"`
		Price    json.RawMessage `json:"price_ticks"`
	}
}

func load(t testing.TB) vectors {
	var v vectors
	testvec.Load(t, "test-vectors/fixed-point.v1.json", &v)
	return v
}

// outcome renders a result the way the vector file does: a bare integer or a
// quoted error code.
func outcome(value string, err error) string {
	var code fp.Error
	if errors.As(err, &code) {
		return `"` + string(code) + `"`
	}
	if err != nil {
		return err.Error()
	}
	return value
}

func currency(t testing.TB, code string) fp.Currency {
	t.Helper()
	c, err := fp.NewCurrency(code)
	if err != nil {
		t.Fatal(err)
	}
	return c
}

func TestNotionalVectors(t *testing.T) {
	ran := 0
	for _, v := range load(t).Notional {
		tick, err := fp.NewTickValue(v.Tick, currency(t, "BDT"))
		if err != nil {
			t.Fatal(err)
		}
		wide, err := fp.Notional(fp.NewPriceTicks(v.Price), fp.NewQtyUnits(v.Qty), tick)
		if got := outcome(wide.Minor().String(), err); got != string(v.Wide) {
			t.Errorf("%+v: int128 %s, want %s", v, got, v.Wide)
		}
		var narrow fp.Money
		if err == nil {
			narrow, err = wide.Narrow()
		}
		if got := outcome(strconv.FormatInt(narrow.Minor(), 10), err); got != string(v.Narrow) {
			t.Errorf("%+v: int64 %s, want %s", v, got, v.Narrow)
		}
		ran++
	}
	testvec.Count(t, "notional", ran, 8)
}

func TestRoundingVectors(t *testing.T) {
	ran := 0
	for _, row := range load(t).Rounding {
		n, err1 := fp.ParseInt128(row["n"].String())
		d, err2 := fp.ParseInt128(row["d"].String())
		if err1 != nil || err2 != nil || len(row) != 8 {
			t.Fatalf("bad row %v", row)
		}
		for name, want := range row {
			if name == "n" || name == "d" {
				continue
			}
			mode, err := fp.ParseMode(name)
			if err != nil {
				t.Fatal(err)
			}
			got, err := fp.DivRound(n, d, mode)
			if err != nil || got.String() != want.String() {
				t.Errorf("%v / %v %s = %v, %v; want %v", n, d, name, got, err, want)
			}
			ran++
		}
	}
	testvec.Count(t, "rounding", ran, 17*6)
}

func TestDecimalVectors(t *testing.T) {
	ran := 0
	for _, v := range load(t).Decimal {
		minor, err := fp.ParseMinor(v.Text, v.Exponent)
		if got := outcome(strconv.FormatInt(minor, 10), err); got != string(v.Minor) {
			t.Errorf("%q: %s, want %s", v.Text, got, v.Minor)
		}
		ran++
	}
	testvec.Count(t, "decimal", ran, 26)
}

func TestTickVectors(t *testing.T) {
	ran := 0
	for _, v := range load(t).Ticks {
		tick, err := fp.NewTickValue(v.Tick, currency(t, "BDT"))
		if err != nil {
			t.Fatal(err)
		}
		price, err := fp.ParsePrice(v.Text, v.Exponent, tick)
		if got := outcome(strconv.FormatInt(price.Int64(), 10), err); got != string(v.Price) {
			t.Errorf("%q at %d: %s, want %s", v.Text, v.Tick, got, v.Price)
		}
		ran++
	}
	testvec.Count(t, "ticks", ran, 5)
}

func TestArgumentVectors(t *testing.T) {
	v := load(t)
	testvec.Count(t, "currencies", len(v.Currency), 9)
	testvec.Count(t, "rounding errors", len(v.RoundingErrors), 4)
	for _, row := range v.Currency {
		_, err := fp.NewCurrency(row.Text)
		if errors.Is(err, fp.ErrArgument) {
			t.Errorf("%q: also reports E_FP_ARGUMENT", row.Text)
		}
		if (err == nil) != (row.Error == "") || err != nil && !errors.Is(err, fp.Error(row.Error)) {
			t.Errorf("%+v: %v", row, err)
		}
	}
	for _, row := range v.RoundingErrors {
		mode, err := fp.ParseMode(row.Mode)
		if err == nil {
			_, err = fp.DivRound(fp.FromInt64(row.N), fp.FromInt64(row.D), mode)
		}
		if !errors.Is(err, fp.Error(row.Error)) {
			t.Errorf("%+v: %v", row, err)
		}
	}
}
