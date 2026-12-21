package canonjson

import (
	"encoding"
	"fmt"
	"reflect"
	"slices"
	"strconv"
	"strings"
)

// StructAppender compiles an encoder for closed, internal records. It is
// safe to share the returned function, but callers own their destination
// slices. Only exported fields with explicit, unique, option-free json tags,
// nested structs, non-nil slices, and plain string, bool, int and int64 are allowed.
// Schema errors are returned even for fields inside empty arrays. Never
// substitute this for parsing and verifying a received document.
func StructAppender[T any]() func([]byte, T) ([]byte, error) {
	t := reflect.TypeFor[T]()
	if t.Kind() != reflect.Struct {
		return func([]byte, T) ([]byte, error) { return nil, ErrFieldType }
	}
	encode, err := compileField(t, 1)
	return func(dst []byte, record T) ([]byte, error) {
		if err != nil {
			return nil, err
		}
		return encode(dst, reflect.ValueOf(record))
	}
}

type appendField func([]byte, reflect.Value) ([]byte, error)

type taggedField struct {
	key    string
	index  int
	append appendField
}

type jsonMarshaler interface {
	MarshalJSON() ([]byte, error)
}

func compileField(t reflect.Type, depth int) (appendField, error) {
	// A named primitive can have special wire semantics (e.g. json.Number).
	if t.Kind() != reflect.Struct && t.Kind() != reflect.Slice && t.PkgPath() != "" {
		return nil, fmt.Errorf("%w: defined scalar %s", ErrFieldType, t)
	}
	if (t.Kind() == reflect.Struct || t.Kind() == reflect.Slice) && depth > MaxDepth {
		return nil, ErrDepth
	}
	// Check pointer receivers too. Whether a field is addressable must
	// never change the bytes used for a receipt hash.
	ptr := reflect.PointerTo(t)
	if ptr.Implements(reflect.TypeFor[jsonMarshaler]()) || ptr.Implements(reflect.TypeFor[encoding.TextMarshaler]()) {
		return nil, fmt.Errorf("%w: custom marshaler %s", ErrFieldType, t)
	}
	switch t.Kind() {
	case reflect.Int, reflect.Int64:
		return func(dst []byte, v reflect.Value) ([]byte, error) {
			return strconv.AppendInt(dst, v.Int(), 10), nil
		}, nil
	case reflect.Bool:
		return func(dst []byte, v reflect.Value) ([]byte, error) {
			return strconv.AppendBool(dst, v.Bool()), nil
		}, nil
	case reflect.String:
		return func(dst []byte, v reflect.Value) ([]byte, error) {
			return appendString(dst, v.String())
		}, nil
	case reflect.Slice:
		item, err := compileField(t.Elem(), depth+1)
		if err != nil {
			return nil, err
		}
		return func(dst []byte, v reflect.Value) ([]byte, error) {
			if v.IsNil() {
				return nil, ErrNull
			}
			dst = append(dst, '[')
			for i := range v.Len() {
				if i > 0 {
					dst = append(dst, ',')
				}
				next, err := item(dst, v.Index(i))
				if err != nil {
					return nil, err
				}
				dst = next
			}
			return append(dst, ']'), nil
		}, nil
	case reflect.Struct:
		fields := make([]taggedField, t.NumField())
		for i := range fields {
			field := t.Field(i)
			name := field.Tag.Get("json")
			if !field.IsExported() || field.Anonymous || !validKey(name) {
				return nil, fmt.Errorf("%w: %s.%s", ErrKey, t, field.Name)
			}
			encoder, err := compileField(field.Type, depth+1)
			if err != nil {
				return nil, err
			}
			fields[i] = taggedField{name, i, encoder}
		}
		slices.SortFunc(fields, func(a, b taggedField) int { return strings.Compare(a.key, b.key) })
		for i := 1; i < len(fields); i++ {
			if fields[i].key == fields[i-1].key {
				return nil, fmt.Errorf("%w: %q", ErrDupKey, fields[i].key)
			}
		}
		return func(dst []byte, v reflect.Value) ([]byte, error) {
			dst = append(dst, '{')
			for i, field := range fields {
				if i > 0 {
					dst = append(dst, ',')
				}
				dst = append(dst, '"')
				dst = append(dst, field.key...)
				dst = append(dst, '"', ':')
				next, err := field.append(dst, v.Field(field.index))
				if err != nil {
					return nil, err
				}
				dst = next
			}
			return append(dst, '}'), nil
		}, nil
	default:
		return nil, fmt.Errorf("%w: %s", ErrFieldType, t)
	}
}
