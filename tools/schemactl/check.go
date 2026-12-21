package main

import (
	"encoding/json"
	"fmt"
	"math"
	"path/filepath"
	"regexp"
	"slices"
	"strings"

	"github.com/santhosh-tekuri/jsonschema/v6"

	"onemarket/go/common/fixedpoint"
)

// check returns a summary and the findings for one contracts/events directory.
func check(dir string) (string, []string) {
	set, err := loadSchemas(dir)
	if err != nil {
		return "", []string{err.Error()}
	}
	c := &checker{set: set}
	for _, name := range set.names() {
		c.file(name)
	}
	compiled := c.compile()
	if len(c.findings) > 0 {
		return "", c.findings // sample results would be noise
	}
	counts, findings := checkSamples(filepath.Join(dir, "samples"), set, compiled)
	return fmt.Sprintf("%d schemas, %s", len(set), counts), findings
}

type checker struct {
	set      schemaSet
	findings []string
}

func (c *checker) report(where, format string, args ...any) {
	c.findings = append(c.findings, where+": "+fmt.Sprintf(format, args...))
}

// offline refuses to load anything that is not already in the set.
type offline struct{}

func (offline) Load(url string) (any, error) { return nil, fmt.Errorf("refusing to fetch %s", url) }

// compile validates every schema against the 2020-12 metaschema with a validator
// that shares no code with the profile checks below.
func (c *checker) compile() map[string]*jsonschema.Schema {
	compiler := jsonschema.NewCompiler()
	compiler.UseLoader(offline{})
	for _, name := range c.set.names() {
		if err := compiler.AddResource(idBase+name, c.set[name]); err != nil {
			c.report(name, "%v", err)
		}
	}
	compiled := map[string]*jsonschema.Schema{}
	for _, name := range c.set.names() {
		schema, err := compiler.Compile(idBase + name)
		if err != nil {
			c.report(name, "not a valid 2020-12 schema: %v", err)
			continue
		}
		compiled[name] = schema
	}
	return compiled
}

// file checks the rules that apply to a whole schema file.
func (c *checker) file(name string) {
	root := c.set[name]
	stem := strings.TrimSuffix(name, schemaSuffix)
	if root["$schema"] != dialect {
		c.report(name, "$schema must be %s", dialect)
	}
	if root["$id"] != idBase+name {
		c.report(name, "$id must be %s", idBase+name)
	}
	for _, def := range sortedKeys(object(root["$defs"])) {
		c.schema(name, "/$defs/"+def, object(root["$defs"])[def])
	}
	isEnvelope := strings.HasPrefix(name, "envelope.")
	c.schema(name, "", root)
	if isEnvelope {
		return
	}
	ref, _ := root["$ref"].(string)
	if !schemaFile.MatchString(ref) || !strings.HasPrefix(ref, "envelope.") {
		c.report(name, "an event schema must $ref an envelope schema file")
	}
	properties := object(root["properties"])
	if object(properties["schema"])["const"] != stem {
		c.report(name+"/properties/schema", "const must be %q", stem)
	}
	payload, ok := properties["payload"].(node)
	if !ok {
		c.report(name, "must constrain payload")
		return
	}
	if target, _ := c.follow(name, payload); target == nil || target["type"] != "object" || target["additionalProperties"] != false {
		c.report(name+"/properties/payload", "must be a closed object")
	}
}

// object returns v as an object, or an empty one that reads as "nothing here".
func object(v any) node {
	n, _ := v.(node)
	return n
}

// follow walks a chain of $ref. It returns nil if the chain is broken or cyclic.
func (c *checker) follow(file string, schema node) (node, string) {
	for range maxNesting {
		ref, ok := schema["$ref"].(string)
		if !ok {
			return schema, file
		}
		var err error
		if schema, file, err = c.set.resolve(file, ref); err != nil {
			return nil, ""
		}
	}
	return nil, ""
}

// keywords lists every keyword this tool understands. Anything else is an error:
// a misspelled keyword is silently ignored by JSON Schema, and compat can only
// judge what it knows.
var keywords = map[string][]string{
	"object":  {"properties", "required", "additionalProperties"},
	"array":   {"items", "minItems", "maxItems", "uniqueItems"},
	"string":  {"minLength", "maxLength", "pattern", "enum", "const"},
	"integer": {"minimum", "maximum", "x-om-type"},
	"boolean": {},
}

var (
	rootKeywords   = []string{"$schema", "$id", "$defs"}
	commonKeywords = []string{"title", "description", "type"}
	refKeywords    = []string{"title", "description", "$ref", "properties"}
)

// integerTypes are the ranges of x-om-type (ADR-0002 section 3).
var integerTypes = map[string][2]fixedpoint.Int128{
	"uint64": {fixedpoint.FromUint64(0), fixedpoint.FromUint64(math.MaxUint64)},
	"int64":  {fixedpoint.FromInt64(math.MinInt64), fixedpoint.FromInt64(math.MaxInt64)},
	"int128": {fixedpoint.MinInt128, fixedpoint.MaxInt128},
}

var propertyName = regexp.MustCompile(`^[a-z][a-z0-9_]{0,63}$`)

// schema checks one schema object and everything inside it. The only open object
// allowed is the payload slot of an envelope.
func (c *checker) schema(file, path string, v any) {
	where := file + path
	s, ok := v.(node)
	if !ok {
		c.report(where, "must be an object schema")
		return
	}
	kind, _ := s["type"].(string)
	typeWords, known := keywords[kind]
	ref, isRef := s["$ref"].(string)
	_, isConst := s["const"].(string)
	var allowed []string
	switch {
	case isRef:
		allowed = refKeywords
	case known:
		allowed = append(slices.Clone(commonKeywords), typeWords...)
	case isConst && s["type"] == nil:
		allowed = []string{"title", "description", "const"}
	default:
		c.report(where, "needs $ref, a string const, or one type out of %s; got type %v", strings.Join(sortedKeys(keywords), ", "), s["type"])
		return
	}
	if path == "" {
		allowed = append(slices.Clone(allowed), rootKeywords...)
	}
	for _, word := range sortedKeys(s) {
		if !slices.Contains(allowed, word) {
			c.report(where, "keyword %s is not supported here", word)
		}
	}
	properties, hasProperties := s["properties"].(node)
	for _, name := range sortedKeys(properties) {
		if !propertyName.MatchString(name) {
			c.report(where, "property name %q is not a canonical key", name)
		}
		c.schema(file, path+"/properties/"+name, properties[name])
	}
	if isRef {
		if _, _, err := c.set.resolve(file, ref); err != nil {
			c.report(where, "%v", err)
			return
		}
		target, _ := c.follow(file, s)
		if target == nil {
			c.report(where, "$ref %q is broken or cyclic", ref)
		}
		for _, name := range sortedKeys(properties) {
			if object(target["properties"])[name] == nil {
				c.report(where, "property %s does not exist in %s", name, ref)
			}
		}
		return
	}
	switch kind {
	case "object":
		if strings.HasPrefix(file, "envelope.") && path == "/properties/payload" && !hasProperties {
			return
		}
		if !hasProperties || s["additionalProperties"] != false {
			c.report(where, "object must list properties and set additionalProperties to false")
		}
		required, ok := s["required"].([]any)
		if !ok {
			c.report(where, "object must state required, even if it is empty")
		}
		for _, name := range required {
			if text, _ := name.(string); properties[text] == nil {
				c.report(where, "required property %v is not defined", name)
			}
		}
	case "array":
		c.schema(file, path+"/items", s["items"])
	case "integer":
		c.integer(where, s)
	case "string":
		if values, ok := s["enum"]; ok {
			list, _ := values.([]any)
			if len(list) == 0 || slices.ContainsFunc(list, func(v any) bool { _, ok := v.(string); return !ok }) {
				c.report(where, "enum must be a non-empty list of strings")
			}
		}
	}
}

// integer requires bounds inside the range of x-om-type. The schema layer then
// enforces that range too, because the validator compares integers exactly.
func (c *checker) integer(where string, s node) {
	name, _ := s["x-om-type"].(string)
	limits, ok := integerTypes[name]
	if !ok {
		c.report(where, "x-om-type must be %s, got %v", strings.Join(sortedKeys(integerTypes), ", "), s["x-om-type"])
		return
	}
	minimum, ok1 := bound(s["minimum"])
	maximum, ok2 := bound(s["maximum"])
	if !ok1 || !ok2 {
		c.report(where, "integer needs minimum and maximum within int128")
		return
	}
	if minimum.Cmp(limits[0]) < 0 || maximum.Cmp(limits[1]) > 0 || minimum.Cmp(maximum) > 0 {
		c.report(where, "range [%v, %v] is empty or exceeds %s", minimum, maximum, name)
	}
}

// bound reads a limit. It reports false if v is absent or does not fit int128.
func bound(v any) (fixedpoint.Int128, bool) {
	n, ok := v.(json.Number)
	if !ok {
		return fixedpoint.Int128{}, false
	}
	limit, err := fixedpoint.ParseInt128(n.String())
	return limit, err == nil
}
