package disclosure

import (
	"bytes"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"math"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	ref "onemarket/go/internal/reference"
)

const (
	root      = "../.."
	original  = "../../tests/fixtures/disclosure/original.json"
	amendment = "../../tests/fixtures/disclosure/amendment.json"
)

func changed(t *testing.T, path string, resign bool, alter func(*filing)) string {
	t.Helper()
	var s source
	if _, err := ref.Read(path, &s); err != nil {
		t.Fatal(err)
	}
	alter(&s.Filing)
	if resign {
		seed := sha256.Sum256([]byte("onemarket unit fixture " + s.Filing.Issuer))
		msg, err := ref.Canonical(s.Filing)
		if err != nil {
			t.Fatal(err)
		}
		s.Signature = hex.EncodeToString(ed25519.Sign(ed25519.NewKeyFromSeed(seed[:]), append([]byte(domain+"\x00"), msg...)))
	}
	b, err := ref.Canonical(s)
	if err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(t.TempDir(), "filing.json")
	if err = os.WriteFile(file, b, 0600); err != nil {
		t.Fatal(err)
	}
	return file
}
func archive(t *testing.T) string {
	t.Helper()
	t.Setenv("ONEMARKET_ENV", "SIM")
	return filepath.Join(t.TempDir(), "series")
}
func publish(t *testing.T, dir, path string) string {
	t.Helper()
	expected, err := Validate(root, path)
	if err != nil {
		t.Fatal(err)
	}
	id, err := Publish(root, path, dir)
	if err != nil || id != expected {
		t.Fatal(err, id, expected)
	}
	return id
}
func view(t *testing.T, dir string, n int, lang string) release {
	t.Helper()
	b, err := Read(root, dir, n, lang)
	if err != nil {
		t.Fatal(err)
	}
	var r release
	if err = json.Unmarshal(b, &r); err != nil {
		t.Fatal(err)
	}
	return r
}
func TestSignedPublicationAndLineage(t *testing.T) {
	dir := archive(t)
	if _, err := Publish(root, amendment, dir); err == nil {
		t.Fatal("orphan")
	}
	if _, err := Read(root, dir, 0, "bn"); err == nil {
		t.Fatal("unpublished")
	}
	first := publish(t, dir, original)
	saved, err := os.ReadFile(filepath.Join(dir, "00000001.json"))
	if err != nil || ref.Hash(saved) != first {
		t.Fatal("source", err)
	}
	second := publish(t, dir, amendment)
	publish(t, dir, original)
	publish(t, dir, amendment)
	for _, lang := range []string{"en", "bn"} {
		before := view(t, dir, 1, lang)
		now := view(t, dir, 0, lang)
		if before.Source != first || before.Previous != "" || before.Version != 1 || before.Text.Correction != "" || before.Facts[1].Amount != 35000 ||
			now.Source != second || now.Previous != first || now.Version != 2 || now.Text.Correction == "" || now.Language != lang || now.Facts[1].Amount != 30000 {
			t.Fatal(before, now)
		}
	}
	current, err := os.ReadFile(filepath.Join(dir, "00000001.json"))
	if err != nil || !bytes.Equal(current, saved) {
		t.Fatal("original changed")
	}
	third := changed(t, amendment, true, func(f *filing) {
		f.Parent = second
		f.Version = 3
		f.Filed = "2026-12-14T12:00:00.000000000Z"
		f.English.Summary = "Second update"
	})
	publish(t, dir, third)
	if view(t, dir, 0, "en").Previous != second || view(t, dir, 2, "en").Source != second {
		t.Fatal("third revision")
	}
}

func TestSignedInvalidFilings(t *testing.T) {
	dir := archive(t)
	for name, alter := range map[string]func(*filing){
		"spoof issuer":           func(f *filing) { f.Issuer = "SYN-ISSUER-9999"; f.Context.Entity = f.Issuer },
		"another entity":         func(f *filing) { f.Context.Entity = "SYN-ISSUER-0002" },
		"expired grant":          func(f *filing) { f.Filed = "2027-01-01T00:00:00.000000000Z" },
		"future taxonomy":        func(f *filing) { f.Filed = "2025-12-31T23:59:59.000000000Z"; f.Context.Period = "2025-09-30" },
		"taxonomy":               func(f *filing) { f.Taxonomy = "OTHER" },
		"pin":                    func(f *filing) { f.Rules = "sha256:" + strings.Repeat("a", 64) },
		"profile":                func(f *filing) { f.Label = "OTHER" },
		"future period":          func(f *filing) { f.Context.Period = "2027-01-01" },
		"calendar":               func(f *filing) { f.Context.Period = "2026-02-29" },
		"currency":               func(f *filing) { f.Context.Currency = "USD" },
		"unit":                   func(f *filing) { f.Context.Exponent = 3 },
		"missing":                func(f *filing) { f.Facts = f.Facts[:2] },
		"duplicate":              func(f *filing) { f.Facts[1].Concept = f.Facts[2].Concept },
		"unknown":                func(f *filing) { f.Facts[1].Concept = "syn_other" },
		"total":                  func(f *filing) { f.Facts[0].Amount++ },
		"negative":               func(f *filing) { f.Facts[1].Amount = -1; f.Facts[2].Amount = f.Facts[0].Amount + 1 },
		"overflow":               func(f *filing) { f.Facts[1].Amount = math.MaxInt64; f.Facts[2].Amount = math.MaxInt64 },
		"empty":                  func(f *filing) { f.English.Title = "  " },
		"missing Bengali":        func(f *filing) { f.Bengali.Title = f.English.Title },
		"formatting control":     func(f *filing) { f.English.Summary += "\u202e" },
		"false parent":           func(f *filing) { f.Parent = strings.Repeat("a", 64) },
		"correction on original": func(f *filing) { f.Bengali.Correction = "সংশোধন" },
	} {
		t.Run(name, func(t *testing.T) {
			path := changed(t, original, true, alter)
			if _, err := Validate(root, path); err == nil {
				t.Fatal("validated")
			}
			if _, err := Publish(root, path, dir); err == nil {
				t.Fatal("published")
			}
		})
	}
	for _, path := range []string{
		changed(t, original, false, func(f *filing) { f.English.Title += " altered" }),
		changed(t, original, false, func(f *filing) { f.Issuer = "SYN-ISSUER-0002"; f.Context.Entity = f.Issuer }),
		changed(t, amendment, true, func(f *filing) { f.Bengali.Correction = "" }),
	} {
		if _, err := Publish(root, path, dir); err == nil {
			t.Fatal("bad signature or missing correction")
		}
	}
	if _, err := os.Stat(dir); !os.IsNotExist(err) {
		t.Fatal("wrote invalid filing")
	}
}

func TestRejectForkAndWrongParent(t *testing.T) {
	dir := archive(t)
	first := publish(t, dir, original)
	for _, alter := range []func(*filing){
		func(f *filing) { f.Series = "SYN-FILING-000002" },
		func(f *filing) { f.Issuer = "SYN-ISSUER-0002"; f.Context.Entity = f.Issuer },
		func(f *filing) { f.Version = 3 },
		func(f *filing) { f.Parent = strings.Repeat("d", 64) },
		func(f *filing) { f.Filed = "2026-12-14T10:20:00.000000000Z" },
		func(f *filing) { f.Context.Period = "2026-09-29" },
	} {
		path := changed(t, amendment, true, alter)
		if _, err := Validate(root, path); err != nil {
			t.Fatal("standalone", err)
		}
		if _, err := Publish(root, path, dir); err == nil {
			t.Fatal("wrong parent")
		}
	}
	if view(t, dir, 0, "en").Source != first {
		t.Fatal("changed head")
	}
	second := publish(t, dir, amendment)
	for _, path := range []string{amendment, original} {
		edit := changed(t, path, true, func(f *filing) { f.English.Title += " changed" })
		if _, err := Publish(root, edit, dir); err == nil {
			t.Fatal("replaced revision")
		}
	}
	if view(t, dir, 0, "bn").Source != second {
		t.Fatal("fork changed head")
	}
}

func TestSimultaneousAmendments(t *testing.T) {
	dir := archive(t)
	publish(t, dir, original)
	other := changed(t, amendment, true, func(f *filing) { f.English.Summary += " revision" })
	result := make(chan error, 2)
	for _, path := range []string{amendment, other} {
		go func() { _, err := Publish(root, path, dir); result <- err }()
	}
	a, b := <-result, <-result
	if (a == nil) == (b == nil) || view(t, dir, 0, "bn").Version != 2 {
		t.Fatal("expected exactly one winner", a, b)
	}
}

func TestRejectCorruptAndMissingRecords(t *testing.T) {
	for _, kind := range []string{"gap", "noncanonical", "tamper", "symlink"} {
		t.Run(kind, func(t *testing.T) {
			dir := archive(t)
			publish(t, dir, original)
			publish(t, dir, amendment)
			path := filepath.Join(dir, "00000001.json")
			data, err := os.ReadFile(path)
			if err != nil {
				t.Fatal(err)
			}
			switch kind {
			case "gap":
				err = os.Remove(path)
			case "noncanonical":
				err = os.WriteFile(path, append(data, '\n'), 0600)
			case "tamper":
				err = os.WriteFile(path, bytes.Replace(data, []byte("Sample"), []byte("Edited"), 1), 0600)
			case "symlink":
				if err = os.Rename(path, path+".copy"); err == nil {
					err = os.Symlink(path+".copy", path)
				}
			}
			if err != nil {
				t.Fatal(err)
			}
			if _, err = Read(root, dir, 2, "en"); err == nil {
				t.Fatal("served damaged lineage")
			}
			if _, err = Publish(root, original, dir); err == nil {
				t.Fatal("auto repaired")
			}
		})
	}
}

func TestBilingualHandler(t *testing.T) {
	dir := archive(t)
	publish(t, dir, original)
	publish(t, dir, amendment)
	h := Handler(root, dir)
	for _, tt := range []struct {
		method, path string
		code         int
	}{
		{"GET", "/v1/filings/latest/bn", 200}, {"GET", "/v1/filings/1/en", 200},
		{"POST", "/v1/filings/1/en", 405}, {"GET", "/v1/filings/0/en", 404},
		{"GET", "/v1/filings/3/en", 404}, {"GET", "/v1/filings/../en", 404},
		{"GET", "/v1/filings/1/fr", 404}, {"GET", "/v1/filings/1/bn?raw=true", 404},
	} {
		w := httptest.NewRecorder()
		h.ServeHTTP(w, httptest.NewRequest(tt.method, tt.path, nil))
		if w.Code != tt.code || strings.Contains(w.Body.String(), "signature") {
			t.Fatal(tt, w.Code)
		}
		if w.Code == 200 {
			lang := tt.path[len(tt.path)-2:]
			version := 1
			if lang == "bn" {
				version = 2
			}
			b, err := Read(root, dir, version, lang)
			if err != nil || !bytes.Equal(b, w.Body.Bytes()) || w.Header().Get("Content-Language") != lang || w.Header().Get("ETag") == "" {
				t.Fatal(tt, err)
			}
		}
	}
	t.Setenv("ONEMARKET_ENV", "PROD")
	if _, err := Read(root, dir, 0, "en"); err == nil {
		t.Fatal("environment")
	}
	if _, err := Publish(root, original, dir); err == nil {
		t.Fatal("environment")
	}
}

func TestPropertyExactMinorUnits(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	r, err := load(root)
	if err != nil {
		t.Fatal(err)
	}
	rules := r.pack.Rules
	for _, total := range []int64{0, 1, 10, 100000, math.MaxInt64} {
		for i := int64(0); i <= 100; i++ {
			value := total / 100 * i
			facts := []fact{{rules.Components[0], value}, {rules.Total, total}, {rules.Components[1], total - value}}
			if !rules.balances(facts) {
				t.Fatal(total, value)
			}
			facts[0].Amount++
			if rules.balances(facts) {
				t.Fatal("imbalance accepted", total, value)
			}
		}
	}
}
