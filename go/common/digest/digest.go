// Package digest holds the checksum and hash helpers shared by the ID, PRNG and
// journal rules (ADR-0002 section 5, ADR-0005 sections 3, 5 and 6).
package digest

import (
	"crypto/sha256"
	"encoding/binary"
	"hash/crc32"
)

var castagnoli = crc32.MakeTable(crc32.Castagnoli)

// CRC32C is the Castagnoli CRC of the concatenation of parts. It detects
// accidents, not attackers.
func CRC32C(parts ...[]byte) uint32 {
	var crc uint32
	for _, p := range parts {
		crc = crc32.Update(crc, castagnoli, p)
	}
	return crc
}

// Domain returns SHA-256(domain || 0x00 || parts...). Parts are concatenated
// without separators, so the caller must delimit variable-length parts.
func Domain(domain string, parts ...[]byte) [sha256.Size]byte {
	h := sha256.New()
	h.Write([]byte(domain))
	h.Write([]byte{0})
	for _, p := range parts {
		h.Write(p)
	}
	var sum [sha256.Size]byte
	h.Sum(sum[:0])
	return sum
}

// LE64 is the 8-byte little-endian encoding of x.
func LE64(x uint64) []byte {
	return binary.LittleEndian.AppendUint64(nil, x)
}
