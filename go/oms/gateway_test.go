package oms

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func TestBatchGateProtocol(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	binary := "../../build/release/cpp/risk_gateway/risk-gateway"
	if _, err := os.Stat(binary); os.IsNotExist(err) {
		t.Skip("make build required")
	}
	rule := setup(t).ruleID
	allow := rule + " BUY 1000 10 100 20000 5 10 100000 1 10000 0 1 1 1"
	deny := strings.Replace(allow, " 10000 ", " 9999 ", 1)
	run := func(frames string) (string, error) {
		cmd := exec.Command(binary, "--batch")
		cmd.Stdin = strings.NewReader(frames)
		raw, err := cmd.Output()
		return string(raw), err
	}
	got, err := run(allow + "\n" + deny + "\n")
	if err != nil || got != "1 "+allow+" "+rule+" ALLOW\n2 "+deny+" "+rule+" DENY\n" {
		t.Fatal(got, err)
	}
	for _, bad := range []string{allow, allow + " extra\n", allow + "\x00\n", strings.Repeat("x", 512) + "\n", "\n", strings.Repeat(allow+"\n", 2049)} {
		if _, err := run(bad); err == nil {
			t.Fatal("accepted malformed stream or too many frames")
		}
	}
}

func TestBatchGateFailsBeforeDispatch(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	for name, fault := range map[string]string{
		"trailing output": "echo unexpected",
		"failed exit":     "exit 3",
		"wrong sequence":  "seq=0",
		"wrong resources": "line=changed",
		"wrong rule":      "rule=changed",
		"premature exit":  "exit 0",
	} {
		t.Run(name, func(t *testing.T) {
			bin, dir := t.TempDir(), t.TempDir()
			child := filepath.Join(bin, "risk_gateway")
			if err := os.Mkdir(child, 0700); err != nil {
				t.Fatal(err)
			}
			before, after := fault, ""
			if name == "trailing output" || name == "failed exit" {
				before, after = "", fault
			}
			script := `#!/bin/sh
seq=0
while IFS= read -r line; do
  seq=$((seq + 1))
  rule=${line%% *}
  ` + before + `
  echo "$seq $line $rule ALLOW"
done
` + after + "\n"
			if err := os.WriteFile(filepath.Join(child, "risk-gateway"), []byte(script), 0700); err != nil {
				t.Fatal(err)
			}
			if _, err := RunBatch(dir, fixture+"syn-book.r1.json", bin, loadBatch(t)); err == nil {
				t.Fatal("accepted a faulty risk gateway")
			}
			if _, err := os.Stat(filepath.Join(dir, "intent.json")); err != nil {
				t.Fatal("never reached risk check", err)
			}
			for _, f := range []string{"receipts.json", "dispatched", "orders.json", "journal"} {
				if _, err := os.Stat(filepath.Join(dir, f)); !os.IsNotExist(err) {
					t.Fatal("published before risk verification", f)
				}
			}
		})
	}
}
