package main

import (
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"slices"
)

// compat applies ADR-0002 section 8. Within a major version only a new optional
// property may appear; every other difference is breaking. The rule is an
// allowlist, so a keyword nobody thought of is breaking too.
//
// Both arguments are schema files or both are contracts/events directories.
// References resolve in the directory of each side.
func compat(oldPath, newPath string) (string, []string) {
	oldInfo, err := os.Stat(oldPath)
	if err != nil {
		return "", []string{err.Error()}
	}
	newInfo, err := os.Stat(newPath)
	if err != nil {
		return "", []string{err.Error()}
	}
	if oldInfo.IsDir() != newInfo.IsDir() {
		return "", []string{"compare two files or two directories"}
	}
	oldDir, newDir := oldPath, newPath
	if !oldInfo.IsDir() {
		oldDir, newDir = filepath.Dir(oldPath), filepath.Dir(newPath)
	}
	oldSet, err := loadSchemas(oldDir)
	if err != nil {
		return "", []string{"old: " + err.Error()}
	}
	newSet, err := loadSchemas(newDir)
	if err != nil {
		return "", []string{"new: " + err.Error()}
	}
	d := &differ{old: oldSet, new: newSet}
	names := oldSet.names()
	if !oldInfo.IsDir() {
		name := filepath.Base(oldPath)
		if oldSet[name] == nil || newSet[filepath.Base(newPath)] == nil {
			return "", []string{"not a schema file"}
		}
		if filepath.Base(newPath) != name {
			return "", []string{fmt.Sprintf("%s and %s are different schemas or major versions; nothing to compare", name, filepath.Base(newPath))}
		}
		names = []string{name}
	}
	for _, name := range names {
		if newSet[name] == nil {
			d.breaking(name, "removal", "schema file is gone; an old major version must stay")
			continue
		}
		d.compare(name, side{name, oldSet[name]}, side{name, newSet[name]}, 0)
	}
	return fmt.Sprintf("%d schemas compared, %d optional properties added", len(names), d.added), d.findings
}

type differ struct {
	old, new schemaSet
	added    int
	findings []string
}

// side is a schema and the file that its references resolve in.
type side struct {
	file   string
	schema node
}

func (d *differ) breaking(where, class, format string, args ...any) {
	d.findings = append(d.findings, fmt.Sprintf("%s: BREAKING %s: %s", where, class, fmt.Sprintf(format, args...)))
}

// classes names the kind of change for the report. It does not decide anything.
var classes = map[string]string{
	"type": "type", "x-om-type": "type", "const": "enum", "enum": "enum", "pattern": "pattern", "format": "pattern",
	"minimum": "range", "maximum": "range", "minLength": "range", "maxLength": "range", "minItems": "range", "maxItems": "range",
	"description": "meaning", "additionalProperties": "openness",
}

func (d *differ) compare(where string, old, new side, depth int) {
	if depth > maxNesting {
		d.breaking(where, "structure", "recursive or too deep to compare")
		return
	}
	for _, word := range union(old.schema, new.schema) {
		before, after := old.schema[word], new.schema[word]
		switch word {
		case "title", "$defs":
			// A title labels the file. Definitions count where they are used.
		case "$ref":
			d.references(where, old, new, depth)
		case "properties":
			d.properties(where, old, new, depth)
		case "required":
			d.required(where, object(old.schema["properties"]), before, after)
		case "items":
			d.child(where+"/items", old, new, before, after, depth)
		default:
			if !reflect.DeepEqual(before, after) {
				class := classes[word]
				if class == "" {
					class = "other"
				}
				d.breaking(where, class, "%s changed from %v to %v", word, show(before), show(after))
			}
		}
	}
}

func union(a, b node) []string {
	keys := append(sortedKeys(a), sortedKeys(b)...)
	slices.Sort(keys)
	return slices.Compact(keys)
}

func show(v any) string {
	if v == nil {
		return "absent"
	}
	return fmt.Sprintf("%q", fmt.Sprint(v))
}

func (d *differ) child(where string, old, new side, before, after any, depth int) {
	a, ok1 := before.(node)
	b, ok2 := after.(node)
	if !ok1 || !ok2 {
		d.breaking(where, "structure", "present on one side only")
		return
	}
	d.compare(where, side{old.file, a}, side{new.file, b}, depth+1)
}

// references compares what the two references point at. Renaming a definition is
// harmless; changing its content is not.
func (d *differ) references(where string, old, new side, depth int) {
	a, ok1 := old.schema["$ref"].(string)
	b, ok2 := new.schema["$ref"].(string)
	if !ok1 || !ok2 {
		d.breaking(where, "structure", "$ref changed from %v to %v", show(old.schema["$ref"]), show(new.schema["$ref"]))
		return
	}
	before, beforeFile, err := d.old.resolve(old.file, a)
	if err != nil {
		d.breaking(where, "structure", "old %v", err)
		return
	}
	after, afterFile, err := d.new.resolve(new.file, b)
	if err != nil {
		d.breaking(where, "structure", "new %v", err)
		return
	}
	d.compare(where, side{beforeFile, before}, side{afterFile, after}, depth+1)
}

func (d *differ) properties(where string, old, new side, depth int) {
	before, after := object(old.schema["properties"]), object(new.schema["properties"])
	required, _ := new.schema["required"].([]any)
	for _, name := range union(before, after) {
		path := where + "/" + name
		switch {
		case after[name] == nil:
			d.breaking(path, "removal", "property is gone")
		case before[name] == nil && !slices.Contains(required, any(name)):
			d.added++
		case before[name] != nil:
			d.child(path, old, new, before[name], after[name], depth)
		}
	}
}

// required reports every difference as a set. A new required property is
// reported here, not by properties.
func (d *differ) required(where string, known node, before, after any) {
	was, _ := before.([]any)
	is, _ := after.([]any)
	for _, name := range is {
		if !slices.Contains(was, name) {
			kind := "new property is required"
			if text, _ := name.(string); known[text] != nil {
				kind = "optional property became required"
			}
			d.breaking(fmt.Sprintf("%s/%v", where, name), "newly required", "%s", kind)
		}
	}
	for _, name := range was {
		if !slices.Contains(is, name) {
			d.breaking(fmt.Sprintf("%s/%v", where, name), "no longer required", "consumers rely on it being present")
		}
	}
}
