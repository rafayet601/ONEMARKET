package main

import (
	"os"
	"testing"
)

func TestImmutableReport(t *testing.T) {
	path := t.TempDir() + "/report.json"
	first := []byte(`{"a":1}`)
	for i := 0; i < 2; i++ {
		if err := publish(path, first); err != nil {
			t.Fatal(err)
		}
	}
	if err := publish(path, []byte(`{"a":2}`)); err == nil {
		t.Fatal("overwrote existing report")
	}
	if b, err := os.ReadFile(path); err != nil || string(b) != string(first) {
		t.Fatal(err)
	}
}
