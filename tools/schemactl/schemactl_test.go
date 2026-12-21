package main

import (
	"bytes"
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const (
	contracts    = "../../contracts/events"
	envelopeFile = "envelope.v1.schema.json"
	tradeFile    = "onemarket.trade.executed.v1.schema.json"
	manifestFile = "samples/manifest.json"
	canonical    = "samples/valid.trade-executed.canonical.json"
)

// copyContracts returns a private copy of the real schemas and samples.
func copyContracts(t *testing.T) string {
	t.Helper()
	dir := filepath.Join(t.TempDir(), "events")
	if err := os.MkdirAll(filepath.Join(dir, "samples"), 0o755); err != nil {
		t.Fatal(err)
	}
	for _, pattern := range []string{"*.json", "samples/*"} {
		files, err := filepath.Glob(filepath.Join(contracts, pattern))
		if err != nil || len(files) == 0 {
			t.Fatalf("%s: %d files, %v", pattern, len(files), err)
		}
		for _, file := range files {
			write(t, filepath.Join(dir, filepath.Dir(pattern)), filepath.Base(file), read(t, filepath.Dir(file), filepath.Base(file)))
		}
	}
	return dir
}

func read(t *testing.T, dir, file string) string {
	t.Helper()
	b, err := os.ReadFile(filepath.Join(dir, file))
	if err != nil {
		t.Fatal(err)
	}
	return string(b)
}

func write(t *testing.T, dir, file, content string) {
	t.Helper()
	if err := os.WriteFile(filepath.Join(dir, file), []byte(content), 0o644); err != nil {
		t.Fatal(err)
	}
}

// replace edits the first occurrence of old after the text anchor, and fails if
// there is none, so a test cannot pass because its edit did nothing.
func replace(t *testing.T, dir, file, anchor, old, new string) {
	t.Helper()
	text := read(t, dir, file)
	at := strings.Index(text, anchor)
	if at < 0 || !strings.Contains(text[at:], old) {
		t.Fatalf("%s: %q after %q not found", file, old, anchor)
	}
	write(t, dir, file, text[:at]+strings.Replace(text[at:], old, new, 1))
}

func invoke(args ...string) (int, string) {
	var out, errs bytes.Buffer
	code := run(args, &out, &errs)
	return code, out.String() + errs.String()
}

func expect(t *testing.T, code int, output string, wantCode int, want string) {
	t.Helper()
	if code != wantCode || !strings.Contains(output, want) {
		t.Errorf("exit %d, want %d with %q; output:\n%s", code, wantCode, want, output)
	}
}

func TestCheckAcceptsTheRepository(t *testing.T) {
	code, out := invoke("check", contracts)
	expect(t, code, out, 0, "5 schemas, 6 valid and 51 invalid samples")
}

func TestUsage(t *testing.T) {
	for _, args := range [][]string{nil, {"help"}, {"compat"}, {"compat", "a"}, {"check", "a", "b"}} {
		if code, _ := invoke(args...); code != 2 {
			t.Errorf("%v: exit %d", args, code)
		}
	}
}

func TestCheckFindsSchemaDefects(t *testing.T) {
	price := `"price_ticks": {`
	for _, tt := range []struct{ name, file, anchor, old, new, want string }{
		{"number type", tradeFile, price, `"type": "integer"`, `"type": "number"`, "got type number"},
		{"type list", tradeFile, price, `"type": "integer"`, `"type": ["integer", "null"]`, "got type [integer null]"},
		{"no type", tradeFile, price, `"type": "integer",`, ``, "got type <nil>"},
		{"fractional bound", tradeFile, price, `"minimum": 1`, `"minimum": 1.0`, "not an integer"},
		{"no x-om-type", tradeFile, price, "9223372036854775807,\n          \"x-om-type\": \"int64\"", "9223372036854775807", "x-om-type must be"},
		{"unknown x-om-type", tradeFile, price, `"int64"`, `"int32"`, "x-om-type must be"},
		{"no bound", tradeFile, price, `"minimum": 1,`, ``, "needs minimum and maximum"},
		{"bound beyond x-om-type", tradeFile, price, `9223372036854775807`, `9223372036854775808`, "exceeds int64"},
		{"bound beyond int128", tradeFile, price, `9223372036854775807`, `170141183460469231731687303715884105728`, "within int128"},
		{"empty range", tradeFile, price, `"minimum": 1`, `"minimum": 9223372036854775808`, "is empty"},
		{"misspelled keyword", tradeFile, price, `"minimum"`, `"minimun"`, "keyword minimun is not supported"},
		{"open payload", tradeFile, `"payload": {`, "\"additionalProperties\": false,", "", "additionalProperties to false"},
		{"open envelope", envelopeFile, `"required"`, `"additionalProperties": false`, `"additionalProperties": true`, "additionalProperties to false"},
		{"no required list", tradeFile, `"$defs"`, `"required": [`, `"title": "x", "enum": [`, "must state required"},
		{"undefined required", tradeFile, `"$defs"`, `"qty_units"`, `"quantity"`, "required property quantity is not defined"},
		{"name and $id differ", tradeFile, `"$id"`, `trade.executed.v1`, `trade.executed.v2`, "$id must be"},
		{"name and const differ", tradeFile, `"schema"`, `trade.executed.v1`, `trade.executed.v2`, "const must be"},
		{"wrong dialect", tradeFile, `"$schema"`, `2020-12`, `2019-09`, "$schema must be"},
		{"broken $ref", tradeFile, price, `"type": "integer"`, `"$ref": "#/$defs/missing"`, "no such definition"},
		{"cyclic $ref", tradeFile, `"opaque_id": {`, `"type": "string"`, `"$ref": "#/$defs/opaque_id"`, "broken or cyclic"},
		{"no envelope", tradeFile, ``, `"$ref": "envelope.v1.schema.json"`, `"$ref": "#/$defs/payload"`, "must $ref an envelope"},
		{"unknown envelope field", tradeFile, `"properties"`, `"payload":`, `"playload":`, "property playload does not exist"},
		{"capital in a property", tradeFile, price, `price_ticks`, `priceTicks`, "not a canonical key"},
		{"duplicate key", tradeFile, price, `"minimum": 1,`, `"minimum": 1, "minimum": 2,`, "duplicate key"},
		{"invalid pattern", tradeFile, `"opaque_id": {`, `^[!-~]+$`, `^[!-~+$`, "not a valid 2020-12 schema"},
		{"negative length", tradeFile, `"opaque_id": {`, `"minLength": 1`, `"minLength": -1`, "not a valid 2020-12 schema"},
		{"truncated file", tradeFile, ``, `{`, ``, tradeFile},
	} {
		t.Run(tt.name, func(t *testing.T) {
			dir := copyContracts(t)
			replace(t, dir, tt.file, tt.anchor, tt.old, tt.new)
			code, out := invoke("check", dir)
			expect(t, code, out, 1, tt.want)
		})
	}
}

func TestCheckFindsSampleDefects(t *testing.T) {
	for _, tt := range []struct {
		name   string
		damage func(t *testing.T, dir string)
		want   string
	}{
		{"changed sample", func(t *testing.T, dir string) { replace(t, dir, canonical, "", "SIM-8871", "SIM-8872") }, "manifest says"},
		{"changed hash", func(t *testing.T, dir string) { replace(t, dir, manifestFile, "", "cae1ea94", "cae1ea95") }, "manifest says cae1ea95"},
		{"unlisted sample", func(t *testing.T, dir string) { write(t, dir, "samples/extra.json", "{}") }, "extra.json: not listed"},
		{"missing sample", func(t *testing.T, dir string) { os.Remove(filepath.Join(dir, canonical)) }, "missing or listed twice"},
		{"wrong layer", func(t *testing.T, dir string) {
			replace(t, dir, manifestFile, "invalid.business-date-impossible.json", `"semantic"`, `"schema"`)
		}, `rejected by "semantic", want "schema"`},
		{"unknown layer", func(t *testing.T, dir string) {
			replace(t, dir, manifestFile, "invalid.business-date-impossible.json", `"semantic"`, `"other"`)
		}, "do not form a valid pair"},
		{"invalid sample called valid", func(t *testing.T, dir string) {
			replace(t, dir, manifestFile, "invalid.zero-quantity.json", `"invalid",
      "rejected_by": "schema"`, `"valid",
      "rejected_by": null`)
		}, `rejected by "schema", want ""`},
		{"unknown manifest field", func(t *testing.T, dir string) { replace(t, dir, manifestFile, "", `"reason"`, `"why"`) }, "unknown field"},
		{"label", func(t *testing.T, dir string) { replace(t, dir, manifestFile, "", "SYNTHETIC_REFERENCE", "REAL") }, "label must be"},
		{"canonical file with a newline", func(t *testing.T, dir string) {
			text := read(t, dir, canonical)
			write(t, dir, canonical, text+"\n")
			replace(t, dir, manifestFile, "", hash(text), hash(text+"\n"))
		}, "E_JSON_NOT_CANONICAL"},
		{"schema without a sample", func(t *testing.T, dir string) {
			name := "onemarket.trade.busted.v1.schema.json"
			write(t, dir, name, strings.ReplaceAll(read(t, dir, tradeFile), "trade.executed", "trade.busted"))
		}, "no canonical valid sample for onemarket.trade.busted.v1.schema.json"},
	} {
		t.Run(tt.name, func(t *testing.T) {
			dir := copyContracts(t)
			tt.damage(t, dir)
			code, out := invoke("check", dir)
			expect(t, code, out, 1, tt.want)
		})
	}
}

func hash(s string) string { return fmt.Sprintf("%x", sha256.Sum256([]byte(s))) }

func TestCheckNeverPassesOnNothing(t *testing.T) {
	noSchemas := t.TempDir()
	noSamples := copyContracts(t)
	if err := os.RemoveAll(filepath.Join(noSamples, "samples")); err != nil {
		t.Fatal(err)
	}
	emptySamples := copyContracts(t)
	if err := os.RemoveAll(filepath.Join(emptySamples, "samples")); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(filepath.Join(emptySamples, "samples"), 0o755); err != nil {
		t.Fatal(err)
	}
	write(t, emptySamples, manifestFile, `{"label":"SYNTHETIC_REFERENCE","samples":[]}`)
	for _, tt := range []struct{ dir, want string }{
		{noSchemas, "no schemas found"},
		{noSamples, "manifest.json"},
		{emptySamples, "has 0 and 0"},
		{filepath.Join(noSchemas, "missing"), "no such file"},
	} {
		code, out := invoke("check", tt.dir)
		expect(t, code, out, 1, tt.want)
	}
	misnamed := copyContracts(t)
	write(t, misnamed, "onemarket.trade.schema.json", "{}")
	code, out := invoke("check", misnamed)
	expect(t, code, out, 1, "not a schema file name")
}

func TestCompatAllowsOnlyOptionalAdditions(t *testing.T) {
	const (
		price    = `"price_ticks": {`
		optional = `"note": { "type": "string", "maxLength": 8 },`
	)
	for _, tt := range []struct{ name, file, anchor, old, new, want string }{
		{"no change", tradeFile, "", `"title": "`, `"title": "New: `, ""},
		{"optional payload field", tradeFile, `"payload": {
      "type"`, `"properties": {`, `"properties": {` + optional, ""},
		{"optional envelope field", envelopeFile, "", `"properties": {`, `"properties": {` + optional, ""},
		{"new required field", tradeFile, `"$defs"`, `"trade_id",`, `"trade_id", "note",`, "/note: BREAKING newly required"},
		{"optional becomes required", envelopeFile, "", "\"source\",\n", "\"source\",\n    \"note\",\n", "optional property became required"},
		{"required becomes optional", tradeFile, `"$defs"`, `"trade_id",`, ``, "/trade_id: BREAKING no longer required"},
		{"removal", tradeFile, `"sell_order_id": {`, `"price_ticks"`, `"price_tick"`, "/price_ticks: BREAKING removal"},
		{"unit change by renaming", tradeFile, price, `"qty_units": {`, `"qty_lots": {`, "/qty_units: BREAKING removal"},
		{"type", tradeFile, price, `"type": "integer"`, `"type": "string"`, "BREAKING type: type changed"},
		{"x-om-type", tradeFile, price, `"int64"`, `"int128"`, "BREAKING type: x-om-type changed"},
		{"meaning", tradeFile, price, `Integer ticks`, `Integer half-ticks`, "BREAKING meaning: description changed"},
		{"narrower range", tradeFile, price, `"minimum": 1`, `"minimum": 2`, "BREAKING range: minimum changed"},
		{"wider range", tradeFile, price, `"minimum": 1`, `"minimum": 0`, "BREAKING range: minimum changed"},
		{"length", tradeFile, `"opaque_id": {`, `64`, `65`, "BREAKING range: maxLength changed"},
		{"pattern", tradeFile, `"opaque_id": {`, `^[!-~]+$`, `^[ -~]+$`, "BREAKING pattern: pattern changed"},
		{"new enum", tradeFile, `"opaque_id": {`, `"minLength": 1`, `"minLength": 1, "enum": ["A"]`, "BREAKING enum: enum changed"},
		{"const", tradeFile, "", `"const": "onemarket.trade.executed.v1"`, `"const": "other"`, "BREAKING enum: const changed"},
		{"opened object", tradeFile, `"$defs"`, `"additionalProperties": false`, `"additionalProperties": true`, "BREAKING openness"},
		{"shared definition", envelopeFile, `"$defs"`, `"maxLength": 36`, `"maxLength": 37`, "/event_id: BREAKING range"},
		{"inlined reference", tradeFile, `"trade_id": {`, `"$ref": "#/$defs/opaque_id"`, `"type": "string"`, "BREAKING structure"},
		{"unknown keyword", tradeFile, price, `"minimum": 1`, `"minimum": 1, "multipleOf": 5`, "BREAKING other: multipleOf"},
	} {
		t.Run(tt.name, func(t *testing.T) {
			old, new := copyContracts(t), copyContracts(t)
			if tt.name == "optional becomes required" {
				replace(t, old, envelopeFile, "", `"properties": {`, `"properties": {`+optional)
				replace(t, new, envelopeFile, "", `"properties": {`, `"properties": {`+optional)
			}
			replace(t, new, tt.file, tt.anchor, tt.old, tt.new)
			code, out := invoke("compat", old, new)
			if tt.want == "" {
				expect(t, code, out, 0, "ok")
			} else {
				expect(t, code, out, 1, tt.want)
			}
		})
	}
}

// Changing the values of an existing enum is breaking in both directions.
func TestCompatEnumValues(t *testing.T) {
	for _, values := range []string{`["A"]`, `["A", "B", "C"]`, `["B", "A"]`} {
		old, new := copyContracts(t), copyContracts(t)
		replace(t, old, tradeFile, `"opaque_id": {`, `"minLength": 1`, `"minLength": 1, "enum": ["A", "B"]`)
		replace(t, new, tradeFile, `"opaque_id": {`, `"minLength": 1`, `"minLength": 1, "enum": `+values)
		code, out := invoke("compat", old, new)
		expect(t, code, out, 1, "BREAKING enum: enum changed")
	}
}

func TestCompatFiles(t *testing.T) {
	old, new := copyContracts(t), copyContracts(t)
	replace(t, new, envelopeFile, "", `"maxLength": 64`, `"maxLength": 65`)
	// The change is in another file, reached through $ref.
	code, out := invoke("compat", filepath.Join(old, tradeFile), filepath.Join(new, tradeFile))
	expect(t, code, out, 1, "/source: BREAKING range")

	code, out = invoke("compat", filepath.Join(old, tradeFile), filepath.Join(old, envelopeFile))
	expect(t, code, out, 1, "different schemas or major versions")
	code, out = invoke("compat", old, filepath.Join(new, tradeFile))
	expect(t, code, out, 1, "two files or two directories")

	// A new major version may appear, but the old file must stay.
	next := copyContracts(t)
	v2 := strings.ReplaceAll(read(t, next, tradeFile), "executed.v1", "executed.v2")
	write(t, next, strings.Replace(tradeFile, "v1", "v2", 1), strings.ReplaceAll(v2, `"minimum": 1,`, `"minimum": 0,`))
	code, out = invoke("compat", old, next)
	expect(t, code, out, 0, "ok")
	if err := os.Remove(filepath.Join(next, tradeFile)); err != nil {
		t.Fatal(err)
	}
	code, out = invoke("compat", old, next)
	expect(t, code, out, 1, "an old major version must stay")
}
