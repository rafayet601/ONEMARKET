package digest_test

import (
	"bytes"
	"encoding/binary"
	"testing"

	"onemarket/go/common/digest"
	"onemarket/go/common/internal/testvec"
)

// markDefect applies ADR-0005 section 8 to one durable.mark and names the first
// defect, or returns "". It lives in the test because the Go code has no mark
// reader. chain holds C(0) to C(last). boundary[n] is true if record n ends a
// complete group.
func markDefect(mark []byte, chain [][]byte, boundary []bool) string {
	le := binary.LittleEndian
	if len(mark) != 64 {
		return "size"
	}
	switch seq := le.Uint64(mark[16:]); {
	case string(mark[:8]) != "OMDMRK01":
		return "magic"
	case le.Uint16(mark[8:]) != 1:
		return "version"
	case le.Uint16(mark[10:]) != 64:
		return "length"
	case le.Uint32(mark[12:]) != 0 || le.Uint32(mark[56:]) != 0:
		return "reserved"
	case le.Uint32(mark[60:]) != digest.CRC32C(mark[:60]):
		return "crc"
	case seq == 0 || seq >= uint64(len(chain)):
		return "sequence"
	case !boundary[seq]:
		return "boundary"
	case !bytes.Equal(mark[24:56], chain[seq]):
		return "chain"
	}
	return ""
}

func TestNegativeMarkVectors(t *testing.T) {
	var v struct {
		Label, Journal string
		Cases          []struct{ Name, Defect, Hex string }
	}
	testvec.Load(t, "test-vectors/durable-mark-negative.v1.json", &v)
	if v.Label != "SYNTHETIC_REFERENCE" || v.Journal != "journal.v1.json" {
		t.Fatalf("label %q, journal %q", v.Label, v.Journal)
	}
	var j journal
	testvec.Load(t, "test-vectors/"+v.Journal, &j)
	var chain [][]byte
	for _, c := range j.Chain {
		chain = append(chain, testvec.Hex(t, c))
	}
	// A group ends at the last record, or where the next record is not an EVENT.
	const event = 3
	boundary := make([]bool, len(chain))
	for i := range j.Records {
		boundary[i+1] = i+1 == len(j.Records) || j.Records[i+1].Type != event
	}

	// Without accepted marks, a check that refuses everything would pass.
	for _, m := range j.Marks {
		if got := markDefect(testvec.Hex(t, m.Hex), chain, boundary); got != "" {
			t.Errorf("valid mark at %d refused: %s", m.Seq, got)
		}
	}
	testvec.Count(t, "valid marks", len(j.Marks), 2)

	ran := map[string]int{}
	for _, c := range v.Cases {
		if got := markDefect(testvec.Hex(t, c.Hex), chain, boundary); got != c.Defect {
			t.Errorf("%s: defect %q, want %q", c.Name, got, c.Defect)
		}
		ran[c.Defect]++
	}
	for defect, want := range map[string]int{"size": 3, "magic": 1, "version": 2, "length": 2, "reserved": 4,
		"crc": 4, "sequence": 3, "boundary": 1, "chain": 2} {
		testvec.Count(t, defect, ran[defect], want)
	}
	testvec.Count(t, "negative marks", len(v.Cases), 22)
}
