package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"unicode/utf8"
)

const (
	dialect      = "https://json-schema.org/draft/2020-12/schema"
	idBase       = "https://schemas.onemarket.invalid/events/"
	schemaSuffix = ".schema.json"
	maxNesting   = 64
)

// schemaFile matches envelope.v1.schema.json and
// onemarket.<context>.<event>.v1.schema.json.
var schemaFile = regexp.MustCompile(`^(envelope|onemarket\.[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*)\.v([1-9][0-9]*)\.schema\.json$`)

var integerText = regexp.MustCompile(`^-?(0|[1-9][0-9]*)$`)

type node = map[string]any

// schemaSet maps a file name to its parsed schema.
type schemaSet map[string]node

func (s schemaSet) names() []string { return sortedKeys(s) }

func sortedKeys[V any](m map[string]V) []string {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	slices.Sort(keys)
	return keys
}

// loadSchemas reads every *.schema.json in dir. Any other JSON file directly in
// dir is an error, so a misnamed schema is not ignored.
func loadSchemas(dir string) (schemaSet, error) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return nil, err
	}
	set := schemaSet{}
	for _, e := range entries {
		name := e.Name()
		if e.IsDir() || !strings.HasSuffix(name, ".json") {
			continue
		}
		if !schemaFile.MatchString(name) {
			return nil, fmt.Errorf("%s: not a schema file name", name)
		}
		raw, err := os.ReadFile(filepath.Join(dir, name))
		if err != nil {
			return nil, err
		}
		doc, err := decode(raw)
		if err != nil {
			return nil, fmt.Errorf("%s: %w", name, err)
		}
		root, ok := doc.(node)
		if !ok {
			return nil, fmt.Errorf("%s: not an object", name)
		}
		set[name] = root
	}
	if len(set) == 0 {
		return nil, fmt.Errorf("%s: no schemas found", dir)
	}
	return set, nil
}

// decode reads JSON and keeps every number as json.Number. Schemas are not
// OM-CJSON/1, because their keywords contain $ and capitals, but duplicate keys,
// invalid UTF-8 and fractional numbers are still errors.
func decode(raw []byte) (any, error) {
	if !utf8.Valid(raw) {
		return nil, errors.New("invalid UTF-8")
	}
	d := json.NewDecoder(bytes.NewReader(raw))
	d.UseNumber()
	v, err := decodeValue(d, 0)
	if err != nil {
		return nil, err
	}
	if _, err := d.Token(); err != io.EOF {
		return nil, errors.New("trailing data")
	}
	return v, nil
}

func decodeValue(d *json.Decoder, depth int) (any, error) {
	if depth > maxNesting {
		return nil, errors.New("nested too deeply")
	}
	token, err := d.Token()
	if err != nil {
		return nil, err
	}
	switch t := token.(type) {
	case json.Number:
		if !integerText.MatchString(t.String()) {
			return nil, fmt.Errorf("number %s is not an integer", t)
		}
		return t, nil
	case json.Delim:
		if t == '[' {
			items := []any{}
			for d.More() {
				v, err := decodeValue(d, depth+1)
				if err != nil {
					return nil, err
				}
				items = append(items, v)
			}
			_, err := d.Token()
			return items, err
		}
		object := node{}
		for d.More() {
			key, err := d.Token()
			if err != nil {
				return nil, err
			}
			name := key.(string) // the decoder guarantees it
			if _, dup := object[name]; dup {
				return nil, fmt.Errorf("duplicate key %q", name)
			}
			if object[name], err = decodeValue(d, depth+1); err != nil {
				return nil, err
			}
		}
		_, err := d.Token()
		return object, err
	}
	return token, nil // string, bool or nil
}

// resolve returns the schema that ref names when used inside file, and the file
// it lives in. Only "<file>.schema.json", "#/$defs/<name>" and their combination
// are supported.
func (s schemaSet) resolve(file, ref string) (node, string, error) {
	target, fragment, hasFragment := strings.Cut(ref, "#")
	if target == "" {
		target = file
	}
	root, ok := s[target]
	if !ok {
		return nil, "", fmt.Errorf("$ref %q: no such schema file", ref)
	}
	if !hasFragment {
		return root, target, nil
	}
	name, ok := strings.CutPrefix(fragment, "/$defs/")
	defs, _ := root["$defs"].(node)
	def, found := defs[name].(node)
	if !ok || !found {
		return nil, "", fmt.Errorf("$ref %q: no such definition", ref)
	}
	return def, target, nil
}
