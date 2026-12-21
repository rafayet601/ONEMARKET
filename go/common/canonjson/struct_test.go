package canonjson_test

import (
	"bytes"
	"encoding/json"
	"errors"
	"math"
	"strings"
	"testing"

	cj "onemarket/go/common/canonjson"
	"onemarket/go/internal/reference"
)

type encodedRow struct {
	Count  int      `json:"z"`
	Ready  bool     `json:"a"`
	Amount int64    `json:"aa"`
	Words  []string `json:"a0"`
}

type encodedBatch struct {
	More []encodedRow `json:"rows"`
	ID   string       `json:"id"`
}

func TestStructAppenderParity(t *testing.T) {
	encode := cj.StructAppender[encodedBatch]()
	prefix := []byte("prefix")
	buf := make([]byte, 0, 64)
	for i := range 160 {
		words := []string{"", "বাংলা", "𐅠", "<>&\u2028\u2029", "\b\t\n\r\f\"\\/", string(rune(1 + i)), strings.Repeat("x", i)}
		v := encodedBatch{[]encodedRow{{-i, i%2 == 0, math.MinInt64, words}, {i, false, math.MaxInt64, []string{}}}, words[5]}
		raw, err := reference.Canonical(v)
		if err != nil {
			t.Fatal(err)
		}
		buf, err = encode(append(buf[:0], prefix...), v)
		if err != nil || !bytes.Equal(buf, append(bytes.Clone(prefix), raw...)) {
			t.Fatalf("record %d: %q, %v", i, buf, err)
		}
	}
}

type customJSON struct{}

func TestCanonicalEscapeRuns(t *testing.T) {
	type row struct {
		Name string `json:"name"`
	}
	appendRow := cj.StructAppender[row]()
	var expected bytes.Buffer
	enc := json.NewEncoder(&expected)
	enc.SetEscapeHTML(false)
	// Use a different encoder as the oracle. Exclude NUL and the two Unicode
	// separators for which OM-CJSON/1 has different rules.
	for r := rune(1); r <= 127; r++ {
		for _, n := range []int{0, 1, 31, 64, 255} {
			word := strings.Repeat("x", n) + string(r) + string(r) + "ঢাকা" + string(r)
			expected.Reset()
			if err := enc.Encode(row{word}); err != nil {
				t.Fatal(err)
			}
			got, err := appendRow(nil, row{word})
			if err != nil || !bytes.Equal(got, bytes.TrimSuffix(expected.Bytes(), []byte("\n"))) {
				t.Fatalf("escape %d after %d bytes: %q, %v", r, n, got, err)
			}
		}
	}
	got, err := appendRow(nil, row{"\u2028\n\u2029"})
	if err != nil || string(got) != "{\"name\":\"\u2028\\n\u2029\"}" {
		t.Fatalf("separator encoding: %q, %v", got, err)
	}
}

func (*customJSON) MarshalJSON() ([]byte, error) { return []byte("{}"), nil }

type customText struct{}

func (customText) MarshalText() ([]byte, error) { return []byte("test"), nil }

type recursiveRows []recursiveRows

func rejectStruct[T any](t *testing.T, v T, want error) {
	t.Helper()
	if got, err := cj.StructAppender[T]()(nil, v); !errors.Is(err, want) || got != nil {
		t.Errorf("%T: encoded %q, error %v, expected %v", v, got, err, want)
	}
}

func TestStructAppenderRefusesAmbiguity(t *testing.T) {
	rejectStruct(t, []encodedBatch{}, cj.ErrFieldType)
	rejectStruct(t, encodedBatch{}, cj.ErrNull)
	rejectStruct(t, encodedBatch{More: []encodedRow{{}}}, cj.ErrNull)
	rejectStruct(t, encodedBatch{More: []encodedRow{}, ID: "\x00"}, cj.ErrNUL)
	rejectStruct(t, encodedBatch{More: []encodedRow{}, ID: "\xff"}, cj.ErrUTF8)
	rejectStruct(t, struct{ X string }{}, cj.ErrKey)
	rejectStruct(t, struct {
		X string `json:"name,omitempty"`
	}{}, cj.ErrKey)
	rejectStruct(t, struct{ encodedRow }{}, cj.ErrKey)
	rejectStruct(t, struct {
		X string `json:"not-valid"`
	}{}, cj.ErrKey)
	rejectStruct(t, struct {
		X []byte `json:"x"`
	}{}, cj.ErrFieldType)
	rejectStruct(t, struct {
		X json.Number `json:"x"`
	}{"42"}, cj.ErrFieldType)
	rejectStruct(t, struct {
		X *int `json:"x"`
	}{}, cj.ErrFieldType)
	rejectStruct(t, struct {
		X []customJSON `json:"x"`
	}{}, cj.ErrFieldType)
	rejectStruct(t, struct {
		X customText `json:"x"`
	}{}, cj.ErrFieldType)
	rejectStruct(t, struct {
		X recursiveRows `json:"x"`
	}{}, cj.ErrDepth)
}
