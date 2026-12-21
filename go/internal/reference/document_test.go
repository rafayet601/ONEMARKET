package reference

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

type settings struct {
	Enabled bool `json:"enabled"`
}

func write(t *testing.T, path string, b []byte) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, b, 0600); err != nil {
		t.Fatal(err)
	}
}
func TestClosedInput(t *testing.T) {
	path := filepath.Join(t.TempDir(), "input")
	for _, bad := range []string{`{}`, `{"enabled":false,"extra":true}`, `{"enabled":true,"enabled":true}`, `{"enabled":null}`, `{"enabled":1.0}`, `{"enabled":true}{}`, `{"Enabled":true}`} {
		write(t, path, []byte(bad))
		if _, err := Read(path, &settings{}); err == nil {
			t.Fatal("accepted", bad)
		}
	}
	write(t, path, []byte(`{ "enabled": true }`))
	var got settings
	digest, err := Read(path, &got)
	if err != nil || !got.Enabled || digest != Hash([]byte(`{"enabled":true}`)) {
		t.Fatal("canonical", err)
	}
	if err = os.Symlink(path, path+"-link"); err != nil {
		t.Fatal(err)
	}
	if _, err = Read(path+"-link", &settings{}); err == nil {
		t.Fatal("read link")
	}
}

func TestIndependentPins(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "DEV")
	root := t.TempDir()
	path := filepath.Join(root, "config/rules/syn-test.r1.json")
	pin := filepath.Join(root, "config/synthetic/syn-test.pin.json")
	p := Pack[settings]{Schema: "onemarket.rule_pack.v1", Name: "syn-test", Revision: 1, Label: Label, Scope: "disclosure", Effective: "2026-01-01", Blocked: []string{}, Requires: []string{}}
	install := func(p Pack[settings], repin bool) {
		b, err := Canonical(p)
		if err != nil {
			t.Fatal(err)
		}
		write(t, path, b)
		if repin {
			write(t, pin, []byte(`{"label":"SYNTHETIC_REFERENCE","rule_set_id":"sha256:`+Hash(b)+`"}`))
		}
	}
	check := func(valid bool) {
		t.Helper()
		if _, _, err := Load[settings](root, "syn-test", "disclosure"); (err == nil) != valid {
			t.Fatal("pack check", err)
		}
	}
	install(p, true)
	check(true)
	p.Rules.Enabled = true
	install(p, false)
	check(false)
	for _, alter := range []func(*Pack[settings]){
		func(q *Pack[settings]) { q.Scope = "other" },
		func(q *Pack[settings]) { q.Label = "LIVE" },
		func(q *Pack[settings]) { q.Blocked = []string{"U-005"} },
		func(q *Pack[settings]) { q.Requires = []string{"unknown"} },
		func(q *Pack[settings]) { q.Effective = "2026-14-01" },
		func(q *Pack[settings]) { q.Revision = 2 },
	} {
		candidate := p
		alter(&candidate)
		install(candidate, true)
		check(false)
	}
}

func TestPrivateAppendOnlyArchive(t *testing.T) {
	path := filepath.Join(t.TempDir(), "archive")
	err := WithArchive(path, true, func(a *Archive) error {
		if a.Put(2, settings{}) == nil {
			t.Fatal("gap")
		}
		if err := a.Put(1, settings{}); err != nil {
			return err
		}
		if a.Put(1, settings{true}) == nil {
			t.Fatal("overwrite")
		}
		return a.Put(1, settings{})
	})
	if err != nil {
		t.Fatal(err)
	}
	write(t, filepath.Join(path, ".pending-interrupted"), []byte("partial"))
	if err = WithArchive(path, false, func(a *Archive) error {
		if a.Count() != 1 || a.Put(2, settings{}) == nil {
			t.Fatal("read-only")
		}
		_, err := a.Get(1, &settings{})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	if err = os.Symlink(path, path+"-link"); err != nil {
		t.Fatal(err)
	}
	refuse := func(dir string) {
		t.Helper()
		if WithArchive(dir, true, func(a *Archive) error { return nil }) == nil {
			t.Fatal("unsafe permissions or symlink")
		}
	}
	refuse(path + "-link")
	refuse(path + "-link/")
	if err = os.Chmod(path, 0755); err != nil {
		t.Fatal(err)
	}
	refuse(path)
}

func TestArchiveReceiptMatchesDurableBytes(t *testing.T) {
	path := filepath.Join(t.TempDir(), "archive")
	err := WithArchive(path, true, func(a *Archive) error {
		receipt, err := a.PutDigest(1, settings{true})
		if err != nil {
			return err
		}
		raw, err := os.ReadFile(filepath.Join(path, "00000001.json"))
		if err != nil {
			return err
		}
		if Hash(raw) != receipt {
			t.Fatal("receipt drift")
		}
		retry, err := a.PutDigest(1, settings{true})
		if err != nil || retry != receipt {
			t.Fatal("retry", err)
		}
		for _, value := range []any{settings{false}, map[string]string{"data": string(bytes.Repeat([]byte{'x'}, 4<<20))}} {
			index := 1
			if _, oversized := value.(map[string]string); oversized {
				index = 2
			}
			if head, err := a.PutDigest(index, value); err == nil || head != "" || a.Count() != 1 {
				t.Fatal("invalid receipt", head, err)
			}
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
}
