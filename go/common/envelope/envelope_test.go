package envelope_test

import (
	"bytes"
	"cmp"
	"encoding/json"
	"errors"
	"math"
	"slices"
	"strings"
	"testing"
	"time"

	"onemarket/go/common/canonjson"
	"onemarket/go/common/envelope"
	"onemarket/go/common/ids"
	"onemarket/go/common/internal/testvec"
)

type sample struct {
	Error  *string
	File   string
	Expect string
	Layer  *string `json:"rejected_by"`
	Reason string
	SHA256 string
}

func samples(t testing.TB) []sample {
	var m struct {
		Label   string
		Samples []sample
	}
	testvec.Load(t, "samples/manifest.json", &m)
	return m.Samples
}

// These samples break only the payload, which this package does not check.
// schemactl rejects them with the composite schema.
var payloadOnly = map[string]bool{
	"invalid.md-tick-missing-label.json":           true,
	"invalid.md-tick-bad-label.json":               true,
	"invalid.md-tick-missing-instrument_id.json":   true,
	"invalid.md-tick-bad-instrument_id.json":       true,
	"invalid.md-tick-missing-kind.json":            true,
	"invalid.md-tick-bad-kind.json":                true,
	"invalid.md-tick-missing-side.json":            true,
	"invalid.md-tick-bad-side.json":                true,
	"invalid.md-tick-missing-price_ticks.json":     true,
	"invalid.md-tick-bad-price_ticks.json":         true,
	"invalid.md-tick-missing-qty_units.json":       true,
	"invalid.md-tick-bad-qty_units.json":           true,
	"invalid.sim-command-missing-command_id.json":  true,
	"invalid.sim-command-bad-command_id.json":      true,
	"invalid.sim-command-missing-order_id.json":    true,
	"invalid.sim-command-bad-order_id.json":        true,
	"invalid.sim-command-missing-action.json":      true,
	"invalid.sim-command-bad-action.json":          true,
	"invalid.sim-command-missing-price_ticks.json": true,
	"invalid.sim-command-bad-price_ticks.json":     true,
	"invalid.sim-command-missing-qty_units.json":   true,
	"invalid.sim-command-bad-qty_units.json":       true,
	"invalid.sim-outcome-missing-command_id.json":  true,
	"invalid.sim-outcome-bad-command_id.json":      true,
	"invalid.sim-outcome-missing-order_id.json":    true,
	"invalid.sim-outcome-bad-order_id.json":        true,
	"invalid.sim-outcome-missing-status.json":      true,
	"invalid.sim-outcome-bad-status.json":          true,

	"invalid.string-price.json": true, "invalid.zero-quantity.json": true, "invalid.missing-payload-trade-id.json": true,
}

// fieldCode returns the one E_FIELD code that err wraps. None, or more than one,
// fails the test.
func fieldCode(t testing.TB, err error) string {
	t.Helper()
	var found []string
	for _, code := range []string{"E_FIELD_MISSING", "E_FIELD_UNKNOWN", "E_FIELD_TYPE", "E_FIELD_FORMAT", "E_FIELD_CALENDAR", "E_FIELD_RANGE"} {
		if errors.Is(err, canonjson.Error(code)) {
			found = append(found, code)
		}
	}
	if len(found) != 1 || !errors.Is(err, envelope.ErrInvalid) {
		t.Errorf("want ErrInvalid and one field code, got %v from: %v", found, err)
		return ""
	}
	return found[0]
}

// Every defect in every field, beyond the one sample per kind in the manifest.
func TestFieldCodes(t *testing.T) {
	golden, err := canonjson.Parse(testvec.Read(t, "samples/valid.trade-executed.json"))
	if err != nil {
		t.Fatal(err)
	}
	check := func(what, want string, members []canonjson.Member) {
		t.Helper()
		if _, err := envelope.FromValue(canonjson.NewObject(members...)); err == nil {
			t.Errorf("%s: accepted", what)
		} else if got := fieldCode(t, err); got != want {
			t.Errorf("%s: %s, want %s", what, got, want)
		}
	}
	fields := golden.Members()
	for i, f := range fields {
		without := append(slices.Clone(fields[:i]), fields[i+1:]...)
		check("without "+f.Key, "E_FIELD_MISSING", without)
		check("renamed "+f.Key, "E_FIELD_UNKNOWN", append(slices.Clone(without), canonjson.Member{Key: f.Key + "x", Value: f.Value}))
		wrong := []canonjson.Value{canonjson.NewInt64(1), canonjson.NewBool(true), canonjson.NewArray()}
		if f.Key == "source_seq" {
			wrong[0] = canonjson.NewString("1")
		}
		for _, v := range wrong {
			check("mistyped "+f.Key, "E_FIELD_TYPE", append(slices.Clone(without), canonjson.Member{Key: f.Key, Value: v}))
		}
		if f.Key != "source_seq" && f.Key != "payload" {
			check("malformed "+f.Key, "E_FIELD_FORMAT", append(slices.Clone(without), canonjson.Member{Key: f.Key, Value: canonjson.NewString("?")}))
		}
	}
	testvec.Count(t, "fields", len(fields), 9)
	check("extra", "E_FIELD_UNKNOWN", append(slices.Clone(fields), canonjson.Member{Key: "extra", Value: canonjson.NewInt64(1)}))
}

func TestSamples(t *testing.T) {
	ran, coded := map[string]int{}, 0
	for _, s := range samples(t) {
		layer := "none"
		if s.Layer != nil {
			layer = *s.Layer
		}
		ran[layer]++
		raw := testvec.Read(t, "samples/"+s.File)
		v, err := canonjson.Parse(raw)
		if (err != nil) != (layer == "lexical") {
			t.Errorf("%s: lexical layer: %v", s.File, err)
		}
		if err != nil {
			continue
		}
		e, err := envelope.FromValue(v)
		if accept := layer == "none" || payloadOnly[s.File]; accept != (err == nil) {
			t.Errorf("%s: %v", s.File, err)
		}
		// Payload defects are outside this package, so their codes are too.
		if err != nil && s.Error != nil {
			if got := fieldCode(t, err); got != *s.Error {
				t.Errorf("%s: %s, want %s", s.File, got, *s.Error)
			}
			coded++
		}
		if semantic := envelope.CheckSemantics(v); layer == "semantic" && semantic == nil || layer == "none" && semantic != nil {
			t.Errorf("%s: semantic layer: %v", s.File, semantic)
		}
		if err != nil {
			t.Logf("%s: %v", s.File, err)
			continue
		}
		want, err1 := canonjson.Encode(v)
		got, err2 := e.Encode()
		if err1 != nil || err2 != nil || !bytes.Equal(got, want) {
			t.Errorf("%s: %s, %v, %v; want %s", s.File, got, err1, err2, want)
		}
	}
	testvec.Count(t, "field codes", coded, 15)
	testvec.Count(t, "valid", ran["none"], 6)
	testvec.Count(t, "lexical", ran["lexical"], 5)
	testvec.Count(t, "schema", ran["schema"], 41)
	testvec.Count(t, "semantic", ran["semantic"], 5)
}

// The two readable forms of one envelope and its derived identifier agree.
func TestGoldenSample(t *testing.T) {
	v, err := canonjson.Parse(testvec.Read(t, "samples/valid.trade-executed.json"))
	if err != nil {
		t.Fatal(err)
	}
	got, err := canonjson.Encode(v)
	if want := testvec.Read(t, "samples/valid.trade-executed.canonical.json"); err != nil || !bytes.Equal(got, want) {
		t.Errorf("%s, %v; want %s", got, err, want)
	}
	e, err := envelope.FromValue(v)
	if err != nil {
		t.Fatal(err)
	}
	if derived, err := e.WithEventID(ids.NewKey(testvec.Seed)); err != nil || derived.EventID != e.EventID {
		t.Errorf("derived event_id %v, %v; want %v", derived.EventID, err, e.EventID)
	}
}

// The IDs inside the journal vector must follow from ADR-0002 section 5.
func TestJournalVectorIDs(t *testing.T) {
	var v struct {
		Records []struct {
			Payload string
		}
	}
	if err := json.Unmarshal(testvec.Read(t, "test-vectors/journal.v1.json"), &v); err != nil {
		t.Fatal(err)
	}
	key := ids.NewKey(testvec.Seed)
	var root ids.UUID
	ran := 0
	for i, r := range v.Records {
		if i == 0 {
			continue // run configuration, not an envelope
		}
		value, err := canonjson.ParseCanonical([]byte(r.Payload))
		if err != nil {
			t.Fatal(err)
		}
		e, err := envelope.FromValue(value)
		if err != nil {
			t.Fatal(err)
		}
		if i == 1 {
			if root, err = key.Derive(ids.DomainCorrelation, e.Source, e.SourceSeq, e.OccurredAtNS); err != nil {
				t.Fatal(err)
			}
		}
		derived, err := e.WithEventID(key)
		if err != nil || derived.EventID != e.EventID || e.CorrelationID != root {
			t.Errorf("record %d: event_id %v, correlation_id %v; derived %v, %v, %v", i+1, e.EventID, e.CorrelationID, derived.EventID, root, err)
		}
		ran++
	}
	testvec.Count(t, "journal envelopes", ran, 2)
}

func TestValidate(t *testing.T) {
	v, err := canonjson.Parse(testvec.Read(t, "samples/valid.trade-executed.json"))
	if err != nil {
		t.Fatal(err)
	}
	good, err := envelope.FromValue(v)
	if err != nil {
		t.Fatal(err)
	}
	codes := map[string]string{"source_seq": "E_FIELD_RANGE", "occurred_at": "E_FIELD_RANGE",
		"business_date": "E_FIELD_CALENDAR", "payload": "E_FIELD_TYPE"}
	for name, breakIt := range map[string]func(*envelope.Envelope){
		"schema":         func(e *envelope.Envelope) { e.Schema = "onemarket.trade.executed" },
		"long schema":    func(e *envelope.Envelope) { e.Schema = "onemarket.a." + strings.Repeat("b", 128) + ".v1" },
		"event_id":       func(e *envelope.Envelope) { e.EventID = ids.UUID{} },
		"correlation_id": func(e *envelope.Envelope) { e.CorrelationID = ids.UUID{} },
		"source":         func(e *envelope.Envelope) { e.Source = "Exchange" },
		"source_seq":     func(e *envelope.Envelope) { e.SourceSeq = 0 },
		"business_date":  func(e *envelope.Envelope) { e.BusinessDate = "2027-02-29" },
		"occurred_at":    func(e *envelope.Envelope) { e.OccurredAtNS = -1 },
		"rule_set_id":    func(e *envelope.Envelope) { e.RuleSetID = "" },
		"payload":        func(e *envelope.Envelope) { e.Payload = canonjson.NewArray() },
	} {
		e := good
		breakIt(&e)
		if got, want := fieldCode(t, e.Validate()), cmp.Or(codes[name], "E_FIELD_FORMAT"); got != want {
			t.Errorf("%s: %s, want %s", name, got, want)
		}
		if _, err := e.Encode(); !errors.Is(err, envelope.ErrInvalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
}

// validEnvelope returns the golden sample.
func validEnvelope(t testing.TB) envelope.Envelope {
	t.Helper()
	v, err := canonjson.Parse(testvec.Read(t, "samples/valid.trade-executed.json"))
	if err != nil {
		t.Fatal(err)
	}
	e, err := envelope.FromValue(v)
	if err != nil {
		t.Fatal(err)
	}
	return e
}

// The decode limit has vectors. This is the encode side, at the limit and one byte
// over it.
func TestEncodeRefusesAnEnvelopeOverTheLimit(t *testing.T) {
	const limit = 65536 // ADR-0002 section 1, not envelope.MaxBytes
	e := validEnvelope(t)
	fill := func(n int) {
		e.Payload = canonjson.NewObject(canonjson.Member{Key: "note", Value: canonjson.NewString(strings.Repeat("x", n))})
	}
	fill(0)
	empty, err := e.Encode()
	if err != nil {
		t.Fatal(err)
	}
	fill(limit - len(empty))
	raw, err := e.Encode()
	if err != nil || len(raw) != limit {
		t.Fatalf("at the limit: %d bytes, %v", len(raw), err)
	}
	if _, err := envelope.DecodeBytes(raw, true); err != nil {
		t.Errorf("the reader refuses an envelope at the limit: %v", err)
	}
	fill(limit - len(empty) + 1)
	if raw, err := e.Encode(); !errors.Is(err, envelope.ErrSize) || raw != nil {
		t.Errorf("one byte over: %d bytes, %v", len(raw), err)
	}
}

// Validate itself must refuse a time before 1970, not leave it to FormatTime: a
// caller may validate without encoding.
func TestValidateRefusesNegativeTime(t *testing.T) {
	e := validEnvelope(t)
	for _, tt := range []struct {
		ns int64
		ok bool
	}{{math.MinInt64, false}, {-1, false}, {0, true}, {math.MaxInt64, true}} {
		e.OccurredAtNS = tt.ns
		err := e.Validate()
		if tt.ok && err != nil || !tt.ok && (!errors.Is(err, envelope.ErrInvalid) || !errors.Is(err, canonjson.ErrFieldRange)) {
			t.Errorf("Validate at %d ns: %v", tt.ns, err)
		}
	}
	if _, err := envelope.FormatTime(-1); !errors.Is(err, canonjson.ErrFieldRange) {
		t.Errorf("FormatTime(-1): %v", err)
	}
}

func TestTime(t *testing.T) {
	for _, tt := range []struct {
		text string
		ns   int64
		ok   bool
	}{
		{"1970-01-01T00:00:00.000000000Z", 0, true},
		{"2026-12-12T04:00:00.123456789Z", 1797048000123456789, true},
		{"2262-04-11T23:47:16.854775807Z", math.MaxInt64, true},
		{"2262-04-11T23:47:16.854775808Z", 0, false},
		{"9999-12-31T23:59:59.999999999Z", 0, false},
		{"1969-12-31T23:59:59.999999999Z", 0, false},
		{"2027-02-29T00:00:00.000000000Z", 0, false},
		{"2026-12-31T23:59:60.000000000Z", 0, false},
		{"2026-12-12T24:00:00.000000000Z", 0, false},
		{"2026-12-12T04:00:00,123456789Z", 0, false},
		{"2026-12-12T04:00:00.123456789z", 0, false},
		{"2026-12-12 04:00:00.123456789Z", 0, false},
		{"2026-12-12T04:00:00.123456789Z\n", 0, false},
	} {
		ns, err := envelope.ParseTime(tt.text)
		if ns != tt.ns || (err == nil) != tt.ok {
			t.Errorf("ParseTime(%q) = %d, %v", tt.text, ns, err)
		}
		if tt.ok {
			if text, err := envelope.FormatTime(tt.ns); text != tt.text || err != nil {
				t.Errorf("FormatTime(%d) = %q, %v", tt.ns, text, err)
			}
		}
	}
	if _, err := envelope.FormatTime(-1); !errors.Is(err, envelope.ErrInvalid) {
		t.Errorf("FormatTime(-1): %v", err)
	}
}

// daysInMonth is an oracle that shares nothing with the package time.
func daysInMonth(year, month int) int {
	switch month {
	case 2:
		if year%4 == 0 && (year%100 != 0 || year%400 == 0) {
			return 29
		}
		return 28
	case 4, 6, 9, 11:
		return 30
	}
	return 31
}

func TestPropertyTimeMatchesADayCount(t *testing.T) {
	const day = int64(24 * time.Hour)
	r := testvec.Rand(t, "time")
	start := int64(0)
	days := 0
	for year := 1970; year < 2262; year++ {
		for month := 1; month <= 12; month++ {
			for d := 1; d <= 31; d++ {
				digits := []byte{byte(year / 1000), byte(year / 100 % 10), byte(year / 10 % 10), byte(year % 10), 0,
					byte(month / 10), byte(month % 10), 0, byte(d / 10), byte(d % 10)}
				for i := range digits {
					digits[i] += '0'
				}
				digits[4], digits[7] = '-', '-'
				date := string(digits)
				exists := d <= daysInMonth(year, month)
				if (envelope.CheckDate(date) == nil) != exists {
					t.Fatalf("CheckDate(%s), exists %v", date, exists)
				}
				if !exists {
					continue
				}
				offset, _ := r.Range(0, day-1)
				text, err := envelope.FormatTime(start + offset)
				if err != nil || !strings.HasPrefix(text, date+"T") {
					t.Fatalf("FormatTime(%d) = %s, %v; want %s", start+offset, text, err, date)
				}
				if back, err := envelope.ParseTime(text); err != nil || back != start+offset {
					t.Fatalf("ParseTime(%s) = %d, %v", text, back, err)
				}
				start += day
				days++
			}
		}
	}
	// 292 years of 365 days and 71 leap days: 73 multiples of 4, less 2100 and 2200.
	if days != 292*365+71 {
		t.Fatalf("covered %d days", days)
	}
}

func FuzzFromValue(f *testing.F) {
	for _, s := range samples(f) {
		f.Add(testvec.Read(f, "samples/"+s.File))
	}
	f.Fuzz(func(t *testing.T, in []byte) {
		v, err := canonjson.Parse(in)
		if err != nil {
			return
		}
		e, err := envelope.FromValue(v)
		if err != nil {
			return
		}
		want, err1 := canonjson.Encode(v)
		got, err2 := e.Encode()
		if err1 != nil || err2 != nil || !bytes.Equal(got, want) {
			t.Fatalf("%q re-encodes to %q, %v, %v", want, got, err1, err2)
		}
		if err := envelope.CheckSemantics(v); err != nil {
			t.Fatalf("accepted %q, but: %v", want, err)
		}
	})
}

func TestEnvelopeFields(t *testing.T) {
	var v struct {
		Label string
		Times []struct {
			Text, Error string
			NS          int64
		} `json:"occurred_at"`
		Dates []struct{ Text, Error string } `json:"business_date"`
		Sizes []struct {
			Prefix, Fill, Suffix, Error string
			Count                       int `json:"fill_count"`
			Bytes                       int
		} `json:"envelope_size"`
	}
	testvec.Load(t, "test-vectors/envelope-fields.v1.json", &v)
	testvec.Count(t, "dates", len(v.Dates), 15)
	testvec.Count(t, "times", len(v.Times), 18)
	testvec.Count(t, "sizes", len(v.Sizes), 2)
	check := func(name, code string, err error) {
		t.Helper()
		if (code == "") != (err == nil) || err != nil && !errors.Is(err, canonjson.Error(code)) {
			t.Errorf("%q: got %v want %q", name, err, code)
		}
	}
	for _, d := range v.Dates {
		check(d.Text, d.Error, envelope.CheckDate(d.Text))
	}
	for _, d := range v.Times {
		ns, err := envelope.ParseTime(d.Text)
		check(d.Text, d.Error, err)
		if ns != d.NS {
			t.Error(d.Text, ns)
		}
	}
	for _, s := range v.Sizes {
		raw := []byte(s.Prefix + strings.Repeat(s.Fill, s.Count) + s.Suffix)
		if len(raw) != s.Bytes {
			t.Fatal("bad size vector")
		}
		for _, strict := range []bool{true, false} {
			_, err := envelope.DecodeBytes(raw, strict)
			check("size", s.Error, err)
		}
	}
}
