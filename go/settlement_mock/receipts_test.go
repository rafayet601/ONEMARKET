package settlement

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"

	"onemarket/go/internal/reference"
)

func receiptInput(t *testing.T, name string, c portfolioScenario, date string, legs ...Receipt) string {
	t.Helper()
	c.AsOf = date
	c.Receipts = append([]Receipt{}, legs...)
	data, err := reference.Canonical(delivery{name, c})
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(t.TempDir(), "delivery.json")
	if err = os.WriteFile(path, data, 0600); err != nil {
		t.Fatal(err)
	}
	return path
}

func TestReceiptArchiveScope(t *testing.T) {
	source, c := closedTwoLanes(t)
	baseline := receiptInput(t, "baseline", c, "2026-12-12")
	dir := t.TempDir()
	alias := filepath.Join(dir, "alias")
	if err := os.Symlink(source, alias); err != nil {
		t.Fatal(err)
	}
	tip := filepath.Join(dir, "receipts")
	refused := func(archive, inbox string, paths ...string) {
		t.Helper()
		if out, err := RunReceipts("../..", portfolioOpening, archive, c.Head, inbox, genesis, paths...); err == nil || out != nil {
			t.Fatal("untrusted source or destination accepted", archive, inbox, err)
		}
	}
	for _, path := range []string{source, filepath.Dir(source), filepath.Join(source, "child"), alias, filepath.Join(alias, "nested")} {
		refused(source, path, baseline)
	}
	refused(alias, tip, baseline)
	refused(source, tip)
	for _, env := range []string{"", "DEV", "PROD"} {
		t.Setenv("ONEMARKET_ENV", env)
		refused(source, tip, baseline)
	}
	t.Setenv("ONEMARKET_ENV", "SIM")
	if _, err := os.Stat(tip); !os.IsNotExist(err) {
		t.Fatal("unexpected destination creation")
	}
	if entries, err := os.ReadDir(source); err != nil || len(entries) != 2 {
		t.Fatal("portfolio directory changed", err)
	}
	if _, err := RunPortfolio("../..", portfolioOpening, source, c.Head, portfolioScenarioPath); err != nil {
		t.Fatal(err)
	}
	// Parent aliases are resolved once and the final component stays subject
	// to the shared archive primitive's symlink rejection.
	parent := filepath.Join(t.TempDir(), "parent")
	if err := os.Symlink(dir, parent); err != nil {
		t.Fatal(err)
	}
	ok, err := RunReceipts("../..", portfolioOpening, source, c.Head, filepath.Join(parent, "receipts"), genesis, baseline)
	if err != nil || ok == nil {
		t.Fatal(err)
	}
	dst := filepath.Join(dir, "indirect")
	if err = os.Symlink(tip, dst); err != nil {
		t.Fatal(err)
	}
	refused(source, dst, baseline)
}

func TestReceiptHistoryBoundsAndConflict(t *testing.T) {
	archive, c := closedTwoLanes(t)
	s, err := settlementSource("../..", portfolioOpening, archive, c.Head)
	if err != nil {
		t.Fatal(err)
	}
	first := delivery{"open", c}
	first.AsOf = s.cfg.Date
	first.Receipts = []Receipt{}
	if _, err := RunReceipts("../..", portfolioOpening, archive, c.Head, filepath.Join(t.TempDir(), "unused"), genesis, make([]string, maxDeliveries+1)...); err == nil {
		t.Fatal("oversized input list accepted")
	}
	for _, id := range []string{"", strings.Repeat("x", 65), "a b", "e/a", "a\n", "_first", "-first"} {
		row := first
		row.ID = id
		h := receiptHistory{source: s, seen: map[string]bool{}, legs: map[legKey]Receipt{}}
		if _, err := h.advance(row); err == nil {
			t.Errorf("invalid delivery identity %q", id)
		}
	}
	failed := c.Receipts[1]
	failed.Result = "FAILED"
	duplicates := make([]Receipt, maxDeliveryLegs)
	for i := range duplicates {
		duplicates[i] = c.Receipts[0]
	}
	for _, challenge := range [][]Receipt{nil, append(duplicates, c.Receipts[0]), {c.Receipts[1], failed}} {
		h := receiptHistory{source: s, seen: map[string]bool{}, legs: map[legKey]Receipt{}}
		if _, err := h.advance(first); err != nil {
			t.Fatal(err)
		}
		row := delivery{"test", c}
		row.Receipts = challenge
		if _, err := h.advance(row); err == nil {
			t.Fatal("bad batch accepted")
		}
	}
	tip := filepath.Join(t.TempDir(), "receipts")
	call := func(parent string, paths ...string) receiptAck {
		t.Helper()
		raw, err := RunReceipts("../..", portfolioOpening, archive, c.Head, tip, parent, paths...)
		if err != nil {
			t.Fatal(err)
		}
		var ack receiptAck
		if err = json.Unmarshal(raw, &ack); err != nil {
			t.Fatal(err)
		}
		return ack
	}
	ack := call(genesis, receiptInput(t, "open", c, first.AsOf), receiptInput(t, "Cash_1", c, c.AsOf, duplicates...),
		receiptInput(t, "stock-2", c, c.AsOf, failed))
	l := ack.Projection.State.Ledger
	if ack.Sequence != 3 || !l.Reconciled || l.Settled != 0 || len(l.Exceptions) != 2 || l.Exceptions[0].Reason != "LEG_FAILED" ||
		l.Positions[0].Settled != 100000 || l.Positions[0].Holdings[0].Settled != 0 {
		t.Fatal("single-leg transfer or missing exception", l)
	}
	override := receiptInput(t, "override", c, c.AsOf, c.Receipts[1])
	if raw, err := RunReceipts("../..", portfolioOpening, archive, c.Head, tip, ack.Head, override); err == nil || raw != nil {
		t.Fatal("a failed confirmation was overwritten")
	}
	if again := call(ack.Head); again.Head != ack.Head || again.Projection.Hash != ack.Projection.Hash {
		t.Fatal("failed write moved archive")
	}
}

// The generic archive crash suite probes file writes, syncs and links.
// Here the child has durably committed the batch but has not released
// its writer lock or returned the final acknowledgement to its caller.
func TestReceiptKillBeforeAcknowledgement(t *testing.T) {
	if args := flag.Args(); len(args) == 6 && args[0] == "receipt-writer" {
		s, err := settlementSource("../..", portfolioOpening, args[1], args[2])
		if err != nil {
			t.Fatal(err)
		}
		pair := make([]delivery, 2)
		for i, path := range args[4:] {
			if _, err = reference.Read(path, &pair[i]); err != nil {
				t.Fatal(err)
			}
		}
		err = reference.WithArchive(args[3], true, func(a *reference.Archive) error {
			if _, err := s.receive(a, genesis, pair); err != nil {
				return err
			}
			if _, err := fmt.Fprintln(os.Stdout, "committed"); err != nil {
				return err
			}
			_, e := io.ReadFull(os.Stdin, make([]byte, 1))
			return e
		})
		t.Fatal("writer unexpectedly returned", err)
	}
	archive, c := closedTwoLanes(t)
	inbox := filepath.Join(t.TempDir(), "receipts")
	start := receiptInput(t, "start", c, "2026-12-12")
	missing := receiptInput(t, "late", c, c.AsOf, c.Receipts[1])
	rest := receiptInput(t, "finish", c, c.AsOf, c.Receipts[3], c.Receipts[2], c.Receipts[0])
	exe, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(t.Context(), 20*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, exe, "-test.run=^TestReceiptKillBeforeAcknowledgement$", "--", "receipt-writer", archive, c.Head, inbox, start, missing)
	out, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	in, err := cmd.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	defer in.Close()
	cmd.Stderr = os.Stderr
	if err = cmd.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() {
		if cmd.ProcessState == nil {
			_ = cmd.Process.Kill()
			_ = cmd.Wait()
		}
	}()
	if line, e := bufio.NewReader(out).ReadString('\n'); e != nil || line != "committed\n" {
		t.Fatal("no durable prefix", line, e)
	}
	if err = cmd.Process.Kill(); err != nil {
		t.Fatal(err)
	}
	err = cmd.Wait()
	var exited *exec.ExitError
	if ctx.Err() != nil || !errors.As(err, &exited) || exited.Sys().(syscall.WaitStatus).Signal() != syscall.SIGKILL {
		t.Fatal("unexpected writer exit", err)
	}
	dangling := filepath.Join(inbox, ".pending-abandoned")
	if err = os.WriteFile(dangling, []byte("{"), 0600); err != nil {
		t.Fatal(err)
	}
	recover := func(folder string) []byte {
		t.Helper()
		b, err := RunReceipts("../..", portfolioOpening, archive, c.Head, folder, genesis, start, missing, rest)
		if err != nil {
			t.Fatal(err)
		}
		return b
	}
	original := recover(filepath.Join(t.TempDir(), "normal"))
	if !bytes.Equal(original, recover(inbox)) || !bytes.Equal(original, recover(inbox)) {
		t.Fatal("duplicate settlement after SIGKILL")
	}
	var ack receiptAck
	if err = json.Unmarshal(original, &ack); err != nil || ack.Sequence != 3 || ack.Projection.Hash != "dd5e0fb001ca6f2abaecd14b8d5df2ea7d7fd44d143cce542153b3cb50c06998" {
		t.Fatal("wrong terminal projection", err)
	}
	if _, err = os.Stat(dangling); err != nil {
		t.Fatal("recovery touched incomplete evidence", err)
	}
}
