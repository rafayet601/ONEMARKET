package reference

import (
	"bufio"
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"testing"
	"time"
)

// Independent expected bytes keep the publication oracle outside the archive.
type archiveRow struct {
	Label    string `json:"label"`
	Revision int    `json:"revision"`
}

func rowDigest(i int) string {
	return Hash([]byte(fmt.Sprintf(`{"label":"SYNTHETIC_REFERENCE","revision":%d}`, i)))
}

func seedArchive(t *testing.T) (string, []string) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "archive")
	var receipts []string
	err := WithArchive(path, true, func(a *Archive) error {
		for i := 1; i <= 2; i++ {
			id, err := a.PutDigest(i, archiveRow{Label, i})
			if err != nil || id != rowDigest(i) {
				t.Fatalf("seed %d: receipt %q, error %v", i, id, err)
			}
			receipts = append(receipts, id)
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	return path, receipts
}

func checkRows(t *testing.T, path string, receipts []string) {
	t.Helper()
	err := WithArchive(path, false, func(a *Archive) error {
		if a.Count() != len(receipts) {
			t.Fatalf("recovered %d records, want %d", a.Count(), len(receipts))
		}
		for i, want := range receipts {
			var row archiveRow
			id, err := a.Get(i+1, &row)
			if err != nil || id != want || row != (archiveRow{Label, i + 1}) {
				t.Fatalf("revision %d: got %+v, %q, %v, want receipt %q", i+1, row, id, err, want)
			}
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
}

func retryThird(t *testing.T, path string, previous []string) {
	t.Helper()
	err := WithArchive(path, true, func(a *Archive) error {
		for attempt := 0; attempt < 2; attempt++ {
			id, err := a.PutDigest(3, archiveRow{Label, 3})
			if err != nil || id != rowDigest(3) || a.Count() != 3 {
				t.Fatalf("retry %d: digest %q, count %d, error %v", attempt, id, a.Count(), err)
			}
			if id, err := a.PutDigest(3, archiveRow{Label, 4}); id != "" || err == nil {
				t.Fatal("conflicting retry accepted")
			}
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	checkRows(t, path, append(previous, rowDigest(3)))
}

// Only a test binary can enter this helper. Its working directory contains
// the parent's temporary archive. No timers determine where publication stops.
func stopWriter(t *testing.T, point string) {
	pause := func(id string) {
		if _, err := fmt.Fprintln(os.Stdout, point, id); err != nil {
			t.Fatal(err)
		}
		_, err := io.ReadFull(os.Stdin, make([]byte, 1))
		t.Fatalf("writer unexpectedly resumed: %v", err)
	}
	err := WithArchive("archive", true, func(a *Archive) error {
		if point == "partial-write" {
			a.writeFile = func(f *os.File, data []byte) (int, error) {
				if _, err := f.Write(data[:1]); err != nil {
					return 0, err
				}
				pause("")
				return 0, io.ErrShortWrite
			}
		}
		a.syncFile = func(f *os.File) error {
			if f == a.dir && point == "linked" {
				pause("")
			}
			if err := f.Sync(); err != nil {
				return err
			}
			if f != a.dir && point == "file-synced" || f == a.dir && (point == "directory-synced" || point == "retry-synced") {
				pause("")
			}
			return nil
		}
		if point == "retry-synced" {
			a.linkFile = linkThenFail
			id, err := a.PutDigest(3, archiveRow{Label, 3})
			if !errors.Is(err, syscall.EIO) || id != "" || a.Count() != 3 {
				t.Fatalf("expected an unacknowledged link, got %q, %v", id, err)
			}
		}
		id, err := a.PutDigest(3, archiveRow{Label, 3})
		if err == nil && point == "acknowledged" {
			pause(id)
		}
		return err
	})
	t.Fatalf("did not reach %q: %v", point, err)
}

func killWriter(t *testing.T, path, point, receipt string) {
	t.Helper()
	exe, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(t.Context(), 20*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, exe, "-test.run=^TestArchiveProcessKill$", "--", "archive-child", point)
	cmd.Dir = filepath.Dir(path)
	cmd.Stderr = os.Stderr
	in, err := cmd.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	defer in.Close()
	out, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() {
		if cmd.ProcessState == nil {
			_ = cmd.Process.Kill()
			_ = cmd.Wait()
		}
	}()
	msg, err := bufio.NewReader(out).ReadString('\n')
	if err != nil || msg != point+" "+receipt+"\n" {
		t.Fatalf("writer boundary %q: %v", msg, err)
	}

	// Probe both lock modes from another process while the writer is paused.
	dir, err := os.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer dir.Close()
	for _, mode := range []int{syscall.LOCK_SH, syscall.LOCK_EX} {
		if err := syscall.Flock(int(dir.Fd()), mode|syscall.LOCK_NB); !errors.Is(err, syscall.EWOULDBLOCK) {
			t.Fatalf("competing lock %d while writer paused: %v", mode, err)
		}
	}
	if err := cmd.Process.Kill(); err != nil {
		t.Fatal(err)
	}
	err = cmd.Wait()
	var exit *exec.ExitError
	if ctx.Err() != nil || !errors.As(err, &exit) || exit.Sys().(syscall.WaitStatus).Signal() != syscall.SIGKILL {
		t.Fatalf("expected parent SIGKILL: %v, context %v", err, ctx.Err())
	}
	if err := syscall.Flock(int(dir.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		t.Fatalf("writer lock survived process death: %v", err)
	}
}

func TestArchiveProcessKill(t *testing.T) {
	if args := flag.Args(); len(args) == 2 && args[0] == "archive-child" {
		stopWriter(t, args[1])
		return
	}
	for _, point := range []string{"partial-write", "file-synced", "linked", "directory-synced", "retry-synced", "acknowledged"} {
		t.Run(point, func(t *testing.T) {
			path, prior := seedArchive(t)
			var ack string
			if point == "acknowledged" {
				ack = rowDigest(3)
			}
			killWriter(t, path, point, ack)
			expected := prior
			if point != "partial-write" && point != "file-synced" {
				expected = append(prior, rowDigest(3))
			}
			checkRows(t, path, expected)
			retryThird(t, path, prior)
		})
	}
}
