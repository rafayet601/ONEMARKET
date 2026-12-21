package reference

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
)

// Perform the real non-overwriting publication before reporting an error.
func linkThenFail(src, dst string) error {
	if err := os.Link(src, dst); err != nil {
		return err
	}
	return syscall.EIO
}

func TestArchiveAmbiguousPublication(t *testing.T) {
	for _, point := range []string{"after-link", "after-directory-sync"} {
		t.Run(point, func(t *testing.T) {
			path, prior := seedArchive(t)
			err := WithArchive(path, true, func(a *Archive) error {
				if point == "after-link" {
					a.linkFile = linkThenFail
				}
				failSync := true
				syncs := 0
				a.syncFile = func(f *os.File) error {
					if err := f.Sync(); err != nil {
						return err
					}
					if f == a.dir {
						syncs++
						if failSync {
							return syscall.EIO
						}
					}
					return nil
				}
				row := archiveRow{Label, 3}
				if id, err := a.PutDigest(3, row); id != "" || !errors.Is(err, syscall.EIO) || a.Count() != 3 {
					t.Fatalf("lost reply exposed %q, error %v, count %d", id, err, a.Count())
				}
				name := filepath.Join(path, recordName(3))
				first, err := os.Stat(name)
				if err != nil {
					t.Fatal(err)
				}
				a.writeFile = func(*os.File, []byte) (int, error) {
					t.Fatal("retried by writing a second file")
					return 0, syscall.EIO
				}
				if id, err := a.PutDigest(4, archiveRow{Label, 4}); id != "" || err == nil {
					t.Fatal("advanced past unconfirmed link")
				}
				if id, err := a.PutDigest(3, archiveRow{Label, 4}); id != "" || err == nil {
					t.Fatal("accepted conflicting retry")
				}
				if id, err := a.Get(3, &archiveRow{}); id != "" || !errors.Is(err, syscall.EIO) {
					t.Fatal("unconfirmed read", id, err)
				}
				if id, err := a.PutDigest(3, row); id != "" || !errors.Is(err, syscall.EIO) {
					t.Fatal("unconfirmed retry", id, err)
				}
				failSync = false
				before := syncs
				if id, err := a.PutDigest(3, row); id != rowDigest(3) || err != nil || syncs != before+1 {
					t.Fatal("missing durable retry", id, err, syncs)
				}
				last, err := os.Stat(name)
				if err != nil || !os.SameFile(first, last) || a.Count() != 3 {
					t.Fatal("retry replaced the original record", err)
				}
				return nil
			})
			if err != nil {
				t.Fatal(err)
			}
			checkRows(t, path, append(prior, rowDigest(3)))
		})
	}
}

func TestArchiveLinkConflictDoesNotAdoptAnotherFile(t *testing.T) {
	path, _ := seedArchive(t)
	err := WithArchive(path, true, func(a *Archive) error {
		a.linkFile = func(src, dst string) error {
			// Even identical contents on a different inode cannot prove that
			// this writer completed the file sync and close for that inode.
			raw, err := os.ReadFile(src)
			if err != nil {
				return err
			}
			if err := os.WriteFile(dst, raw, 0600); err != nil {
				return err
			}
			return os.Link(src, dst)
		}
		if id, err := a.PutDigest(3, archiveRow{Label, 3}); id != "" || !errors.Is(err, os.ErrExist) || a.Count() != 2 {
			t.Fatalf("adopted unrelated entry: %q, %v, count %d", id, err, a.Count())
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
}

func TestArchiveCloseFailure(t *testing.T) {
	for _, point := range []string{"parent", "temporary", "directory", "sync-and-close", "callback-and-close"} {
		t.Run(point, func(t *testing.T) {
			path, prior := seedArchive(t)
			files := diskFiles()
			if point == "sync-and-close" {
				files.syncFile = func(f *os.File) error {
					if strings.HasPrefix(filepath.Base(f.Name()), ".pending-") {
						return syscall.ENOSPC
					}
					return f.Sync()
				}
			}
			files.closeFile = func(f *os.File) error {
				if err := f.Close(); err != nil {
					t.Fatal(err)
				}
				switch point {
				case "parent":
					if f.Name() == filepath.Dir(path) {
						return syscall.EIO
					}
				case "directory", "callback-and-close":
					if f.Name() == path {
						return syscall.EIO
					}
				default:
					if strings.HasPrefix(filepath.Base(f.Name()), ".pending-") {
						return syscall.EIO
					}
				}
				return nil
			}
			entered := false
			var digest string
			err := withArchive(path, true, func(a *Archive) error {
				entered = true
				if point == "callback-and-close" {
					return syscall.ENOSPC
				}
				var err error
				digest, err = a.PutDigest(3, archiveRow{Label, 3})
				return err
			}, files)
			both := point == "sync-and-close" || point == "callback-and-close"
			if !errors.Is(err, syscall.EIO) || both != errors.Is(err, syscall.ENOSPC) || entered != (point != "parent") {
				t.Fatalf("callback entered %v, error %v", entered, err)
			}
			expected := prior
			if point == "directory" {
				// RunReceipts withholds its final reply on an outer close error.
				// OMS intentionally acknowledges each synced wave under the lock
				// before close. Both must recover the same durable row.
				if digest != rowDigest(3) {
					t.Fatal("missing durable inner digest", digest)
				}
				expected = append(prior, digest)
			} else if digest != "" {
				t.Fatal("premature digest", digest)
			}
			checkRows(t, path, expected)
			retryThird(t, path, prior)
		})
	}
}

func TestArchiveStaleWriterCannotPublish(t *testing.T) {
	path, prior := seedArchive(t)
	var stale *Archive
	if err := WithArchive(path, true, func(a *Archive) error {
		stale = a
		return nil
	}); err != nil {
		t.Fatal(err)
	}
	refuse := func(a *Archive) {
		t.Helper()
		if id, err := a.Get(1, &archiveRow{}); id != "" || err == nil {
			t.Fatal("stale reader", id, err)
		}
		if id, err := a.PutDigest(3, archiveRow{Label, 3}); id != "" || err == nil {
			t.Fatal("stale writer", id, err)
		}
		if _, err := os.Lstat(filepath.Join(path, recordName(3))); !os.IsNotExist(err) {
			t.Fatal("stale handle published outside its lock", err)
		}
	}
	err := WithArchive(path, true, func(current *Archive) error {
		refuse(stale)
		if err := os.Rename(path, path+".prior"); err != nil {
			return err
		}
		if err := os.Mkdir(path, 0700); err != nil {
			return err
		}
		refuse(current)
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	checkRows(t, path+".prior", prior)
	checkRows(t, path, nil)
}

func TestArchiveDirectoryMovedDuringSync(t *testing.T) {
	for _, point := range []string{"file", "directory", "retry", "read"} {
		t.Run(point, func(t *testing.T) {
			path, prior := seedArchive(t)
			moved := path + ".moved"
			var pending string
			err := WithArchive(path, point != "read", func(a *Archive) error {
				a.syncFile = func(f *os.File) error {
					if err := f.Sync(); err != nil {
						t.Fatal(err)
					}
					if f != a.dir {
						pending = f.Name()
						if point != "file" {
							return nil
						}
					}
					if err := os.Rename(path, moved); err != nil {
						t.Fatal(err)
					}
					if err := os.Mkdir(path, 0700); err != nil {
						t.Fatal(err)
					}
					if point == "read" {
						// The replacement even has matching bytes. The original
						// directory sync still cannot confirm this new directory.
						if err := os.Link(filepath.Join(moved, recordName(1)), filepath.Join(path, recordName(1))); err != nil {
							t.Fatal(err)
						}
					} else if err := os.WriteFile(pending, []byte("other writer"), 0600); err != nil {
						t.Fatal(err)
					}
					return nil
				}
				if point == "read" {
					var row archiveRow
					if id, err := a.Get(1, &row); id != "" || err == nil || row != (archiveRow{}) {
						t.Fatal("read replacement under obsolete lock", id, err, row)
					}
					return nil
				}
				row := archiveRow{Label, 3}
				if point == "retry" {
					a.linkFile = linkThenFail
					if id, err := a.PutDigest(3, row); id != "" || !errors.Is(err, syscall.EIO) {
						t.Fatal("expected unacknowledged publication", id, err)
					}
				}
				if id, err := a.PutDigest(3, row); id != "" || err == nil {
					t.Fatal("acknowledged stale archive", id, err)
				}
				return nil
			})
			if err != nil {
				t.Fatal(err)
			}
			if point == "read" {
				checkRows(t, path, prior[:1])
			} else {
				checkRows(t, path, nil)
				if raw, err := os.ReadFile(pending); err != nil || string(raw) != "other writer" {
					t.Fatal("cleanup changed a different writer's file", err)
				}
			}
			expected := prior
			if point == "directory" || point == "retry" {
				expected = append(prior, rowDigest(3))
			}
			checkRows(t, moved, expected)
			retryThird(t, moved, prior)
		})
	}
}

func TestArchiveConcurrentRetriesChooseOneRecord(t *testing.T) {
	path, _ := seedArchive(t)
	err := WithArchive(path, true, func(a *Archive) error {
		type result struct {
			value int
			id    string
			err   error
		}
		start := make(chan struct{})
		done := make(chan result, 8)
		for i := range cap(done) {
			go func() {
				<-start
				value := 3 + i%2
				id, err := a.PutDigest(3, archiveRow{Label, value})
				done <- result{value, id, err}
			}()
		}
		close(start)
		results := make([]result, cap(done))
		for i := range results {
			results[i] = <-done
		}
		var winner archiveRow
		id, err := a.Get(3, &winner)
		if err != nil || a.Count() != 3 || id != rowDigest(winner.Revision) {
			t.Fatal("invalid winning record", id, winner, err)
		}
		for _, r := range results {
			if r.value == winner.Revision {
				if r.err != nil || r.id != id {
					t.Fatal("exact retry diverged", r)
				}
			} else if r.err == nil || r.id != "" {
				t.Fatal("conflicting retry published", r)
			}
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
}
