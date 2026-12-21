package main

import (
	"bufio"
	"bytes"
	"errors"
	"io"
	"os"
	"strings"
	"testing"
	"time"
)

func TestClientFrameDeadline(t *testing.T) {
	r, w := io.Pipe()
	defer r.Close()
	defer w.Close()
	c := clientPipe{input: bufio.NewReader(io.MultiReader(strings.NewReader("{"), r)), limit: 20 * time.Millisecond}
	if frame, err := c.readFrame(); !errors.Is(err, os.ErrDeadlineExceeded) || frame != nil {
		t.Fatal("partial request escaped deadline", frame, err)
	}
}

func TestClientReplyDeadline(t *testing.T) {
	r, w := io.Pipe()
	defer r.Close()
	defer w.Close()
	c := clientPipe{output: w, limit: 20 * time.Millisecond}
	payload := []byte("receipt")
	if n, err := c.Write(payload); !errors.Is(err, os.ErrDeadlineExceeded) || n != 0 {
		t.Fatal("stalled output escaped deadline", n, err)
	}
	// A reply may still have been delivered after the timeout. The stored
	// copy must remain intact even after the encoder reclaims its buffer.
	payload[0] = 'X'
	read := make([]byte, len(payload))
	if _, err := io.ReadFull(r, read); err != nil || string(read) != "receipt" {
		t.Fatal("late reply changed", read, err)
	}
}

func TestClientFrameSuccess(t *testing.T) {
	var out bytes.Buffer
	c := clientPipe{bufio.NewReader(strings.NewReader("abc\ndef\n")), &out, time.Second}
	for _, want := range []string{"abc\n", "def\n"} {
		frame, err := c.readFrame()
		if err != nil || string(frame) != want {
			t.Fatal("frame", frame, err)
		}
		if n, err := c.Write(frame); err != nil || n != len(frame) {
			t.Fatal("reply", n, err)
		}
	}
	if out.String() != "abc\ndef\n" {
		t.Fatal("reply bytes changed")
	}
}
