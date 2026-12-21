// Package envelope builds, encodes and checks the event envelope of ADR-0002
// section 1. It does not validate payloads; the composite schema named by the
// schema field does that.
package envelope

import (
	"errors"
	"fmt"
	"math"
	"regexp"
	"strings"
	"time"

	"onemarket/go/common/canonjson"
	"onemarket/go/common/ids"
)

// ErrInvalid reports an envelope that breaks a schema or semantic rule. Every such
// error also wraps exactly one E_FIELD code of ADR-0002 section 1.
var ErrInvalid = errors.New("envelope: invalid")

const (
	MaxBytes                    = 65536
	ErrSize     canonjson.Error = "E_JSON_SIZE"
	ErrFormat                   = canonjson.ErrFieldFormat
	ErrCalendar                 = canonjson.ErrFieldCalendar
	dateLayout                  = "2006-01-02"
	timeLayout                  = "2006-01-02T15:04:05.000000000Z"
)

var (
	schemaPattern  = regexp.MustCompile(`^onemarket\.[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\.v[1-9][0-9]*$`)
	ruleSetPattern = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)
	datePattern    = regexp.MustCompile(`^[0-9]{4}-[0-9]{2}-[0-9]{2}$`)
	timePattern    = regexp.MustCompile(`^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{9}Z$`)
)

// Envelope is the producer profile: exactly nine fields, all required.
type Envelope struct {
	Schema        string
	EventID       ids.UUID
	Source        string
	SourceSeq     uint64
	BusinessDate  string
	OccurredAtNS  int64
	RuleSetID     string
	CorrelationID ids.UUID
	Payload       canonjson.Value
}

// WithEventID returns e with the event_id that ADR-0002 section 5 derives from
// its source, source_seq and occurred_at.
func (e Envelope) WithEventID(key ids.Key) (Envelope, error) {
	id, err := key.Derive(ids.DomainEvent, e.Source, e.SourceSeq, e.OccurredAtNS)
	if err != nil {
		return Envelope{}, err
	}
	e.EventID = id
	return e, nil
}

// Validate checks every envelope field. It does not look inside the payload.
func (e Envelope) Validate() error {
	switch {
	case len(e.Schema) > 128 || !schemaPattern.MatchString(e.Schema):
		return fmt.Errorf("%w: schema %q: %w", ErrInvalid, e.Schema, ErrFormat)
	case !ids.ValidSource(e.Source):
		return fmt.Errorf("%w: source %q: %w", ErrInvalid, e.Source, ErrFormat)
	case e.SourceSeq == 0:
		return fmt.Errorf("%w: source_seq starts at 1: %w", ErrInvalid, canonjson.ErrFieldRange)
	case e.OccurredAtNS < 0:
		return fmt.Errorf("%w: occurred_at is before 1970: %w", ErrInvalid, canonjson.ErrFieldRange)
	case !ruleSetPattern.MatchString(e.RuleSetID):
		return fmt.Errorf("%w: rule_set_id %q: %w", ErrInvalid, e.RuleSetID, ErrFormat)
	case e.Payload.Kind() != canonjson.Object:
		return fmt.Errorf("%w: payload is not an object: %w", ErrInvalid, canonjson.ErrFieldType)
	}
	if _, err := ids.Parse(e.EventID.String()); err != nil {
		return fmt.Errorf("%w: event_id: %w", ErrInvalid, err)
	}
	if _, err := ids.Parse(e.CorrelationID.String()); err != nil {
		return fmt.Errorf("%w: correlation_id: %w", ErrInvalid, err)
	}
	return CheckDate(e.BusinessDate)
}

// Encode validates e and returns its canonical bytes.
func (e Envelope) Encode() ([]byte, error) {
	if err := e.Validate(); err != nil {
		return nil, err
	}
	occurredAt, err := FormatTime(e.OccurredAtNS)
	if err != nil {
		return nil, err
	}
	raw, err := canonjson.Encode(canonjson.NewObject(
		canonjson.Member{Key: "schema", Value: canonjson.NewString(e.Schema)},
		canonjson.Member{Key: "event_id", Value: canonjson.NewString(e.EventID.String())},
		canonjson.Member{Key: "source", Value: canonjson.NewString(e.Source)},
		canonjson.Member{Key: "source_seq", Value: canonjson.NewUint64(e.SourceSeq)},
		canonjson.Member{Key: "business_date", Value: canonjson.NewString(e.BusinessDate)},
		canonjson.Member{Key: "occurred_at", Value: canonjson.NewString(occurredAt)},
		canonjson.Member{Key: "rule_set_id", Value: canonjson.NewString(e.RuleSetID)},
		canonjson.Member{Key: "correlation_id", Value: canonjson.NewString(e.CorrelationID.String())},
		canonjson.Member{Key: "payload", Value: e.Payload},
	))
	if len(raw) > MaxBytes {
		return nil, ErrSize
	}
	return raw, err
}

// DecodeBytes enforces the envelope budget before parsing untrusted input.
func DecodeBytes(raw []byte, canonical bool) (canonjson.Value, error) {
	if len(raw) > MaxBytes {
		return canonjson.Value{}, ErrSize
	}
	if canonical {
		return canonjson.ParseCanonical(raw)
	}
	return canonjson.Parse(raw)
}

// FromValue reads the producer profile. An unknown field is an error, so a
// consumer that must tolerate newer producers needs its own reader.
func FromValue(v canonjson.Value) (Envelope, error) {
	var e Envelope
	var occurredAt, eventID, correlationID string
	texts := map[string]*string{
		"schema": &e.Schema, "source": &e.Source, "business_date": &e.BusinessDate, "occurred_at": &occurredAt,
		"rule_set_id": &e.RuleSetID, "event_id": &eventID, "correlation_id": &correlationID,
	}
	members := v.Members()
	for _, m := range members {
		var err error
		switch target, isText := texts[m.Key]; {
		case isText:
			var ok bool
			if *target, ok = m.Value.Text(); !ok {
				return Envelope{}, fmt.Errorf("%w: %s is not a string: %w", ErrInvalid, m.Key, canonjson.ErrFieldType)
			}
		case m.Key == "source_seq":
			if m.Value.Kind() != canonjson.Integer {
				return Envelope{}, fmt.Errorf("%w: source_seq is not an integer: %w", ErrInvalid, canonjson.ErrFieldType)
			}
			if e.SourceSeq, err = m.Value.Uint64(); err != nil {
				return Envelope{}, fmt.Errorf("%w: source_seq: %w", ErrInvalid, err)
			}
		case m.Key == "payload":
			e.Payload = m.Value
		default:
			return Envelope{}, fmt.Errorf("%w: unknown field %s: %w", ErrInvalid, m.Key, canonjson.ErrFieldUnknown)
		}
	}
	// Keys are unique and known by now, so the count proves none is missing.
	if len(members) != len(texts)+2 {
		return Envelope{}, fmt.Errorf("%w: %d of %d fields present: %w", ErrInvalid, len(members), len(texts)+2, canonjson.ErrFieldMissing)
	}
	var err error
	if e.OccurredAtNS, err = ParseTime(occurredAt); err != nil {
		return Envelope{}, err
	}
	if e.EventID, err = ids.Parse(eventID); err != nil {
		return Envelope{}, fmt.Errorf("%w: event_id: %w", ErrInvalid, err)
	}
	if e.CorrelationID, err = ids.Parse(correlationID); err != nil {
		return Envelope{}, fmt.Errorf("%w: correlation_id: %w", ErrInvalid, err)
	}
	return e, e.Validate()
}

// CheckSemantics is the third validation layer for a value that already passed
// its schema: integer range, an existing business date and a representable time.
func CheckSemantics(v canonjson.Value) error {
	seq, _ := v.Get("source_seq")
	if _, err := seq.Uint64(); err != nil {
		return fmt.Errorf("%w: source_seq: %w", ErrInvalid, err)
	}
	date, _ := v.Get("business_date")
	text, _ := date.Text()
	if err := CheckDate(text); err != nil {
		return err
	}
	at, _ := v.Get("occurred_at")
	text, _ = at.Text()
	_, err := ParseTime(text)
	return err
}

// CheckDate requires YYYY-MM-DD and a day that exists in the proleptic Gregorian
// calendar.
func CheckDate(s string) error {
	if !datePattern.MatchString(s) || s[5:7] < "01" || s[5:7] > "12" || s[8:] < "01" || s[8:] > "31" {
		return fmt.Errorf("%w: date %q: %w", ErrInvalid, s, ErrFormat)
	}
	if !strings.HasPrefix(s, "0000-") {
		if _, err := time.Parse(dateLayout, s); err == nil {
			return nil
		}
	}
	return fmt.Errorf("%w: date %q: %w", ErrInvalid, s, ErrCalendar)
}

// FormatTime writes nanoseconds since 1970 in the occurred_at form. The package
// time works in integers here and reads no clock.
func FormatTime(ns int64) (string, error) {
	if ns < 0 {
		return "", fmt.Errorf("%w: time %d is before 1970: %w", ErrInvalid, ns, canonjson.ErrFieldRange)
	}
	return time.Unix(0, ns).UTC().Format(timeLayout), nil
}

// ParseTime reads the occurred_at form. It rejects second 60, dates that do not
// exist, and times outside [1970, 2^63 - 1 ns].
func ParseTime(s string) (int64, error) {
	bad := fmt.Errorf("%w: time %q: %w", ErrInvalid, s, ErrFormat)
	if !timePattern.MatchString(s) || s[11:13] > "23" || s[14:16] > "59" || s[17:19] > "59" {
		return 0, bad
	}
	if err := CheckDate(s[:10]); err != nil {
		return 0, err
	}
	t, err := time.Parse(strings.TrimSuffix(timeLayout, "Z"), strings.TrimSuffix(s, "Z"))
	if err != nil {
		return 0, bad
	}
	sec, nsec := t.Unix(), int64(t.Nanosecond())
	if sec < 0 || sec > math.MaxInt64/1_000_000_000 || sec == math.MaxInt64/1_000_000_000 && nsec > math.MaxInt64%1_000_000_000 {
		return 0, fmt.Errorf("%w: time %q: %w", ErrInvalid, s, canonjson.ErrFieldRange)
	}
	return sec*1_000_000_000 + nsec, nil
}
