// Package canonjson implements OM-CJSON/1, the canonical encoding of ADR-0002
// section 2. It never uses encoding/json and never converts through floating
// point.
package canonjson

import (
	"slices"
	"strings"

	"onemarket/go/common/fixedpoint"
)

// Error is a stable error code from ADR-0002. Match it with errors.Is.
type Error string

func (e Error) Error() string { return string(e) }

// Codes defined by ADR-0002.
const (
	ErrSyntax     Error = "E_JSON_SYNTAX"
	ErrUTF8       Error = "E_JSON_UTF8"
	ErrSurrogate  Error = "E_JSON_SURROGATE"
	ErrNUL        Error = "E_JSON_NUL"
	ErrKey        Error = "E_JSON_KEY"
	ErrDupKey     Error = "E_JSON_DUP_KEY"
	ErrNull       Error = "E_JSON_NULL"
	ErrNumberForm Error = "E_JSON_NUMBER_FORM"
	ErrRange      Error = "E_JSON_RANGE"
	ErrDepth      Error = "E_JSON_DEPTH"

	// Field errors, ADR-0002 section 1. Packages that check fields wrap them.
	ErrFieldMissing  Error = "E_FIELD_MISSING"
	ErrFieldUnknown  Error = "E_FIELD_UNKNOWN"
	ErrFieldType     Error = "E_FIELD_TYPE"
	ErrFieldFormat   Error = "E_FIELD_FORMAT"
	ErrFieldCalendar Error = "E_FIELD_CALENDAR"
	ErrFieldRange    Error = "E_FIELD_RANGE"
)

// ErrNotCanonical reports valid ingest input that is not in canonical form.
const ErrNotCanonical Error = "E_JSON_NOT_CANONICAL"

// MaxDepth is the deepest allowed nesting. The top-level object is 1, and arrays
// count as well as objects.
const MaxDepth = 32

// Kind is the type of a Value.
type Kind uint8

// Kinds. The zero Value is Invalid and cannot be encoded.
const (
	Invalid Kind = iota
	Object
	Array
	String
	Integer
	Boolean
)

// Value is an immutable JSON value without null or fractional numbers.
type Value struct {
	kind    Kind
	boolean bool
	integer fixedpoint.Int128
	text    string
	items   []Value
	members []Member
}

// Member is one key and value of an object.
type Member struct {
	Key   string
	Value Value
}

// NewObject builds an object from members in any order. Encode reports invalid
// and duplicate keys.
func NewObject(members ...Member) Value {
	return Value{kind: Object, members: sortMembers(slices.Clone(members))}
}

func sortMembers(members []Member) []Member {
	slices.SortStableFunc(members, func(a, b Member) int { return strings.Compare(a.Key, b.Key) })
	return members
}

// NewArray builds an array.
func NewArray(items ...Value) Value { return Value{kind: Array, items: slices.Clone(items)} }

// NewString builds a string. Encode reports text that is not allowed.
func NewString(s string) Value { return Value{kind: String, text: s} }

// NewInt64 builds an integer.
func NewInt64(v int64) Value { return NewInt128(fixedpoint.FromInt64(v)) }

// NewUint64 builds an integer.
func NewUint64(v uint64) Value { return NewInt128(fixedpoint.FromUint64(v)) }

// NewInt128 builds an integer.
func NewInt128(v fixedpoint.Int128) Value { return Value{kind: Integer, integer: v} }

// NewBool builds a boolean.
func NewBool(v bool) Value { return Value{kind: Boolean, boolean: v} }

// Kind returns the type of v.
func (v Value) Kind() Kind { return v.kind }

// Members returns a copy of the members of an object in canonical order.
func (v Value) Members() []Member { return slices.Clone(v.members) }

// Items returns a copy of the elements of an array.
func (v Value) Items() []Value { return slices.Clone(v.items) }

// Get returns the member named key of an object.
func (v Value) Get(key string) (Value, bool) {
	i, ok := slices.BinarySearchFunc(v.members, key, func(m Member, k string) int { return strings.Compare(m.Key, k) })
	if !ok {
		return Value{}, false
	}
	return v.members[i].Value, true
}

// Text returns the content of a string.
func (v Value) Text() (string, bool) { return v.text, v.kind == String }

// Bool returns the content of a boolean.
func (v Value) Bool() (value, ok bool) { return v.boolean, v.kind == Boolean }

// Int128 returns the content of an integer.
func (v Value) Int128() (fixedpoint.Int128, bool) { return v.integer, v.kind == Integer }

// Int64 enforces x-om-type int64. It returns ErrFieldRange if v is not an
// integer in that range.
func (v Value) Int64() (int64, error) {
	if n, err := v.integer.Int64(); v.kind == Integer && err == nil {
		return n, nil
	}
	return 0, ErrFieldRange
}

// Uint64 enforces x-om-type uint64. It returns ErrFieldRange if v is not an
// integer in that range.
func (v Value) Uint64() (uint64, error) {
	if n, err := v.integer.Uint64(); v.kind == Integer && err == nil {
		return n, nil
	}
	return 0, ErrFieldRange
}
