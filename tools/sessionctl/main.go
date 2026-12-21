// Command sessionctl submits a bounded series of synthetic waves or verifies
// an existing head. Run from the workspace root with ONEMARKET_ENV=SIM.
package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"os/signal"
	"syscall"
	"time"

	"onemarket/go/oms"
)

// The command owns one private client. A timed-out pipe is terminal, even
// when a blocking descriptor does not support OS deadlines. Unwind the
// portfolio lock and reap both children before main exits. At most one
// abandoned I/O operation can remain blocked until the command exits.
type clientPipe struct {
	input  *bufio.Reader
	output io.Writer
	limit  time.Duration
}

func boundedIO[T any](limit time.Duration, operation func() (T, error)) (T, error) {
	type result struct {
		value T
		err   error
	}
	timer := time.NewTimer(limit)
	defer timer.Stop()
	done := make(chan result, 1)
	go func() {
		value, err := operation()
		done <- result{value, err}
	}()
	select {
	case r := <-done:
		return r.value, r.err
	case <-timer.C:
		var zero T
		return zero, os.ErrDeadlineExceeded
	}
}

func (c clientPipe) readFrame() ([]byte, error) {
	return boundedIO(c.limit, func() ([]byte, error) { return c.input.ReadSlice('\n') })
}

func (c clientPipe) Write(p []byte) (int, error) {
	// An encoder may reuse its buffer immediately after a timeout.
	data := bytes.Clone(p)
	n, err := boundedIO(c.limit, func() (int, error) { return c.output.Write(data) })
	if err == nil && n != len(data) {
		err = io.ErrShortWrite
	}
	return n, err
}

// All reply modes write while holding the archive lock.
func run(args []string, input io.Reader, output io.Writer, limit time.Duration) error {
	client := clientPipe{output: output, limit: limit}
	if len(args) == 4 && args[3] == "--stream" {
		client.input = bufio.NewReaderSize(input, oms.MaxStreamFrame)
		return oms.RunPortfolioStream(args[0], args[1], args[2], client.readFrame, client)
	}
	enc := json.NewEncoder(client)
	return oms.RunPortfolioFiles(args[0], args[1], args[2], args[3:], func(a oms.Acknowledgement) error {
		return enc.Encode(a)
	})
}

func main() {
	if len(os.Args) < 4 {
		fmt.Fprintln(os.Stderr, "usage: sessionctl OPENING.json ARCHIVE PREVIOUS [--stream | WAVE.json ...]")
		os.Exit(2)
	}
	// A broken reply pipe should take the same cleanup path as a timeout.
	signal.Ignore(syscall.SIGPIPE)
	if err := run(os.Args[1:], os.Stdin, os.Stdout, 30*time.Second); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
