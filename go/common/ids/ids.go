// Package ids derives and parses the deterministic UUIDv7 identifiers of
// ADR-0002 section 5. Derived IDs are predictable: they are for DEV and SIM only
// and must never act as a secret or token.
package ids

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"regexp"

	"onemarket/go/common/canonjson"
	"onemarket/go/common/digest"
)

// Errors returned by this package. Each also wraps its ADR-0002 code: E_FIELD_FORMAT
// for a UUID, domain or source, and E_FIELD_RANGE for a time before 1970.
var (
	ErrFormat   = errors.New("ids: not a canonical UUIDv7")
	ErrArgument = errors.New("ids: invalid argument")
)

// Domains defined by ADR-0002. A contract that needs another one adds it.
const (
	DomainEvent       = "event"
	DomainCorrelation = "correlation"
	DomainDecision    = "decision"
)

var (
	domainPattern = regexp.MustCompile(`^[a-z][a-z0-9_]{0,31}$`)
	sourcePattern = regexp.MustCompile(`^[a-z][a-z0-9]*(-[a-z0-9]+)*$`)
	uuidPattern   = regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$`)
)

// ValidSource reports whether s is a legal stream name.
func ValidSource(s string) bool { return len(s) <= 64 && sourcePattern.MatchString(s) }

// UUID is a UUIDv7. It carries no ordering, sequencing or deduplication
// authority.
type UUID [16]byte

// Parse accepts only the lowercase 8-4-4-4-12 form of a version 7 UUID.
func Parse(s string) (UUID, error) {
	if !uuidPattern.MatchString(s) {
		return UUID{}, fmt.Errorf("%w: %q: %w", ErrFormat, s, canonjson.ErrFieldFormat)
	}
	var u UUID
	raw := s[:8] + s[9:13] + s[14:18] + s[19:23] + s[24:]
	if _, err := hex.Decode(u[:], []byte(raw)); err != nil {
		return UUID{}, fmt.Errorf("%w: %q: %w", ErrFormat, s, canonjson.ErrFieldFormat)
	}
	return u, nil
}

func (u UUID) String() string {
	return fmt.Sprintf("%x-%x-%x-%x-%x", u[:4], u[4:6], u[6:8], u[8:10], u[10:])
}

// Key is the id_key of one run.
type Key [sha256.Size]byte

// NewKey derives the id_key of a seeded run.
func NewKey(masterSeed uint64) Key {
	return digest.Domain("onemarket.idkey.v1", digest.LE64(masterSeed))
}

// Derive returns the UUIDv7 for a domain, source, sequence number and logical
// time. It is a pure function, so replay needs no generator state.
func (k Key) Derive(domain, source string, seq uint64, logicalTimeNS int64) (UUID, error) {
	// The patterns also keep the 0x00 separators unambiguous.
	if !domainPattern.MatchString(domain) || !ValidSource(source) {
		return UUID{}, fmt.Errorf("%w: domain %q, source %q: %w", ErrArgument, domain, source, canonjson.ErrFieldFormat)
	}
	if logicalTimeNS < 0 {
		return UUID{}, fmt.Errorf("%w: time %d is before 1970: %w", ErrArgument, logicalTimeNS, canonjson.ErrFieldRange)
	}
	h := digest.Domain("onemarket.uuidv7.v1", k[:], []byte(domain), []byte{0}, []byte(source), []byte{0}, digest.LE64(seq))
	ms := uint64(logicalTimeNS) / 1_000_000
	var u UUID
	for i := range 6 {
		u[i] = byte(ms >> (40 - 8*i))
	}
	u[6] = 0x70 | byte(seq>>8)&0x0f
	u[7] = byte(seq)
	copy(u[8:], h[:8])
	u[8] = u[8]&0x3f | 0x80
	return u, nil
}
