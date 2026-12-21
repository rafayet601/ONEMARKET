package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"

	"onemarket/go/oms"
)

const (
	opening = "tests/fixtures/sim/portfolio.json"
	bid     = `{"close":false,"kill":false,"requests":[{"account":"A","action":"BUY","automated":false,"instrument_id":123456,"key":"bid","price_ticks":1000,"qty_units":10,"target_order":0}]}`
	ask     = `{"close":true,"kill":false,"requests":[{"account":"B","action":"SELL","automated":false,"instrument_id":123456,"key":"ask","price_ticks":1000,"qty_units":10,"target_order":0}]}`
	ready   = "{\"ready\":\"GENESIS\"}\n"
)

func sessionArgs(t *testing.T) []string {
	t.Helper()
	t.Setenv("ONEMARKET_ENV", "SIM")
	t.Chdir("../..")
	root := t.TempDir()
	args := []string{opening, filepath.Join(root, "archive"), "GENESIS"}
	for i, wave := range []string{bid, ask} {
		name := filepath.Join(root, fmt.Sprintf("wave%d.json", i))
		if err := os.WriteFile(name, []byte(wave), 0600); err != nil {
			t.Fatal(err)
		}
		args = append(args, name)
	}
	return args
}

type replyWriter func([]byte) (int, error)

func (w replyWriter) Write(p []byte) (int, error) { return w(p) }

func assertUnlocked(t *testing.T, path string) {
	t.Helper()
	dir, err := os.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer dir.Close()
	if err := syscall.Flock(int(dir.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		t.Fatalf("archive still locked: %v", err)
	}
}

// Check cleanup while the output descriptor is still stalled. A separate
// watchdog unblocks the writer even if a regression bypasses the deadline.
func stalledReply(t *testing.T, args []string, afterReady bool) []byte {
	t.Helper()
	release := make(chan struct{}, 1)
	defer close(release)
	reply := make(chan []byte, 1)
	output := replyWriter(func(p []byte) (int, error) {
		if afterReady && string(p) == ready {
			return len(p), nil
		}
		select {
		case <-release:
			reply <- bytes.Clone(p)
			return len(p), nil
		case <-time.After(5 * time.Second):
			return 0, errors.New("client output exceeded test watchdog")
		}
	})
	input := strings.NewReader(`{"previous":"GENESIS","wave":` + bid + "}\n")
	if err := run(args, input, output, 100*time.Millisecond); !errors.Is(err, os.ErrDeadlineExceeded) {
		t.Fatalf("expected output timeout, got %v", err)
	}
	assertUnlocked(t, args[1])
	release <- struct{}{}
	select {
	case p := <-reply:
		return p
	case <-time.After(time.Second):
		t.Fatal("missing late reply")
		return nil
	}
}

func successfulReply(t *testing.T, args []string) []byte {
	t.Helper()
	var output bytes.Buffer
	if err := run(args, nil, &output, time.Second); err != nil {
		t.Fatal(err)
	}
	return output.Bytes()
}

func TestStalledFileAndReplayReplies(t *testing.T) {
	args := sessionArgs(t)
	first := stalledReply(t, args, false)
	record, err := os.ReadFile(filepath.Join(args[1], "00000001.json"))
	if err != nil {
		t.Fatal(err)
	}
	head := fmt.Sprintf("%x", sha256.Sum256(record))
	var receipt oms.Acknowledgement
	if err := json.Unmarshal(first, &receipt); err != nil || receipt.Head != head || receipt.Record.Live != 1 {
		t.Fatalf("bad committed receipt: %s (%v)", first, err)
	}
	// A timed-out retry must also stop before the second wave.
	if !bytes.Equal(stalledReply(t, args, false), first) || !bytes.Equal(successfulReply(t, args[:4]), first) {
		t.Fatal("file retry changed the original reply")
	}
	verify := []string{opening, args[1], head}
	if !bytes.Equal(stalledReply(t, verify, false), first) || !bytes.Equal(successfulReply(t, verify), first) {
		t.Fatal("same-head verification changed the original reply")
	}
	entries, err := os.ReadDir(args[1])
	if err != nil || len(entries) != 1 {
		t.Fatalf("unexpected records after timeout: %v (%v)", entries, err)
	}
	if batch := successfulReply(t, args); !bytes.HasPrefix(batch, first) || bytes.Count(batch, []byte("\n")) != 2 {
		t.Fatal("exact suffix retry failed to resume the interrupted batch")
	}
}

func TestStalledStreamReplies(t *testing.T) {
	args := sessionArgs(t)
	stream := []string{opening, args[1], "GENESIS", "--stream"}
	if got := stalledReply(t, stream, false); string(got) != ready {
		t.Fatalf("unexpected readiness frame: %s", got)
	}
	if entries, err := os.ReadDir(args[1]); err != nil || len(entries) != 0 {
		t.Fatalf("published before readiness: %v (%v)", entries, err)
	}
	var frame struct {
		Ack json.RawMessage `json:"ack"`
	}
	if err := json.Unmarshal(stalledReply(t, stream, true), &frame); err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(append(frame.Ack, '\n'), successfulReply(t, args[:4])) {
		t.Fatal("file recovery did not reproduce the streamed receipt")
	}
}

func TestBrokenAndShortFileReplies(t *testing.T) {
	// Use a real fd 1 in a child. A write to any other pipe does not
	// exercise the Go runtime's special handling of SIGPIPE on stdout.
	if len(os.Args) > 3 && os.Args[2] == "--" && os.Args[3] == "sessionctl" {
		os.Args = os.Args[3:]
		main()
		return
	}
	args := sessionArgs(t)
	reader, writer, err := os.Pipe()
	if err != nil {
		t.Fatal(err)
	}
	reader.Close()
	defer writer.Close()
	ctx, cancel := context.WithTimeout(t.Context(), 10*time.Second)
	defer cancel()
	child := []string{"-test.run=^" + t.Name() + "$", "--", "sessionctl"}
	cmd := exec.CommandContext(ctx, os.Args[0], append(child, args...)...)
	var stderr bytes.Buffer
	cmd.Stdout, cmd.Stderr = writer, &stderr
	var exit *exec.ExitError
	if err := cmd.Run(); !errors.As(err, &exit) || exit.ExitCode() != 1 || !strings.Contains(stderr.String(), "broken pipe") {
		t.Fatalf("closed reader: %v (%s)", err, &stderr)
	}
	assertUnlocked(t, args[1])
	if entries, err := os.ReadDir(args[1]); err != nil || len(entries) != 1 {
		t.Fatalf("expected one committed record after broken pipe: %v (%v)", entries, err)
	}
	short := replyWriter(func(p []byte) (int, error) { return len(p) - 1, nil })
	if err := run(args, nil, short, time.Second); !errors.Is(err, io.ErrShortWrite) {
		t.Fatalf("short write: %v", err)
	}
	assertUnlocked(t, args[1])
	// A one-wave retry would conflict if either failure advanced the batch.
	successfulReply(t, args[:4])
}
