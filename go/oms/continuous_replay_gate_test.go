package oms

import (
	"bytes"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

// The wrapper only counts complete frames and optionally faults at EOF.
// Every decision, including the sequence echo, comes from the real binary.
func replayGateProbe(t *testing.T, fault string) (string, func(...int)) {
	t.Helper()
	bin := t.TempDir()
	real, err := filepath.Abs(portfolioBin)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(filepath.Join(real, "exchange_sim"), filepath.Join(bin, "exchange_sim")); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(filepath.Join(bin, "risk_gateway"), 0700); err != nil {
		t.Fatal(err)
	}
	log := filepath.Join(bin, "frames")
	t.Setenv("TEST_REAL_GATE", filepath.Join(real, "risk_gateway", "risk-gateway"))
	t.Setenv("TEST_GATE_LOG", log)
	t.Setenv("TEST_GATE_FAULT", fault)
	script := `#!/bin/sh
printf 'start ' >> "$TEST_GATE_LOG"
{
  n=0
  while IFS= read -r frame; do
    n=$((n+1))
    printf '%s\n' "$frame"
  done
  printf '%s\n' "$n" >> "$TEST_GATE_LOG"
} | "$TEST_REAL_GATE" "$@" || exit $?
case "$TEST_GATE_FAULT" in
  trailing) printf 'unexpected\n' ;;
  nonzero) exit 19 ;;
esac
`
	if err := os.WriteFile(filepath.Join(bin, "risk_gateway", "risk-gateway"), []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	return bin, func(counts ...int) {
		t.Helper()
		var want strings.Builder
		for _, n := range counts {
			fmt.Fprintf(&want, "start %d\n", n)
		}
		got, err := os.ReadFile(log)
		if err != nil || string(got) != want.String() {
			t.Fatalf("risk frames per worker: got %q, want %q (%v)", got, want.String(), err)
		}
	}
}

// Alternate buyers and sellers to keep the balances bounded. With retries,
// only two requests per wave reach the child, regardless of the wave size.
func replayGateWaves(x int64, sizes []int, retries bool) []Wave {
	waves := make([]Wave, len(sizes))
	buyer, seller := "A", "B"
	for i, size := range sizes {
		for j := 0; j < size; j += 2 {
			if retries && j > 0 {
				waves[i].Requests = append(waves[i].Requests, waves[i].Requests[:2]...)
				continue
			}
			key := fmt.Sprintf("pair-%d-%d", i, j)
			waves[i].Requests = append(waves[i].Requests, newInstruction(buyer, key, "BUY", x),
				newInstruction(seller, key, "SELL", x))
			buyer, seller = seller, buyer
		}
	}
	return waves
}

func TestReplayGateBoundsAndFreshAppends(t *testing.T) {
	small := make([]int, 129)
	for i := range small {
		small[i] = 2
	}
	for _, tc := range []struct {
		name    string
		sizes   []int
		retries bool
		want    []int
	}{
		{"waveLimit", small, false, []int{256, 2}},
		{"frameLimit", []int{512, 512, 512, 512, 2}, false, []int{2048, 2}},
		{"rotateBeforeOversizedWave", []int{510, 510, 510, 510, 10}, true, []int{8, 2}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			cfg := opening(t)
			cfg.Step = 1000000000
			dir := filepath.Join(t.TempDir(), "archive")
			n := len(tc.sizes)
			w := replayGateWaves(cfg.Instruments[0], append(tc.sizes, 2, 2), tc.retries)
			prefix, err := submitWaves(dir, cfg, "GENESIS", w[:n]...)
			if err != nil {
				t.Fatal(err)
			}
			bin, check := replayGateProbe(t, "")
			var got []Acknowledgement
			err = RunContinuous(dir, fixture, bin, cfg, "GENESIS", w, func(a Acknowledgement) error {
				got = append(got, a)
				return nil
			})
			if err != nil || len(got) != n+2 || !reflect.DeepEqual(got[:n], prefix) {
				t.Fatal("changed prefix or missing appended receipts", err)
			}
			// The two uncommitted waves must each use their own fresh process.
			check(append(tc.want, 2, 2)...)
			again, err := submitWaves(dir, cfg, "GENESIS", w...)
			if err != nil || !reflect.DeepEqual(again, got) {
				t.Fatal("restart changed acknowledged data", err)
			}
		})
	}
}

func TestReplayGateLateFailure(t *testing.T) {
	cfg := opening(t)
	waves := replayGateWaves(cfg.Instruments[0], []int{2, 2, 2, 2}, false)
	dir := filepath.Join(t.TempDir(), "archive")
	prefix, err := submitWaves(dir, cfg, "GENESIS", waves[:3]...)
	if err != nil {
		t.Fatal(err)
	}
	head := prefix[2].Head
	for _, mode := range []string{"verify", "retryAndAppend", "stream", "rotation"} {
		for _, fault := range []string{"nonzero", "trailing"} {
			t.Run(mode+"-"+fault, func(t *testing.T) {
				path, prior, input, count := dir, head, []Wave(nil), 6
				if mode == "retryAndAppend" {
					prior, input = "GENESIS", waves
				}
				if mode == "rotation" {
					path = filepath.Join(t.TempDir(), "archive")
					input = replayGateWaves(cfg.Instruments[0], []int{512, 512, 512, 512, 2, 2}, true)
					if _, err := submitWaves(path, cfg, "GENESIS", input[:5]...); err != nil {
						t.Fatal(err)
					}
					prior, count = "GENESIS", 8
				}
				archive := func() map[string]string {
					entries, err := os.ReadDir(path)
					if err != nil {
						t.Fatal(err)
					}
					files := make(map[string]string, len(entries))
					for _, e := range entries {
						raw, err := os.ReadFile(filepath.Join(path, e.Name()))
						if err != nil {
							t.Fatal(err)
						}
						files[e.Name()] = string(raw)
					}
					return files
				}
				before := archive()
				bin, check := replayGateProbe(t, fault)
				var failure error
				if mode == "stream" {
					// Use the public stream API with its fixed paths rooted in
					// a private fixture tree. No readiness or input before EOF.
					root := t.TempDir()
					fixtures, err := filepath.Abs(fixture)
					if err != nil {
						t.Fatal(err)
					}
					for link, target := range map[string]string{"tests/fixtures/sim": fixtures, "build/release/cpp": bin} {
						dest := filepath.Join(root, link)
						if err := os.MkdirAll(filepath.Dir(dest), 0700); err != nil {
							t.Fatal(err)
						}
						if err := os.Symlink(target, dest); err != nil {
							t.Fatal(err)
						}
					}
					t.Chdir(root)
					var output bytes.Buffer
					failRead := func() ([]byte, error) {
						t.Fatal("stream read before successful replay")
						return nil, nil
					}
					failure = RunPortfolioStream(filepath.Join(fixtures, "portfolio.json"), path, prior, failRead, &output)
					if output.Len() != 0 {
						t.Fatal("premature stream output", output.String())
					}
				} else {
					failure = RunContinuous(path, fixture, bin, cfg, prior, input, func(Acknowledgement) error {
						t.Fatal("acknowledgement before successful replay")
						return nil
					})
				}
				want := "exit status 19"
				if fault == "trailing" {
					want = "unexpected risk gateway output"
				}
				if failure == nil || !strings.Contains(failure.Error(), want) {
					t.Fatal("did not fail on risk worker shutdown", failure)
				}
				check(count)
				if !reflect.DeepEqual(before, archive()) {
					t.Fatal("failed replay changed the archive")
				}
			})
		}
	}
}
