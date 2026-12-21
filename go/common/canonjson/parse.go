package canonjson

import (
	"bytes"
	"errors"
	"fmt"
	"unicode/utf8"

	"onemarket/go/common/fixedpoint"
)

// Parse reads one object in ingest mode: whitespace, key order and escape
// spelling are free, and every other rule of OM-CJSON/1 is enforced.
func Parse(in []byte) (Value, error) {
	p := parser{in: in}
	p.space()
	if p.peek() != '{' {
		return Value{}, p.fail(ErrSyntax)
	}
	v, err := p.value(1)
	if err != nil {
		return Value{}, err
	}
	p.space()
	if p.pos != len(p.in) {
		return Value{}, p.fail(ErrSyntax)
	}
	return v, nil
}

// ParseCanonical additionally requires in to be the canonical encoding of its
// value. Journals, rule packs and snapshots are read with it.
func ParseCanonical(in []byte) (Value, error) {
	v, err := Parse(in)
	if err != nil {
		return Value{}, err
	}
	out, err := Encode(v)
	if err != nil {
		return Value{}, err
	}
	if !bytes.Equal(in, out) {
		return Value{}, ErrNotCanonical
	}
	return v, nil
}

type parser struct {
	in  []byte
	pos int
}

func (p *parser) fail(code Error) error { return fmt.Errorf("%w at byte %d", code, p.pos) }

// peek returns 0 at the end of input. A literal 0 byte is never valid, so callers
// need not tell the two apart outside strings.
func (p *parser) peek() byte {
	if p.pos < len(p.in) {
		return p.in[p.pos]
	}
	return 0
}

func (p *parser) space() {
	for p.pos < len(p.in) {
		switch p.in[p.pos] {
		case ' ', '\t', '\n', '\r':
			p.pos++
		default:
			return
		}
	}
}

// take consumes c if it is next.
func (p *parser) take(c byte) bool {
	if p.peek() != c {
		return false
	}
	p.pos++
	return true
}

func (p *parser) literal(word string) bool {
	if !bytes.HasPrefix(p.in[p.pos:], []byte(word)) {
		return false
	}
	p.pos += len(word)
	return true
}

func (p *parser) value(depth int) (Value, error) {
	switch c := p.peek(); {
	case c == '{' || c == '[':
		if depth > MaxDepth {
			return Value{}, p.fail(ErrDepth)
		}
		p.pos++
		if c == '{' {
			return p.object(depth)
		}
		return p.array(depth)
	case c == '"':
		s, err := p.text()
		return NewString(s), err
	case c == '-' || c >= '0' && c <= '9':
		return p.integer()
	case p.literal("true"):
		return NewBool(true), nil
	case p.literal("false"):
		return NewBool(false), nil
	case p.literal("null"):
		return Value{}, p.fail(ErrNull)
	default:
		return Value{}, p.fail(ErrSyntax)
	}
}

func (p *parser) object(depth int) (Value, error) {
	var members []Member
	p.space()
	if p.take('}') {
		return Value{kind: Object}, nil
	}
	for {
		p.space()
		if p.peek() != '"' {
			return Value{}, p.fail(ErrSyntax)
		}
		key, err := p.text()
		if err != nil {
			return Value{}, err
		}
		if !validKey(key) {
			return Value{}, p.fail(ErrKey)
		}
		p.space()
		if !p.take(':') {
			return Value{}, p.fail(ErrSyntax)
		}
		p.space()
		v, err := p.value(depth + 1)
		if err != nil {
			return Value{}, err
		}
		members = append(members, Member{key, v})
		p.space()
		if p.take('}') {
			break
		}
		if !p.take(',') {
			return Value{}, p.fail(ErrSyntax)
		}
	}
	// Sorting puts duplicates next to each other.
	sortMembers(members)
	for i := 1; i < len(members); i++ {
		if members[i-1].Key == members[i].Key {
			return Value{}, fmt.Errorf("%w: %q", ErrDupKey, members[i].Key)
		}
	}
	return Value{kind: Object, members: members}, nil
}

func (p *parser) array(depth int) (Value, error) {
	var items []Value
	p.space()
	if p.take(']') {
		return Value{kind: Array}, nil
	}
	for {
		p.space()
		v, err := p.value(depth + 1)
		if err != nil {
			return Value{}, err
		}
		items = append(items, v)
		p.space()
		if p.take(']') {
			return Value{kind: Array, items: items}, nil
		}
		if !p.take(',') {
			return Value{}, p.fail(ErrSyntax)
		}
	}
}

func (p *parser) integer() (Value, error) {
	start := p.pos
	p.take('-')
	digits := p.pos
	for c := p.peek(); c >= '0' && c <= '9'; c = p.peek() {
		p.pos++
	}
	if p.pos == digits {
		return Value{}, p.fail(ErrSyntax)
	}
	if c := p.peek(); c == '.' || c == 'e' || c == 'E' {
		return Value{}, p.fail(ErrNumberForm)
	}
	n, err := fixedpoint.ParseInt128(string(p.in[start:p.pos]))
	switch {
	case errors.Is(err, fixedpoint.ErrOverflow):
		return Value{}, p.fail(ErrRange)
	case err != nil: // leading zero or minus zero
		return Value{}, p.fail(ErrNumberForm)
	}
	return NewInt128(n), nil
}

// text reads a string starting at its opening quote.
func (p *parser) text() (string, error) {
	p.pos++
	var out []byte
	for {
		if p.pos == len(p.in) {
			return "", p.fail(ErrSyntax)
		}
		switch c := p.in[p.pos]; {
		case c == '"':
			p.pos++
			return string(out), nil
		case c == '\\':
			r, err := p.escape()
			if err != nil {
				return "", err
			}
			out = utf8.AppendRune(out, r)
		case c == 0:
			return "", p.fail(ErrNUL)
		case c < 0x20:
			return "", p.fail(ErrSyntax)
		default:
			// DecodeRune rejects overlong forms and encoded surrogates.
			r, size := utf8.DecodeRune(p.in[p.pos:])
			if r == utf8.RuneError && size == 1 {
				return "", p.fail(ErrUTF8)
			}
			out = append(out, p.in[p.pos:p.pos+size]...)
			p.pos += size
		}
	}
}

func (p *parser) escape() (rune, error) {
	p.pos++
	c := p.peek()
	if c != 'u' {
		i := bytes.IndexByte([]byte(`"\/bfnrt`), c)
		if i < 0 {
			return 0, p.fail(ErrSyntax)
		}
		p.pos++
		return rune("\"\\/\b\f\n\r\t"[i]), nil
	}
	r, err := p.hex4()
	if err != nil {
		return 0, err
	}
	switch {
	case r == 0:
		return 0, p.fail(ErrNUL)
	case r >= 0xDC00 && r <= 0xDFFF:
		return 0, p.fail(ErrSurrogate)
	case r >= 0xD800 && r <= 0xDBFF:
		if !bytes.HasPrefix(p.in[p.pos:], []byte(`\u`)) {
			return 0, p.fail(ErrSurrogate)
		}
		p.pos++
		low, err := p.hex4()
		if err != nil {
			return 0, err
		}
		if low < 0xDC00 || low > 0xDFFF {
			return 0, p.fail(ErrSurrogate)
		}
		return 0x10000 + (r-0xD800)<<10 + (low - 0xDC00), nil
	}
	return r, nil
}

// hex4 reads the u and four hex digits of an escape.
func (p *parser) hex4() (rune, error) {
	p.pos++
	var r rune
	for range 4 {
		c := p.peek()
		switch {
		case c >= '0' && c <= '9':
			r = r<<4 | rune(c-'0')
		case c >= 'a' && c <= 'f':
			r = r<<4 | rune(c-'a'+10)
		case c >= 'A' && c <= 'F':
			r = r<<4 | rune(c-'A'+10)
		default:
			return 0, p.fail(ErrSyntax)
		}
		p.pos++
	}
	return r, nil
}
