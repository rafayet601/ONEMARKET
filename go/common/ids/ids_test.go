package ids_test

import (
	"encoding/hex"
	"errors"
	"math"
	"strings"
	"testing"

	"onemarket/go/common/canonjson"
	"onemarket/go/common/ids"
	"onemarket/go/common/internal/testvec"
)

func TestVectors(t *testing.T) {
	var v struct {
		Label   string
		Seed    uint64 `json:"master_seed"`
		Key     string `json:"id_key_hex"`
		Vectors []struct {
			Domain string
			Source string
			Seq    uint64
			Time   int64 `json:"logical_time_ns"`
			UUID   string
		}
	}
	testvec.Load(t, "test-vectors/uuidv7.v1.json", &v)
	key := ids.NewKey(v.Seed)
	if got := hex.EncodeToString(key[:]); got != v.Key {
		t.Errorf("id_key = %s, want %s", got, v.Key)
	}
	ran := 0
	for _, c := range v.Vectors {
		got, err := key.Derive(c.Domain, c.Source, c.Seq, c.Time)
		if err != nil || got.String() != c.UUID {
			t.Errorf("%+v = %v, %v", c, got, err)
		}
		if parsed, err := ids.Parse(c.UUID); err != nil || parsed != got {
			t.Errorf("Parse(%s) = %v, %v", c.UUID, parsed, err)
		}
		ran++
	}
	testvec.Count(t, "uuidv7", ran, 7)
}

func TestDeriveArguments(t *testing.T) {
	key := ids.NewKey(1)
	for _, c := range []struct {
		domain, source string
		time           int64
	}{
		{"", "oms", 0}, {"Event", "oms", 0}, {"event\x00", "oms", 0}, {strings.Repeat("a", 33), "oms", 0},
		{"event", "", 0}, {"event", "OMS", 0}, {"event", "oms-", 0}, {"event", "a--b", 0}, {"event", "oms\n", 0},
		{"event", strings.Repeat("a", 65), 0}, {"event", "oms", -1},
	} {
		code := canonjson.Error("E_FIELD_FORMAT")
		if c.time < 0 {
			code = "E_FIELD_RANGE"
		}
		if _, err := key.Derive(c.domain, c.source, 1, c.time); !errors.Is(err, ids.ErrArgument) || !errors.Is(err, code) {
			t.Errorf("%+v: %v", c, err)
		}
	}
	if _, err := key.Derive("event", strings.Repeat("a", 64), math.MaxUint64, math.MaxInt64); err != nil {
		t.Errorf("limits: %v", err)
	}
}

func TestParseRejects(t *testing.T) {
	const good = "01a26868-5e7b-72d9-8278-ef6a8ae92cdb"
	if _, err := ids.Parse(good); err != nil {
		t.Fatal(err)
	}
	for _, s := range []string{
		"", strings.ToUpper(good), strings.ReplaceAll(good, "-", ""), "{" + good + "}", good + "\n",
		"01a26868-5e7b-42d9-8278-ef6a8ae92cdb", "01a26868-5e7b-72d9-c278-ef6a8ae92cdb", "01a26868-5e7b-72d9-8278-ef6a8ae92cdg",
	} {
		if _, err := ids.Parse(s); !errors.Is(err, ids.ErrFormat) || !errors.Is(err, canonjson.Error("E_FIELD_FORMAT")) {
			t.Errorf("Parse(%q): %v", s, err)
		}
	}
}

func TestPropertyDerivedIDs(t *testing.T) {
	r := testvec.Rand(t, "ids")
	key := ids.NewKey(testvec.Seed)
	seen := map[ids.UUID]bool{}
	const n = 50_000
	for seq := uint64(1); seq <= n; seq++ {
		at, _ := r.Range(0, math.MaxInt64)
		if seq%2 == 0 {
			at = 0 // many IDs in one millisecond
		}
		id, err := key.Derive("event", "oms", seq, at)
		if err != nil {
			t.Fatal(err)
		}
		parsed, err := ids.Parse(id.String())
		if err != nil || parsed != id {
			t.Fatalf("%v does not parse back: %v", id, err)
		}
		var ms int64
		for _, b := range id[:6] {
			ms = ms<<8 | int64(b)
		}
		if ms != at/1_000_000 || uint64(id[6]&0xf)<<8|uint64(id[7]) != seq%4096 {
			t.Fatalf("%v does not carry time %d and seq %d", id, at, seq)
		}
		seen[id] = true
	}
	if len(seen) != n {
		t.Fatalf("%d distinct IDs of %d", len(seen), n)
	}
}
