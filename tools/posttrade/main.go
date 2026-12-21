// Command posttrade publishes a write-once synthetic end-of-day report.
package main

import (
	"bytes"
	"errors"
	"fmt"
	"onemarket/go/posttrade"
	"os"
	"path/filepath"
)

func publish(path string, data []byte) error {
	if info, err := os.Lstat(path); err == nil {
		if !info.Mode().IsRegular() || info.Size() != int64(len(data)) {
			return errors.New("changed output")
		}
		prior, err := os.ReadFile(path)
		if err != nil || !bytes.Equal(prior, data) {
			return errors.New("changed output")
		}
		return nil
	} else if !os.IsNotExist(err) {
		return err
	}
	dir, err := os.Open(filepath.Dir(path))
	if err != nil {
		return err
	}
	defer dir.Close()
	f, err := os.CreateTemp(dir.Name(), ".eod-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	if _, err = f.Write(data); err == nil {
		err = f.Sync()
	}
	closeErr := f.Close()
	if err != nil {
		return err
	}
	if closeErr != nil {
		return closeErr
	}
	if err = os.Link(f.Name(), path); err != nil {
		return err
	}
	return dir.Sync()
}
func run() error {
	if len(os.Args) != 4 {
		return errors.New("usage: posttrade COMPLETED_OMS_DIR CASE.json OUTPUT.json")
	}
	data, err := posttrade.Run(".", os.Args[1], os.Args[2])
	if err != nil {
		return err
	}
	if err = publish(os.Args[3], data); err != nil {
		return err
	}
	fmt.Println(string(data))
	return nil
}
func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, "posttrade refused:", err)
		os.Exit(1)
	}
}
