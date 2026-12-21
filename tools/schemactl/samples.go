package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/santhosh-tekuri/jsonschema/v6"

	"onemarket/go/common/envelope"
)

// Validation layers, in the order of ADR-0002 section 8.
const (
	lexical  = "lexical"
	schema   = "schema"
	semantic = "semantic"
)

type manifest struct {
	Label   string `json:"label"`
	Samples []struct {
		File       string `json:"file"`
		Expect     string `json:"expect"`
		Error      *string
		RejectedBy *string `json:"rejected_by"`
		Reason     string  `json:"reason"`
		SHA256     string  `json:"sha256"`
	} `json:"samples"`
}

func loadManifest(path string) (manifest, error) {
	var m manifest
	raw, err := os.ReadFile(path)
	if err != nil {
		return m, err
	}
	if _, err := decode(raw); err != nil { // duplicate keys and trailing data
		return m, err
	}
	d := json.NewDecoder(bytes.NewReader(raw))
	d.DisallowUnknownFields()
	return m, d.Decode(&m)
}

// checkSamples requires each sample to have its recorded hash and to be accepted,
// or rejected first by exactly the layer that the manifest names.
func checkSamples(dir string, set schemaSet, compiled map[string]*jsonschema.Schema) (string, []string) {
	var findings []string
	report := func(where, format string, args ...any) {
		findings = append(findings, "samples/"+where+": "+fmt.Sprintf(format, args...))
	}
	m, err := loadManifest(filepath.Join(dir, "manifest.json"))
	if err != nil {
		report("manifest.json", "%v", err)
		return "", findings
	}
	if m.Label != "SYNTHETIC_REFERENCE" {
		report("manifest.json", "label must be SYNTHETIC_REFERENCE")
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		report("", "%v", err)
		return "", findings
	}
	unlisted := map[string]bool{}
	for _, e := range entries {
		if name := e.Name(); name != "manifest.json" && !strings.HasPrefix(name, ".") {
			unlisted[name] = true
		}
	}

	valid, invalid := 0, 0
	canonicalFor := map[string]bool{}
	for _, s := range m.Samples {
		if !unlisted[s.File] {
			report(s.File, "listed, but missing or listed twice")
			continue
		}
		delete(unlisted, s.File)
		raw, err := os.ReadFile(filepath.Join(dir, s.File))
		if err != nil {
			report(s.File, "%v", err)
			continue
		}
		if sum := fmt.Sprintf("%x", sha256.Sum256(raw)); sum != s.SHA256 {
			report(s.File, "sha256 is %s, manifest says %s", sum, s.SHA256)
		}
		want := ""
		switch {
		case s.Expect == "valid" && s.RejectedBy == nil:
			valid++
		case s.Expect == "invalid" && s.RejectedBy != nil && (*s.RejectedBy == lexical || *s.RejectedBy == schema || *s.RejectedBy == semantic):
			want = *s.RejectedBy
			invalid++
		default:
			report(s.File, "expect and rejected_by do not form a valid pair")
			continue
		}
		if strings.HasPrefix(s.File, "valid.") != (want == "") {
			report(s.File, "file name contradicts expect")
		}
		event, got, err := validate(raw, strings.HasSuffix(s.File, ".canonical.json"), compiled)
		if (s.Error == nil) != (want == "") || (s.Error != nil && !strings.HasPrefix(*s.Error, "E_")) {
			report(s.File, "error contradicts expect")
		}
		if got != want {
			report(s.File, "rejected by %q, want %q: %v", got, want, err)
		}
		if got == "" && strings.HasSuffix(s.File, ".canonical.json") {
			canonicalFor[event+schemaSuffix] = true
		}
	}
	for _, name := range sortedKeys(unlisted) {
		report(name, "not listed in manifest.json")
	}
	if valid == 0 || invalid == 0 {
		report("manifest.json", "needs at least one valid and one invalid sample, has %d and %d", valid, invalid)
	}
	for _, name := range set.names() {
		if !strings.HasPrefix(name, "envelope.") && !canonicalFor[name] {
			report("manifest.json", "no canonical valid sample for %s", name)
		}
	}
	return fmt.Sprintf("%d valid and %d invalid samples", valid, invalid), findings
}

// validate runs the three layers in order. It returns the schema field and the
// first layer that rejects raw, or "" for that layer if raw is accepted.
func validate(raw []byte, canonical bool, compiled map[string]*jsonschema.Schema) (event, layer string, err error) {
	value, err := envelope.DecodeBytes(raw, canonical)
	if err != nil {
		return "", lexical, err
	}
	instance, err := jsonschema.UnmarshalJSON(bytes.NewReader(raw))
	if err != nil {
		return "", lexical, err
	}
	// The envelope comes first, so that a bad schema name is reported as such.
	field, _ := value.Get("schema")
	event, _ = field.Text()
	composite, known := compiled[event+schemaSuffix]
	if !known {
		for _, name := range sortedKeys(compiled) {
			if strings.HasPrefix(name, "envelope.") {
				if err := compiled[name].Validate(instance); err != nil {
					return event, schema, err
				}
			}
		}
		return event, schema, fmt.Errorf("no schema for %q", event)
	}
	if err := composite.Validate(instance); err != nil {
		return event, schema, err
	}
	if err := envelope.CheckSemantics(value); err != nil {
		return event, semantic, err
	}
	return event, "", nil
}
