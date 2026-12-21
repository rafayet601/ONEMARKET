package digest_test

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"fmt"
	"strings"
	"testing"

	"onemarket/go/common/canonjson"
	"onemarket/go/common/digest"
	"onemarket/go/common/internal/testvec"
)

func TestCRC32C(t *testing.T) {
	// Check value from ADR-0005 section 5.
	if got := digest.CRC32C([]byte("1234"), nil, []byte("56789")); got != 0xE3069283 {
		t.Errorf("CRC32C = %#08x", got)
	}
}

func TestDomainSeparatorIsAZeroByte(t *testing.T) {
	want := sha256.Sum256([]byte("d\x00ab"))
	if got := digest.Domain("d", []byte("a"), []byte("b")); got != want {
		t.Errorf("Domain = %x, want %x", got, want)
	}
}

type journal struct {
	Label    string
	ConfigID string `json:"config_id"`
	Chain    []string
	Records  []struct {
		Epoch   uint32 `json:"writer_epoch"`
		Type    uint16 `json:"record_type"`
		Seq     uint64 `json:"local_seq"`
		Time    uint64 `json:"logical_time_ns"`
		Payload string
		Len     int    `json:"payload_len"`
		CRC     string `json:"crc32c"`
		SHA256  string `json:"record_sha256"`
	}
	Layouts []struct {
		Capacity int    `json:"segment_capacity"`
		Used     int    `json:"used_bytes_in_last_segment"`
		Hash     string `json:"journal_hash"`
		Segments []struct {
			File   string
			SHA256 string
			Prefix string `json:"nonzero_prefix_hex"`
		}
	}
	State struct {
		Canonical string
		Hash      string `json:"state_hash"`
	}
	Snapshot struct {
		File   string
		Hex    string
		SHA256 string
	}
	Marks []struct {
		Chain string
		Seq   uint64 `json:"local_seq"`
		Hex   string
	} `json:"durable_marks"`
}

// TestJournalVectors rebuilds every byte of the ADR-0005 section 11 vector from
// its tables. It is a check of the ADR, not a journal: the writer and reader are
// M1 work.
func TestJournalVectors(t *testing.T) {
	var v journal
	testvec.Load(t, "test-vectors/journal.v1.json", &v)
	le := binary.LittleEndian
	ran := 0
	equal := func(what, got, want string) {
		t.Helper()
		if got != want {
			t.Errorf("%s = %s, want %s", what, got, want)
		}
		ran++
	}
	sum := func(b []byte) string { return fmt.Sprintf("%x", sha256.Sum256(b)) }
	// A CRC is stored little-endian and printed as a number.
	sealed := func(b []byte) []byte { return le.AppendUint32(b, digest.CRC32C(b)) }

	configID := testvec.Hex(t, v.ConfigID)
	equal("config_id", sum([]byte(v.Records[0].Payload)), v.ConfigID)

	chain := digest.Domain("onemarket.journal.v1", configID)
	chains := [][]byte{bytes.Clone(chain[:])}
	equal("C(0)", hex.EncodeToString(chain[:]), v.Chain[0])
	var records [][]byte
	for i, r := range v.Records {
		payload := []byte(r.Payload)
		if _, err := canonjson.ParseCanonical(payload); err != nil || len(payload) != r.Len {
			t.Errorf("record %d: length %d, %v", i+1, len(payload), err)
		}
		head := le.AppendUint32(nil, uint32(len(payload)))
		head = le.AppendUint16(head, r.Type)
		head = le.AppendUint16(head, 1)
		head = le.AppendUint64(head, r.Seq)
		head = le.AppendUint64(head, r.Time)
		head = le.AppendUint32(head, r.Epoch)
		crc := digest.CRC32C(head, payload)
		equal(fmt.Sprintf("record %d crc", i+1), fmt.Sprintf("%08x", crc), r.CRC)
		record := append(le.AppendUint32(head, crc), payload...)
		next := sha256.Sum256(append(bytes.Clone(chains[i]), record...))
		chains = append(chains, next[:])
		equal(fmt.Sprintf("C(%d)", i+1), hex.EncodeToString(next[:]), v.Chain[i+1])
		// record_sha256 covers the same bytes as the chain: no padding.
		equal(fmt.Sprintf("record %d sha256", i+1), sum(record), r.SHA256)
		records = append(records, append(record, make([]byte, -len(record)&7)...))
	}

	for _, layout := range v.Layouts {
		equal("journal_hash", layout.Hash, hex.EncodeToString(chains[len(records)]))
		next, used := 0, 0
		for index, want := range layout.Segments {
			b := append([]byte("OMJRNL01"), 1, 0, 128, 0, 0, 0, 0, 0)
			b = le.AppendUint64(b, uint64(index))
			b = le.AppendUint64(b, uint64(next+1))
			b = append(append(b, chains[next]...), configID...)
			b = le.AppendUint64(b, uint64(layout.Capacity))
			b = sealed(append(b, make([]byte, 20)...))
			for next < len(records) && len(b)+len(records[next]) <= layout.Capacity {
				b = append(b, records[next]...)
				next++
			}
			used = len(b)
			prefix := testvec.Hex(t, want.Prefix)
			if !bytes.Equal(bytes.TrimRight(b, "\x00"), bytes.TrimRight(prefix, "\x00")) {
				t.Errorf("segment %d at capacity %d differs from the vector", index, layout.Capacity)
			}
			equal("segment name", fmt.Sprintf("%016d.journal", index), want.File)
			equal("segment sha256", sum(append(b, make([]byte, layout.Capacity-len(b))...)), want.SHA256)
		}
		if next != len(records) || used != layout.Used {
			t.Errorf("capacity %d: %d records in %d bytes, want %d", layout.Capacity, next, used, layout.Used)
		}
	}

	body := []byte(v.State.Canonical)
	if _, err := canonjson.ParseCanonical(body); err != nil {
		t.Error(err)
	}
	stateHash := sha256.Sum256(body)
	equal("state_hash", hex.EncodeToString(stateHash[:]), v.State.Hash)

	snap := append([]byte("OMSNAP01"), 1, 0, 136, 0, 0, 0, 0, 0)
	snap = le.AppendUint64(snap, uint64(len(records)))
	snap = append(append(append(snap, chains[len(records)]...), configID...), stateHash[:]...)
	snap = le.AppendUint64(snap, uint64(len(body)))
	snap = append(sealed(append(snap, 0, 0, 0, 0)), body...)
	equal("snapshot name", fmt.Sprintf("snap-%020d.omsnap", len(records)), v.Snapshot.File)
	equal("snapshot", hex.EncodeToString(snap), strings.ToLower(v.Snapshot.Hex))
	equal("snapshot sha256", sum(snap), v.Snapshot.SHA256)

	for _, m := range v.Marks {
		equal("mark chain", hex.EncodeToString(chains[m.Seq]), m.Chain)
		mark := append([]byte("OMDMRK01"), 1, 0, 64, 0, 0, 0, 0, 0)
		mark = append(le.AppendUint64(mark, m.Seq), chains[m.Seq]...)
		equal("durable.mark", hex.EncodeToString(sealed(append(mark, 0, 0, 0, 0))), m.Hex)
	}

	testvec.Count(t, "journal checks", ran, 2+3*3+2+3*2+1+3+2*2)
}
