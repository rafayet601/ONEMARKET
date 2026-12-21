package reference

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
)

// Archive is valid only during WithArchive. One directory owns one ordered
// series. No names or filesystem paths come from a signed message.
type Archive struct {
	mu    sync.Mutex
	dir   *os.File
	count int
	write bool

	// A numbered link can survive a process death before directory sync.
	needsSync bool
	// A failed publication barrier must be retried before appending further.
	uncertain bool
	archiveFiles
}

// Per-handle operations let package tests interrupt a real publication under
// lock. WithArchive always uses the filesystem, with no global override.
type archiveFiles struct {
	writeFile func(*os.File, []byte) (int, error)
	syncFile  func(*os.File) error
	closeFile func(*os.File) error
	linkFile  func(string, string) error
}

func diskFiles() archiveFiles {
	return archiveFiles{(*os.File).Write, (*os.File).Sync, (*os.File).Close, os.Link}
}

func WithArchive(path string, write bool, fn func(*Archive) error) error {
	return withArchive(path, write, fn, diskFiles())
}

func withArchive(path string, write bool, fn func(*Archive) error, files archiveFiles) (err error) {
	// Lstat would otherwise follow a directory symlink with a trailing slash.
	if path == "" {
		return errors.New("missing archive directory")
	}
	path = filepath.Clean(path)
	if write {
		if err := os.Mkdir(path, 0700); err != nil && !os.IsExist(err) {
			return err
		}
	}
	info, err := os.Lstat(path)
	if err != nil || !info.IsDir() || info.Mode().Perm()&0077 != 0 {
		return errors.New("private archive directory required")
	}
	d, err := os.Open(path)
	if err != nil {
		return err
	}
	a := &Archive{dir: d, write: write, archiveFiles: files}
	defer func() {
		a.mu.Lock()
		defer a.mu.Unlock()
		a.dir = nil
		if closeErr := files.closeFile(d); closeErr != nil {
			err = errors.Join(err, closeErr)
		}
	}()
	lock := syscall.LOCK_SH
	if write {
		lock = syscall.LOCK_EX
	}
	if err = syscall.Flock(int(d.Fd()), lock); err != nil {
		return err
	}
	if err = a.checkDirectory(); err != nil {
		return err
	}
	if write {
		parent, err := os.Open(filepath.Dir(filepath.Clean(path)))
		if err != nil {
			return err
		}
		if err = errors.Join(files.syncFile(parent), files.closeFile(parent)); err != nil {
			return err
		}
	}
	entries, err := os.ReadDir(path)
	if err != nil {
		return err
	}
	for _, entry := range entries {
		if strings.HasPrefix(entry.Name(), ".pending-") {
			continue
		}
		a.count++
		f, err := entry.Info()
		if err != nil || !f.Mode().IsRegular() || f.Mode().Perm()&0077 != 0 || f.Size() > 4<<20 || entry.Name() != recordName(a.count) {
			return errors.New("invalid or missing archive record")
		}
	}
	a.needsSync = a.count > 0
	return fn(a)
}

// Callers must provide a trusted, stable parent. Detect a stale handle at
// operation boundaries even if the old inode is still open and locked.
func (a *Archive) checkDirectory() error {
	if a.dir == nil {
		return os.ErrClosed
	}
	locked, err := a.dir.Stat()
	if err != nil {
		return err
	}
	current, err := os.Lstat(a.dir.Name())
	if err != nil || !current.IsDir() || current.Mode().Perm()&0077 != 0 || !os.SameFile(locked, current) {
		return errors.New("archive directory changed")
	}
	return nil
}

func recordName(i int) string { return fmt.Sprintf("%08d.json", i) }
func (a *Archive) Count() int {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.count
}

// Get refuses even a change to the canonical byte encoding on disk.
func (a *Archive) Get(i int, out any) (string, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if i < 1 || i > a.count {
		return "", errors.New("missing revision")
	}
	if err := a.checkDirectory(); err != nil {
		return "", err
	}
	// A reader may be the first opener after an interrupted publication.
	// Re-establish the barrier once before returning any recovered digest.
	if a.needsSync {
		if err := a.syncDirectory(); err != nil {
			return "", err
		}
	}
	path := filepath.Join(a.dir.Name(), recordName(i))
	id, err := Read(path, out)
	if err != nil {
		return "", err
	}
	raw, err := os.ReadFile(path)
	if err != nil || Hash(raw) != id {
		return "", errors.New("noncanonical archive record")
	}
	return id, nil
}

// Put permits exact retries or the next append. A pending file left by a crash
// is never visible to readers. Link cannot overwrite an existing record.
func (a *Archive) Put(i int, value any) error {
	_, err := a.PutDigest(i, value)
	return err
}

// PutDigest binds the receipt to exactly the canonical bytes published.
// Return a digest only after both the file and directory barriers succeed.
func (a *Archive) PutDigest(i int, value any) (string, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if !a.write || i < 1 || i > a.count+1 {
		return "", errors.New("invalid append")
	}
	data, err := Canonical(value)
	if err != nil {
		return "", err
	}
	if len(data) > 4<<20 {
		return "", errors.New("archive record too large")
	}
	if err = a.publish(i, data); err != nil {
		return "", err
	}
	return Hash(data), nil
}

func (a *Archive) syncDirectory() error {
	err := a.syncFile(a.dir)
	if err == nil {
		// Sync confirms the locked inode. The caller also needs that inode
		// to remain the archive named by its path.
		err = a.checkDirectory()
	}
	a.needsSync = err != nil
	a.uncertain = err != nil
	return err
}

func (a *Archive) publish(i int, data []byte) error {
	if err := a.checkDirectory(); err != nil {
		return err
	}
	path := filepath.Join(a.dir.Name(), recordName(i))
	if i <= a.count {
		prior, err := os.ReadFile(path)
		if err != nil || !bytes.Equal(prior, data) {
			return errors.New("conflicting archive record")
		}
		return a.syncDirectory()
	}
	if a.uncertain {
		return errors.New("unconfirmed archive revision")
	}
	f, err := os.CreateTemp(a.dir.Name(), ".pending-")
	if err != nil {
		return err
	}
	defer func() {
		// After a move leave the pending name inert in the original directory.
		if a.checkDirectory() == nil {
			_ = os.Remove(f.Name())
		}
	}()
	n, err := a.writeFile(f, data)
	if err == nil && n != len(data) {
		err = io.ErrShortWrite
	}
	if err == nil {
		err = a.syncFile(f)
	}
	if err = errors.Join(err, a.closeFile(f)); err != nil {
		return err
	}
	if err = a.checkDirectory(); err != nil {
		return err
	}
	if err = a.linkFile(f.Name(), path); err != nil {
		// An error can arrive after the numbered entry was created. Only
		// recognize our own inode. An unrelated file must remain a conflict.
		pending, srcErr := os.Lstat(f.Name())
		linked, dstErr := os.Lstat(path)
		if srcErr == nil && dstErr == nil && os.SameFile(pending, linked) {
			a.count++
			a.needsSync, a.uncertain = true, true
		}
		return err
	}
	a.count++
	return a.syncDirectory()
}
