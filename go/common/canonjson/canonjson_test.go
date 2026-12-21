package canonjson_test

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"testing"

	cj "onemarket/go/common/canonjson"
	"onemarket/go/common/internal/testvec"
	"onemarket/go/common/prng"
)

type vectors struct {
	Label  string
	Accept []struct {
		Name         string
		InputHex     string `json:"input_hex"`
		Input        string
		CanonicalHex string `json:"canonical_hex"`
		Canonical    string
		SHA256       string
	}
	NotCanonical []struct {
		Name, Error string
		InputHex    string `json:"input_hex"`
	} `json:"not_canonical"`
	Reject []struct {
		Name     string
		InputHex string `json:"input_hex"`
		Error    string
	}
}

func load(t testing.TB) vectors {
	var v vectors
	testvec.Load(t, "test-vectors/canonical-json.v1.json", &v)
	return v
}

func TestAcceptVectors(t *testing.T) {
	ran := 0
	for _, v := range load(t).Accept {
		in, want := testvec.Hex(t, v.InputHex), testvec.Hex(t, v.CanonicalHex)
		if string(in) != v.Input || string(want) != v.Canonical {
			t.Errorf("%s: the hex and text forms of the vector differ", v.Name)
		}
		value, err := cj.Parse(in)
		if err != nil {
			t.Errorf("%s: %v", v.Name, err)
			continue
		}
		got, err := cj.Encode(value)
		if err != nil || !bytes.Equal(got, want) {
			t.Errorf("%s: %s, %v; want %s", v.Name, got, err, want)
		}
		if sum := sha256.Sum256(got); hex.EncodeToString(sum[:]) != v.SHA256 {
			t.Errorf("%s: sha256 %x, want %s", v.Name, sum, v.SHA256)
		}
		if _, err := cj.ParseCanonical(want); err != nil {
			t.Errorf("%s: canonical form refused: %v", v.Name, err)
		}
		if _, err := cj.ParseCanonical(in); bytes.Equal(in, want) != (err == nil) || err != nil && !errors.Is(err, cj.ErrNotCanonical) {
			t.Errorf("%s: canonical mode on the input: %v", v.Name, err)
		}
		ran++
	}
	testvec.Count(t, "accept", ran, 8)
}

func TestRejectVectors(t *testing.T) {
	ran := 0
	for _, v := range load(t).Reject {
		in := testvec.Hex(t, v.InputHex)
		for mode, parse := range map[string]func([]byte) (cj.Value, error){"ingest": cj.Parse, "canonical": cj.ParseCanonical} {
			if _, err := parse(in); !errors.Is(err, cj.Error(v.Error)) {
				t.Errorf("%s in %s mode: %v, want %s", v.Name, mode, err, v.Error)
			}
		}
		ran++
	}
	testvec.Count(t, "reject", ran, 27)
	strict := load(t).NotCanonical
	testvec.Count(t, "strict", len(strict), 6)
	for _, v := range strict {
		in := testvec.Hex(t, v.InputHex)
		if _, err := cj.Parse(in); err != nil {
			t.Error(v.Name, err)
		}
		if _, err := cj.ParseCanonical(in); !errors.Is(err, cj.Error(v.Error)) {
			t.Error(v.Name, err)
		}
	}
}

// Every rule pack in the ADR-0004 vectors, from its readable form to its ID.
func TestRulePackVectors(t *testing.T) {
	var v struct {
		Label string
		Packs []struct {
			Pack      json.RawMessage
			Canonical string
			ID        string `json:"rule_set_id"`
		}
	}
	testvec.Load(t, "test-vectors/rule-pack.v1.json", &v)
	ran := 0
	for _, p := range v.Packs {
		value, err := cj.Parse(p.Pack)
		if err != nil {
			t.Fatal(err)
		}
		got, err := cj.Encode(value)
		if err != nil || string(got) != p.Canonical {
			t.Errorf("%s, %v; want %s", got, err, p.Canonical)
		}
		if id := fmt.Sprintf("sha256:%x", sha256.Sum256(got)); id != p.ID {
			t.Errorf("rule_set_id %s, want %s", id, p.ID)
		}
		ran++
	}
	testvec.Count(t, "rule packs", ran, 3)
}

// Cases that the vector file does not hold.
func TestParseEdges(t *testing.T) {
	arrays := func(n int) string { return `{"a":` + strings.Repeat("[", n) + strings.Repeat("]", n) + "}" }
	for _, tt := range []struct {
		in   string
		want error
	}{
		{"", cj.ErrSyntax},
		{"   ", cj.ErrSyntax},
		{"{}", nil},
		{"\t\r\n {} \n", nil},
		{"{}\x00", cj.ErrSyntax},
		{"{}{}", cj.ErrSyntax},
		{`{"a"}`, cj.ErrSyntax},
		{`{"a":1`, cj.ErrSyntax},
		{`{"a":"`, cj.ErrSyntax},
		{`{,}`, cj.ErrSyntax},
		{`{"a":[1,]}`, cj.ErrSyntax},
		{`{"a":[1 2]}`, cj.ErrSyntax},
		{`{"a":truex}`, cj.ErrSyntax},
		{`{"a":tru}`, cj.ErrSyntax},
		{"{\v}", cj.ErrSyntax},
		{"{\u00a0}", cj.ErrSyntax},
		{`{"a":-}`, cj.ErrSyntax},
		{`{"a":--1}`, cj.ErrSyntax},
		{`{"a":0x10}`, cj.ErrSyntax},
		{`{"a":-01}`, cj.ErrNumberForm},
		{`{"a":1E2}`, cj.ErrNumberForm},
		{`{"a":` + strings.Repeat("9", 100_000) + `}`, cj.ErrRange},
		{`{"a":-170141183460469231731687303715884105729}`, cj.ErrRange},
		{`{"":1}`, cj.ErrKey},
		{`{"1a":1}`, cj.ErrKey},
		{`{"` + strings.Repeat("a", 64) + `":1}`, nil},
		{`{"` + strings.Repeat("a", 65) + `":1}`, cj.ErrKey},
		{`{"b":{"a":1,"c":2,"a":3}}`, cj.ErrDupKey},
		{`{"a":{"b":1},"c":{"b":1}}`, nil},
		{`{"a":[null]}`, cj.ErrNull},
		{"{\"a\":\"\x00\"}", cj.ErrNUL},
		{"{\"a\":\"\u007f\ufeff\uffff\ufffd\"}", nil},
		{`{"a":"\ufffd"}`, nil},
		{"{\"a\":\"\xc0\xaf\"}", cj.ErrUTF8},
		{"{\"a\":\"\xf4\x90\x80\x80\"}", cj.ErrUTF8},
		{"{\"a\":\"\xe0\xa6\"}", cj.ErrUTF8},
		{`{"a":"\x41"}`, cj.ErrSyntax},
		{`{"a":"\u12G4"}`, cj.ErrSyntax},
		{`{"a":"\u12`, cj.ErrSyntax},
		{`{"a":"\U0041"}`, cj.ErrSyntax},
		{`{"a":"\ud83dx"}`, cj.ErrSurrogate},
		{`{"a":"\ud83d\n"}`, cj.ErrSurrogate},
		{`{"a":"\ud83d\ud83d"}`, cj.ErrSurrogate},
		{`{"a":"\uDBFF\uDFFF"}`, nil},
		{arrays(31), nil},
		{arrays(32), cj.ErrDepth},
		{arrays(1_000_000), cj.ErrDepth},
	} {
		name := tt.in[:min(len(tt.in), 40)]
		v, err := cj.Parse([]byte(tt.in))
		if !errors.Is(err, tt.want) {
			t.Errorf("Parse(%q): %v, want %v", name, err, tt.want)
		}
		if err == nil {
			if _, err := cj.Encode(v); err != nil {
				t.Errorf("Encode after Parse(%q): %v", name, err)
			}
		}
	}
}

func TestEncodeRejects(t *testing.T) {
	object := func(key string, v cj.Value) cj.Value { return cj.NewObject(cj.Member{Key: key, Value: v}) }
	deep := cj.NewArray()
	for range cj.MaxDepth - 1 {
		deep = cj.NewArray(deep)
	}
	for _, tt := range []struct {
		name string
		in   cj.Value
		want error
	}{
		{"zero value", cj.Value{}, cj.ErrSyntax},
		{"top-level array", cj.NewArray(), cj.ErrSyntax},
		{"unset member", object("a", cj.Value{}), cj.ErrNull},
		{"unset item", object("a", cj.NewArray(cj.Value{})), cj.ErrNull},
		{"bad key", object("A", cj.NewBool(true)), cj.ErrKey},
		{"invalid UTF-8", object("a", cj.NewString("\xff")), cj.ErrUTF8},
		{"NUL", object("a", cj.NewString("a\x00")), cj.ErrNUL},
		{"too deep", object("a", deep), cj.ErrDepth},
		{"duplicate", cj.NewObject(cj.Member{Key: "a", Value: cj.NewInt64(1)}, cj.Member{Key: "a", Value: cj.NewInt64(1)}), cj.ErrDupKey},
	} {
		if out, err := cj.Encode(tt.in); !errors.Is(err, tt.want) || out != nil {
			t.Errorf("%s: %s, %v; want %v", tt.name, out, err, tt.want)
		}
	}
}

func TestAccessors(t *testing.T) {
	v, err := cj.Parse([]byte(`{"u":18446744073709551615,"n":-1,"s":"x","b":true,"a":[7],"big":18446744073709551616}`))
	if err != nil {
		t.Fatal(err)
	}
	get := func(key string) cj.Value {
		m, ok := v.Get(key)
		if !ok {
			t.Fatalf("no member %s", key)
		}
		return m
	}
	if n, err := get("u").Uint64(); err != nil || n != 1<<64-1 {
		t.Errorf("u = %d, %v", n, err)
	}
	if n, err := get("n").Int64(); err != nil || n != -1 {
		t.Errorf("n = %d, %v", n, err)
	}
	if n, ok := get("big").Int128(); !ok || n.String() != "18446744073709551616" {
		t.Errorf("big = %v, %v", n, ok)
	}
	if b, ok := get("b").Bool(); !b || !ok {
		t.Error("b")
	}
	if s, ok := get("s").Text(); s != "x" || !ok {
		t.Error("s")
	}
	if items := get("a").Items(); len(items) != 1 || items[0].Kind() != cj.Integer {
		t.Error("a")
	}
	_, e1 := get("big").Uint64()
	_, e2 := get("n").Uint64()
	_, e3 := get("u").Int64()
	_, e4 := get("s").Int64()
	for i, err := range []error{e1, e2, e3, e4} {
		if !errors.Is(err, cj.ErrFieldRange) {
			t.Errorf("range case %d: %v", i, err)
		}
	}
	if _, ok := v.Get("missing"); ok {
		t.Error("missing")
	}
}

// randomValue builds a value, the same document in a scrambled ingest spelling,
// and nothing else. Keys are distinct by construction.
func randomValue(r *prng.Rand, depth int) (cj.Value, string) {
	pick := func(n uint64) int { v, _ := r.Bounded(n); return int(v) }
	space := func() string { return []string{"", " ", "\n\t", "\r "}[pick(4)] }
	kind := pick(5)
	if depth == 0 {
		kind = 4
	} else if depth >= 6 && kind >= 3 {
		kind -= 3
	}
	switch kind {
	case 0:
		n, _ := r.Range(-1<<63, 1<<63-1)
		return cj.NewInt64(n), fmt.Sprint(n)
	case 1:
		b := pick(2) == 1
		return cj.NewBool(b), fmt.Sprint(b)
	case 2:
		var plain, escaped strings.Builder
		alphabet := []rune("\x01\b\t\n\f\r\x1f \"\\/<>&az09\x7f\u0080\u00e9\u0301\u0995\u2028\ufeff\uffff\U0001f600\U0010ffff")
		for range pick(12) {
			c := alphabet[pick(uint64(len(alphabet)))]
			plain.WriteRune(c)
			switch {
			case c > 0xffff && pick(2) == 0:
				fmt.Fprintf(&escaped, `\u%04x\u%04X`, 0xd800+(c-0x10000)>>10, 0xdc00+(c-0x10000)&0x3ff)
			case c < 0x20 || c == '"' || c == '\\' || c <= 0xffff && pick(2) == 0:
				fmt.Fprintf(&escaped, `\u%04X`, c)
			default:
				escaped.WriteRune(c)
			}
		}
		return cj.NewString(plain.String()), `"` + escaped.String() + `"`
	case 3:
		var items []cj.Value
		var parts []string
		for range pick(4) {
			v, text := randomValue(r, depth+1)
			items = append(items, v)
			parts = append(parts, space()+text+space())
		}
		return cj.NewArray(items...), "[" + space() + strings.Join(parts, ",") + "]"
	default:
		var members []cj.Member
		var parts []string
		for i := range pick(5) {
			key := string(rune('a'+pick(26))) + fmt.Sprint(i)
			v, text := randomValue(r, depth+1)
			members = append(members, cj.Member{Key: key, Value: v})
			parts = append(parts, space()+`"`+key+`"`+space()+":"+space()+text+space())
		}
		r.Shuffle(len(parts), func(i, j int) { parts[i], parts[j] = parts[j], parts[i] })
		return cj.NewObject(members...), "{" + space() + strings.Join(parts, ",") + "}"
	}
}

func TestPropertyRoundTrip(t *testing.T) {
	r := testvec.Rand(t, "canonjson")
	for range 20_000 {
		v, ingest := randomValue(r, 0)
		canonical, err := cj.Encode(v)
		if err != nil {
			t.Fatal(err)
		}
		parsed, err := cj.Parse([]byte(ingest))
		if err != nil {
			t.Fatalf("Parse(%q): %v", ingest, err)
		}
		again, err := cj.Encode(parsed)
		if err != nil || !bytes.Equal(again, canonical) {
			t.Fatalf("%q encodes to %q, %v; want %q", ingest, again, err, canonical)
		}
		if _, err := cj.ParseCanonical(canonical); err != nil {
			t.Fatalf("ParseCanonical(%q): %v", canonical, err)
		}
		// An independent reader must see the same document in both spellings.
		if a, b := generic(t, []byte(ingest)), generic(t, canonical); a != b {
			t.Fatalf("encoding/json reads %s and %s", a, b)
		}
	}
}

func generic(t testing.TB, in []byte) string {
	t.Helper()
	d := json.NewDecoder(bytes.NewReader(in))
	d.UseNumber()
	var v any
	if err := d.Decode(&v); err != nil {
		t.Fatalf("encoding/json refuses %q: %v", in, err)
	}
	return fmt.Sprintf("%#v", v)
}

func FuzzParse(f *testing.F) {
	v := load(f)
	for _, c := range v.Accept {
		f.Add(testvec.Hex(f, c.InputHex))
	}
	for _, c := range v.Reject {
		f.Add(testvec.Hex(f, c.InputHex))
	}
	f.Add(testvec.Read(f, "samples/valid.trade-executed.json"))
	f.Fuzz(func(t *testing.T, in []byte) {
		value, err := cj.Parse(in)
		if err != nil {
			var code cj.Error
			if !errors.As(err, &code) {
				t.Fatalf("error without a code: %v", err)
			}
			return
		}
		canonical, err := cj.Encode(value)
		if err != nil {
			t.Fatalf("accepted %q but cannot encode it: %v", in, err)
		}
		if _, err := cj.ParseCanonical(canonical); err != nil {
			t.Fatalf("canonical form %q refused: %v", canonical, err)
		}
		if _, err := cj.ParseCanonical(in); (err == nil) != bytes.Equal(in, canonical) {
			t.Fatalf("canonical mode on %q: %v", in, err)
		}
		// Whatever is accepted must be JSON that others read the same way.
		if a, b := generic(t, in), generic(t, canonical); a != b {
			t.Fatalf("encoding/json reads %s from the input and %s from the canonical form", a, b)
		}
	})
}
