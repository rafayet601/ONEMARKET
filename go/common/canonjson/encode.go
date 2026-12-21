package canonjson

import (
	"fmt"
	"unicode/utf8"
)

// Encode returns the canonical bytes of v, which must be an object.
func Encode(v Value) ([]byte, error) {
	if v.kind != Object {
		return nil, fmt.Errorf("%w: top level is not an object", ErrSyntax)
	}
	return appendValue(nil, v, 1)
}

// appendValue encodes v, whose nesting depth would be depth if it is a container.
func appendValue(out []byte, v Value, depth int) ([]byte, error) {
	var err error
	if (v.kind == Object || v.kind == Array) && depth > MaxDepth {
		return nil, ErrDepth
	}
	switch v.kind {
	case Object:
		out = append(out, '{')
		for i, m := range v.members {
			if !validKey(m.Key) {
				return nil, fmt.Errorf("%w: %q", ErrKey, m.Key)
			}
			if i > 0 {
				if v.members[i-1].Key == m.Key {
					return nil, fmt.Errorf("%w: %q", ErrDupKey, m.Key)
				}
				out = append(out, ',')
			}
			out = append(out, '"')
			out = append(out, m.Key...)
			out = append(out, '"', ':')
			if out, err = appendValue(out, m.Value, depth+1); err != nil {
				return nil, err
			}
		}
		return append(out, '}'), nil
	case Array:
		out = append(out, '[')
		for i, item := range v.items {
			if i > 0 {
				out = append(out, ',')
			}
			if out, err = appendValue(out, item, depth+1); err != nil {
				return nil, err
			}
		}
		return append(out, ']'), nil
	case String:
		return appendString(out, v.text)
	case Integer:
		return append(out, v.integer.String()...), nil
	case Boolean:
		if v.boolean {
			return append(out, "true"...), nil
		}
		return append(out, "false"...), nil
	default:
		return nil, fmt.Errorf("%w: unset value", ErrNull)
	}
}

func appendString(out []byte, s string) ([]byte, error) {
	if !utf8.ValidString(s) {
		return nil, ErrUTF8
	}
	const hex = "0123456789abcdef"
	out = append(out, '"')
	// Most names, IDs and timestamps need no escaping. Copy each run of
	// ordinary UTF-8 bytes together without changing the canonical escapes.
	start := 0
	for i := 0; i < len(s); i++ {
		c := s[i]
		if c >= 0x20 && c != '"' && c != '\\' {
			continue
		}
		out = append(out, s[start:i]...)
		start = i + 1
		switch c {
		case 0:
			return nil, ErrNUL
		case '"', '\\':
			out = append(out, '\\', c)
		case '\b':
			out = append(out, '\\', 'b')
		case '\t':
			out = append(out, '\\', 't')
		case '\n':
			out = append(out, '\\', 'n')
		case '\f':
			out = append(out, '\\', 'f')
		case '\r':
			out = append(out, '\\', 'r')
		default:
			out = append(out, '\\', 'u', '0', '0', hex[c>>4], hex[c&0xf])
		}
	}
	out = append(out, s[start:]...)
	return append(out, '"'), nil
}

// validKey matches ^[a-z][a-z0-9_]{0,63}$.
func validKey(key string) bool {
	if key == "" || len(key) > 64 || key[0] < 'a' || key[0] > 'z' {
		return false
	}
	for i := 1; i < len(key); i++ {
		c := key[i]
		if (c < 'a' || c > 'z') && (c < '0' || c > '9') && c != '_' {
			return false
		}
	}
	return true
}
