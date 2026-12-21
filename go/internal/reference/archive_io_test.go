package reference

import (
	"errors"
	"io"
	"os"
	"path/filepath"
	"syscall"
	"testing"
)

func TestArchiveIOFailure(t *testing.T) {
	for _, tc := range []struct {
		point   string
		fault   error
		visible int
	}{
		{"disk-full", syscall.ENOSPC, 2},
		{"short-write", io.ErrShortWrite, 2},
		{"file-sync", syscall.EIO, 2},
		{"directory-sync", syscall.EIO, 3},
		{"retry-sync", syscall.EIO, 3},
	} {
		t.Run(tc.point, func(t *testing.T) {
			path, prior := seedArchive(t)
			err := WithArchive(path, true, func(a *Archive) error {
				row := archiveRow{Label, 3}
				if tc.point == "retry-sync" {
					if err := a.Put(3, row); err != nil {
						return err
					}
				}
				a.writeFile = func(f *os.File, data []byte) (int, error) {
					switch tc.point {
					case "disk-full":
						return 0, syscall.ENOSPC
					case "short-write":
						return f.Write(data[:1])
					default:
						return f.Write(data)
					}
				}
				a.syncFile = func(f *os.File) error {
					if f == a.dir && tc.visible == 3 || f != a.dir && tc.point == "file-sync" {
						return syscall.EIO
					}
					return f.Sync()
				}
				id, err := a.PutDigest(3, row)
				if !errors.Is(err, tc.fault) || id != "" || a.Count() != tc.visible {
					t.Fatalf("receipt %q, error %v, visible %d", id, err, a.Count())
				}
				if tc.visible == 3 {
					// Even a visible record must not yield a digest while sync fails.
					if id, err := a.Get(3, &archiveRow{}); id != "" || !errors.Is(err, syscall.EIO) {
						t.Fatalf("unconfirmed record: receipt %q, error %v", id, err)
					}
				}
				return nil
			})
			if err != nil {
				t.Fatal(err)
			}
			expected := prior
			if tc.visible == 3 {
				expected = append(prior, rowDigest(3))
			}
			checkRows(t, path, expected)
			retryThird(t, path, prior)
		})
	}
}

func TestArchiveReadBarrierAfterInterruptedLink(t *testing.T) {
	path, _ := seedArchive(t)
	killWriter(t, path, "linked", "")
	err := WithArchive(path, false, func(a *Archive) error {
		syncs := 0
		a.syncFile = func(f *os.File) error {
			if f != a.dir {
				t.Fatal("expected directory sync")
			}
			syncs++
			if syncs == 1 {
				return syscall.EIO
			}
			return f.Sync()
		}
		var row archiveRow
		if id, err := a.Get(3, &row); !errors.Is(err, syscall.EIO) || id != "" || row != (archiveRow{}) {
			t.Fatalf("interrupted link exposed before sync: %q, %v, %+v", id, err, row)
		}
		for i := 1; i <= 3; i++ {
			if id, err := a.Get(i, &row); err != nil || id != rowDigest(i) {
				t.Fatalf("recovered %d: %q, %v", i, id, err)
			}
		}
		if syncs != 2 {
			t.Fatalf("got %d syncs, want a failure and one success", syncs)
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
}

func TestArchiveSlowSync(t *testing.T) {
	for _, point := range []string{"file", "directory"} {
		t.Run(point, func(t *testing.T) {
			path, prior := seedArchive(t)
			entered, resume := make(chan struct{}), make(chan struct{})
			type result struct {
				digest string
				err    error
			}
			done := make(chan result, 1)
			go func() {
				var id string
				err := WithArchive(path, true, func(a *Archive) error {
					a.syncFile = func(f *os.File) error {
						if (f == a.dir) == (point == "directory") {
							close(entered)
							<-resume
						}
						return f.Sync()
					}
					var err error
					id, err = a.PutDigest(3, archiveRow{Label, 3})
					return err
				})
				done <- result{id, err}
			}()
			select {
			case <-entered:
			case r := <-done:
				t.Fatalf("returned before sync: %+v", r)
			}
			_, err := os.Lstat(filepath.Join(path, recordName(3)))
			if point == "directory" && err != nil || point == "file" && !os.IsNotExist(err) {
				t.Errorf("wrong link visibility while %s sync paused: %v", point, err)
			}
			select {
			case r := <-done:
				close(resume)
				t.Fatalf("returned while sync paused: %+v", r)
			default:
			}
			close(resume)
			if r := <-done; r.err != nil || r.digest != rowDigest(3) {
				t.Fatalf("after live sync: %+v", r)
			}
			checkRows(t, path, append(prior, rowDigest(3)))
		})
	}
}

func TestArchiveMissingAcknowledgedRevision(t *testing.T) {
	for _, i := range []int{1, 2} {
		path, receipts := seedArchive(t)
		if err := os.Remove(filepath.Join(path, recordName(i))); err != nil {
			t.Fatal(err)
		}
		// An internal gap must fail at open. A lost tail requires a retained
		// receipt because an otherwise valid prefix can be a complete archive.
		opened := false
		err := WithArchive(path, false, func(a *Archive) error {
			opened = true
			id, err := a.Get(len(receipts), &archiveRow{})
			if id != "" || err == nil {
				t.Fatalf("lost acknowledged revision returned %q, %v", id, err)
			}
			return nil
		})
		if i == 1 && (err == nil || opened) || i == 2 && (err != nil || !opened) {
			t.Fatalf("removed revision %d: opened %t, error %v", i, opened, err)
		}
	}
}
