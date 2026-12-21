// Package reference handles closed, canonical documents in offline simulators.
package reference

import (
	"bytes"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"onemarket/go/common/canonjson"
	"onemarket/go/common/envelope"
	"onemarket/go/internal/runenv"
)

const Label = "SYNTHETIC_REFERENCE"

type Pack[T any] struct {
	Schema    string   `json:"schema"`
	Name      string   `json:"name"`
	Revision  int64    `json:"revision"`
	Label     string   `json:"label"`
	Scope     string   `json:"scope"`
	Effective string   `json:"effective_from"`
	Blocked   []string `json:"blocked_by"`
	Requires  []string `json:"requires"`
	Rules     T        `json:"rules"`
}

func Canonical(v any) ([]byte, error) {
	data, err := json.Marshal(v)
	if err != nil {
		return nil, err
	}
	doc, err := canonjson.Parse(data)
	if err != nil {
		return nil, err
	}
	return canonjson.Encode(doc)
}
func Hash(data []byte) string { return fmt.Sprintf("%x", sha256.Sum256(data)) }

// A round trip through the closed type rejects omitted and extra fields,
// including zero-valued fields, aliases and unknown activation flags.
func Read(path string, out any) (string, error) {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() > 4<<20 {
		return "", fmt.Errorf("invalid input %s", path)
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	doc, err := canonjson.Parse(raw)
	if err != nil {
		return "", err
	}
	data, err := canonjson.Encode(doc)
	if err != nil {
		return "", err
	}
	if err = json.Unmarshal(data, out); err != nil {
		return "", err
	}
	actual, err := Canonical(out)
	if err != nil || !bytes.Equal(actual, data) {
		return "", fmt.Errorf("invalid input fields in %s", path)
	}
	return Hash(data), nil
}

// Load verifies local trust pins independently of claims from an applicant or issuer.
// These draft packs have no dependencies and confer no activation authority.
func Load[T any](root, name, scope string) (Pack[T], string, error) {
	var p Pack[T]
	if _, err := runenv.Parse(os.Getenv("ONEMARKET_ENV")); err != nil {
		return p, "", err
	}
	var pin struct {
		Label string `json:"label"`
		ID    string `json:"rule_set_id"`
	}
	if _, err := Read(filepath.Join(root, "config/synthetic", name+".pin.json"), &pin); err != nil {
		return p, "", err
	}
	id, err := Read(filepath.Join(root, "config/rules", name+".r1.json"), &p)
	if err != nil {
		return p, "", err
	}
	if pin.Label != Label || pin.ID != "sha256:"+id || p.Schema != "onemarket.rule_pack.v1" || p.Label != Label || p.Scope != scope || p.Name != name || p.Revision != 1 || len(p.Blocked) != 0 || len(p.Requires) != 0 || envelope.CheckDate(p.Effective) != nil {
		return p, "", errors.New("untrusted reference pack")
	}
	return p, pin.ID, nil
}

func Timestamp(s string) bool {
	_, err := envelope.ParseTime(s)
	return err == nil
}

func PublicKey(key string) bool {
	b, err := hex.DecodeString(key)
	return err == nil && len(b) == ed25519.PublicKeySize && strings.ToLower(key) == key
}

func Verify(domain, key, signature string, value any) bool {
	if !PublicKey(key) || len(signature) != ed25519.SignatureSize*2 || strings.ToLower(signature) != signature {
		return false
	}
	pk, _ := hex.DecodeString(key)
	sig, err := hex.DecodeString(signature)
	if err != nil {
		return false
	}
	b, err := Canonical(value)
	return err == nil && ed25519.Verify(pk, append([]byte(domain+"\x00"), b...), sig)
}
