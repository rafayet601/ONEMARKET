// Package testvec gives tests the committed vectors and samples. It reads them
// with encoding/json, independently of the parser under test.
package testvec

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"testing"

	"onemarket/go/common/prng"
)

// Seed makes every property test repeatable.
const Seed = 20261212

// Path returns the absolute path of a file under contracts/events.
func Path(t testing.TB, name string) string {
	t.Helper()
	dir, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	for ; ; dir = filepath.Dir(dir) {
		if _, err := os.Stat(filepath.Join(dir, "go.mod")); err == nil {
			return filepath.Join(dir, "contracts", "events", filepath.FromSlash(name))
		}
		if dir == filepath.Dir(dir) {
			t.Fatal("go.mod not found above the test")
		}
	}
}

// Read returns the raw bytes of a file under contracts/events.
func Read(t testing.TB, name string) []byte {
	t.Helper()
	b, err := os.ReadFile(Path(t, name))
	if err != nil {
		t.Fatal(err)
	}
	return b
}

// Load decodes a file into a struct. A field the struct does not name fails the
// test, so a new kind of vector cannot go unnoticed. Integers must land in typed
// fields or json.RawMessage, never in any.
func Load(t testing.TB, name string, into any) {
	t.Helper()
	d := json.NewDecoder(bytes.NewReader(Read(t, name)))
	d.DisallowUnknownFields()
	if err := d.Decode(into); err != nil {
		t.Fatalf("%s: %v", name, err)
	}
	if _, err := d.Token(); err != io.EOF {
		t.Fatalf("%s: trailing data", name)
	}
}

// Hex decodes s.
func Hex(t testing.TB, s string) []byte {
	t.Helper()
	b, err := hex.DecodeString(s)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

// Count fails the test unless got cases ran. want is written out in the test, so
// an emptied or truncated file cannot pass.
func Count(t testing.TB, what string, got, want int) {
	t.Helper()
	if got != want {
		t.Fatalf("%s: ran %d cases, want %d", what, got, want)
	}
	t.Logf("%s: %d cases", what, got)
}

// Rand returns a seeded generator for one property test.
func Rand(t testing.TB, purpose string) *prng.Rand {
	t.Helper()
	r, err := prng.New(Seed, "test/"+purpose)
	if err != nil {
		t.Fatal(err)
	}
	return r
}
