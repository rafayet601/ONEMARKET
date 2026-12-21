// Command omsrun executes a synthetic session or verifies its recovery.
package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"onemarket/go/oms"
	"os"
	"strings"
	"unicode/utf8"
)

// encoding/json accepts repeated fields and case aliases by default.
// Reject ambiguous controls and identity keys before making any decisions.
func checkValue(d *json.Decoder, depth int, accountMap bool) error {
	if depth > 16 {
		return fmt.Errorf("batch nested too deeply")
	}
	v, err := d.Token()
	if err != nil {
		return err
	}
	switch v {
	case nil:
		return fmt.Errorf("null batch value")
	case json.Delim('{'):
		seen := map[string]bool{}
		for d.More() {
			key, err := d.Token()
			if err != nil {
				return err
			}
			name, ok := key.(string)
			if !ok {
				return fmt.Errorf("invalid batch key")
			}
			if !accountMap {
				name = strings.ToUpper(name)
			}
			if seen[name] {
				return fmt.Errorf("duplicate batch key %q", name)
			}
			seen[name] = true
			if err = checkValue(d, depth+1, depth == 0 && name == "ACCOUNTS"); err != nil {
				return err
			}
		}
		_, err = d.Token()
	case json.Delim('['):
		for d.More() {
			if err = checkValue(d, depth+1, false); err != nil {
				return err
			}
		}
		_, err = d.Token()
	}
	return err
}

func decodeBatch(r io.Reader, b *oms.Batch) error {
	const maxBytes = 4 << 20
	raw, err := io.ReadAll(io.LimitReader(r, maxBytes+1))
	if err != nil {
		return err
	}
	if len(raw) > maxBytes || !utf8.Valid(raw) {
		return fmt.Errorf("invalid batch encoding or size")
	}
	d := json.NewDecoder(bytes.NewReader(raw))
	d.UseNumber()
	if err = checkValue(d, 0, false); err != nil {
		return err
	}
	if _, err = d.Token(); err != io.EOF {
		return fmt.Errorf("trailing batch data")
	}
	d = json.NewDecoder(bytes.NewReader(raw))
	d.DisallowUnknownFields()
	return d.Decode(b)
}

func run() error {
	if len(os.Args) != 3 {
		return fmt.Errorf("usage: omsrun batch.json existing-directory")
	}
	f, err := os.Open(os.Args[1])
	if err != nil {
		return err
	}
	defer f.Close()
	var b oms.Batch
	if err = decodeBatch(f, &b); err != nil {
		return err
	}
	report, err := oms.RunBatch(os.Args[2], "tests/fixtures/sim/syn-book.r1.json", "build/release/cpp", b)
	if err != nil {
		return err
	}
	return json.NewEncoder(os.Stdout).Encode(report)
}
func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
