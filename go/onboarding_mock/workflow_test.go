package onboarding

import (
	"bytes"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	ref "onemarket/go/internal/reference"
)

const fixtures = "../../tests/fixtures/access/"
const root = "../.."

func sample(t *testing.T, name string) journey {
	t.Helper()
	var j journey
	if _, err := ref.Read(fixtures+name+".json", &j); err != nil {
		t.Fatal(err)
	}
	return j
}
func save(t *testing.T, j journey) string {
	t.Helper()
	input := filepath.Join(t.TempDir(), "test.json")
	b, err := ref.Canonical(j)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(input, b, 0600); err != nil {
		t.Fatal(err)
	}
	return input
}
func state(t *testing.T, data []byte) State {
	t.Helper()
	var s State
	if err := json.Unmarshal(data, &s); err != nil {
		t.Fatal(err)
	}
	return s
}
func sign(t *testing.T, e *event, role string) {
	t.Helper()
	seed := sha256.Sum256([]byte("onemarket unit fixture " + role))
	b, err := ref.Canonical(e.Message)
	if err != nil {
		t.Fatal(err)
	}
	e.Signature = hex.EncodeToString(ed25519.Sign(ed25519.NewKeyFromSeed(seed[:]), append([]byte(domain+"\x00"), b...)))
}

func TestJourneyAndRecovery(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	dir := filepath.Join(t.TempDir(), "vault")
	for _, name := range []string{"application", "verified", "journey"} {
		j := sample(t, name)
		data, err := Replay(root, fixtures+name+".json", dir)
		if err != nil {
			t.Fatal(err)
		}
		recovered, err := Status(root, dir, j.AsOf)
		if err != nil || !bytes.Equal(data, recovered) {
			t.Fatal("recovery", err)
		}
		for _, private := range []string{"SYN-ID-", "SYN-PERSON-", "tok-", "SYN-REF-", "signature", "consent", "document"} {
			if bytes.Contains(data, []byte(private)) {
				t.Fatal("identity material in status")
			}
		}
		s := state(t, data)
		switch name {
		case "application":
			if s.Status != "PENDING" || s.Next != "IDENTITY" || len(s.Requests) != 0 {
				t.Fatal(s)
			}
		case "verified":
			if s.Status != "PENDING" || s.Next != "NITA" || len(s.Requests) != 1 {
				t.Fatal(s)
			}
		case "journey":
			if s.Status != "APPROVED" || s.Next != "" || len(s.Requests) != 7 {
				t.Fatal(s)
			}
			for i, q := range s.Requests {
				want := "APPROVED"
				if i == 6 {
					want = "IN_REVIEW"
				}
				if q.Owner == "" || q.Status != want || q.Updated <= q.Created || len(q.Evidence) != 64 {
					t.Fatal(q)
				}
			}
			if s.Requests[5].Stage != "FX" || s.Requests[6].Stage != "REPATRIATION" || s.Requests[5].Owner != "STUB_AD" || s.Requests[6].Owner != "STUB_AD" {
				t.Fatal(s.Requests)
			}
		}
	}
	if _, err := Replay(root, fixtures+"verified.json", dir); err == nil {
		t.Fatal("truncated accepted")
	}
	if _, err := Status(root, dir, sample(t, "verified").AsOf); err == nil {
		t.Fatal("rewound past callback")
	}
	expired, err := Status(root, dir, sample(t, "journey").Application.Consent.Expires)
	if err != nil || state(t, expired).Status != "EXPIRED" {
		t.Fatal("expiry", err)
	}
	if err = os.WriteFile(filepath.Join(dir, "00000003.json"), []byte("{}"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err = Status(root, dir, sample(t, "journey").AsOf); err == nil {
		t.Fatal("corrupt vault read")
	}
	if _, err = Replay(root, fixtures+"journey.json", dir); err == nil {
		t.Fatal("rewrote corrupt evidence")
	}
}

func TestPropertyApprovalRequiresAllCallbacks(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "DEV")
	p, _, err := ref.Load[rules](root, "syn-access", "onboarding")
	if err != nil {
		t.Fatal(err)
	}
	j := sample(t, "journey")
	for n := 0; n <= len(j.Events); n++ {
		prefix := j
		prefix.Events = j.Events[:n]
		s, h, err := prefix.project(p.Rules)
		if err != nil || (s.Status == "APPROVED") != (n >= 10) || len(h) != n {
			t.Fatal(n, s, err)
		}
		for _, e := range prefix.Events {
			dup := prefix
			dup.Events = append(append([]event{}, prefix.Events...), e)
			again, h2, err := dup.project(p.Rules)
			one, _ := ref.Canonical(s)
			two, _ := ref.Canonical(again)
			if err != nil || !bytes.Equal(one, two) || len(h2) != n {
				t.Fatal("duplicate changed projection", n, err)
			}
		}
	}
	for i := 1; i < len(j.Events); i += 2 {
		for _, transform := range []func(*event){
			func(e *event) { e.Signature = "" },
			func(e *event) { sign(t, e, "STUB_OTHER") },
			func(e *event) { e.Message.Status = "REJECTED" },
			func(e *event) { e.Message.Nonce = "SYN-EVT-999999" },
			func(e *event) { e.Message.Owner = "STUB_OTHER"; sign(t, e, e.Message.Owner) },
			func(e *event) { e.Message.Requested = j.Application.Submitted; sign(t, e, e.Message.Owner) },
		} {
			v := j
			v.Events = append([]event{}, j.Events...)
			transform(&v.Events[i])
			if _, _, err := v.project(p.Rules); err == nil {
				t.Fatal("unbound decision", i)
			}
		}
	}
}

func TestRefusesBadInputsBeforeStorage(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	for name, alter := range map[string]func(*journey){
		"real identifier":   func(j *journey) { j.Application.Applicant = "plain"; j.Application.Document.Subject = "plain" },
		"unrelated subject": func(j *journey) { j.Application.Document.Subject = "SYN-PERSON-000002" },
		"expired document":  func(j *journey) { j.Application.Document.Expires = j.Application.Submitted },
		"missing purpose":   func(j *journey) { j.Application.Consent.Purposes = j.Application.Consent.Purposes[:1] },
		"expired consent":   func(j *journey) { j.Application.Consent.Expires = j.Application.Submitted },
		"case replay":       func(j *journey) { j.Application.Case = "SYN-CASE-000002" },
		"wrong pack":        func(j *journey) { j.Application.Rules = "untrusted" },
		"future":            func(j *journey) { j.AsOf = j.Application.Submitted },
		"stale":             func(j *journey) { j.Events = j.Events[:2]; j.Events[1].Received = j.AsOf },
		"early":             func(j *journey) { j.Events[1].Received = j.Events[0].Received },
		"missing request":   func(j *journey) { j.Events = j.Events[1:] },
		"nonce collision":   func(j *journey) { j.Events[2].Message.Nonce = j.Events[1].Message.Nonce },
		"reordered":         func(j *journey) { j.Events = j.Events[2:] },
		"early FX":          func(j *journey) { j.Events = j.Events[10:] },
		"unmasked account":  func(j *journey) { e := &j.Events[3]; e.Message.Token = "raw"; sign(t, e, e.Message.Owner) },
		"conflicting terminal response": func(j *journey) {
			e := j.Events[11]
			e.Message.Status = "REJECTED"
			e.Message.Nonce = "SYN-EVT-888888"
			sign(t, &e, e.Message.Owner)
			j.Events = append(j.Events[:12], e)
		},
		"decision after rejection": func(j *journey) { j.Events[1] = sample(t, "rejected").Events[1] },
	} {
		t.Run(name, func(t *testing.T) {
			j := sample(t, "journey")
			alter(&j)
			dir := filepath.Join(t.TempDir(), "vault")
			if data, err := Replay(root, save(t, j), dir); err == nil || data != nil {
				t.Fatal("accepted")
			}
			if _, err := os.Stat(dir); !os.IsNotExist(err) {
				t.Fatal("wrote invalid journey")
			}
		})
	}
}

func TestWithdrawalAndRejection(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	dir := filepath.Join(t.TempDir(), "vault")
	j := sample(t, "journey")
	after := j.Events[2]
	e := event{Message: message{Nonce: "SYN-EVT-888888", Application: after.Message.Application, Owner: "APPLICANT", Stage: "CONSENT", Status: "REVOKED", At: after.Received}, Received: after.Received}
	j.Events = append(j.Events[:2], e)
	data, err := Replay(root, save(t, j), dir)
	if err != nil || state(t, data).Status != "REVOKED" {
		t.Fatal("withdrawal", err)
	}
	j.Events = append(j.Events, after)
	if _, err = Replay(root, save(t, j), dir); err == nil {
		t.Fatal("accepted after withdrawal")
	}
	if _, err = Replay(root, fixtures+"journey.json", dir); err == nil {
		t.Fatal("replaced revoked history")
	}
	dir = filepath.Join(t.TempDir(), "denied")
	data, err = Replay(root, fixtures+"rejected.json", dir)
	if err != nil || state(t, data).Status != "REJECTED" {
		t.Fatal("rejection", err)
	}
	if _, err = Replay(root, fixtures+"verified.json", dir); err == nil {
		t.Fatal("rewrote rejection")
	}
}

func TestAccessBoundaries(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "vault")
	t.Setenv("ONEMARKET_ENV", "PROD")
	if _, err := Replay(root, fixtures+"journey.json", dir); err == nil {
		t.Fatal("environment")
	}
	t.Setenv("ONEMARKET_ENV", "SIM")
	b, err := os.ReadFile(fixtures + "application.json")
	if err != nil {
		t.Fatal(err)
	}
	for _, field := range []string{`"decision":"APPROVED",`, `"events":[],`, `"email":"sensitive",`} {
		input := filepath.Join(t.TempDir(), "bad.json")
		if err = os.WriteFile(input, []byte(strings.Replace(string(b), "{", "{"+field, 1)), 0600); err != nil {
			t.Fatal(err)
		}
		if _, err = Replay(root, input, dir); err == nil || strings.Contains(err.Error(), "sensitive") {
			t.Fatal("invalid input was accepted or echoed")
		}
	}
}

func TestTrackingDecisionIsIndependentOfAccess(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "vault")
	t.Setenv("ONEMARKET_ENV", "SIM")
	j := sample(t, "journey")
	j.Events[11].Message.Status = "REJECTED"
	sign(t, &j.Events[11], "STUB_AD")
	last := j.Events[13]
	last.Message.Nonce = "SYN-EVT-000015"
	last.Message.Status = "APPROVED"
	last.Message.At = "2026-12-14T10:16:00.000000000Z"
	last.Received = "2026-12-14T10:21:00.000000000Z"
	sign(t, &last, "STUB_AD")
	j.AsOf = last.Received
	j.Events = append(j.Events, last)
	data, err := Replay(root, save(t, j), dir)
	if err != nil {
		t.Fatal(err)
	}
	s := state(t, data)
	if s.Status != "APPROVED" || s.Requests[5].Status != "REJECTED" || s.Requests[6].Status != "APPROVED" || s.Requests[6].Updated != last.Message.At {
		t.Fatal(s)
	}
	// One nanosecond beyond the configured delivery window is too late.
	j.AsOf = "2026-12-14T10:21:00.000000001Z"
	j.Events[14].Received = j.AsOf
	if _, err = Replay(root, save(t, j), filepath.Join(t.TempDir(), "late")); err == nil {
		t.Fatal("late callback")
	}
}
