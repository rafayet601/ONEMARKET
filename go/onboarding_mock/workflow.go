// Package onboarding implements a synthetic, offline investor journey.
// Decisions are evidence from named stubs. This package cannot sign one.
package onboarding

import (
	"errors"
	"regexp"
	"slices"

	"onemarket/go/common/envelope"
	ref "onemarket/go/internal/reference"
)

const domain = "onemarket.access.callback.v1"

type partner struct {
	Stage   string `json:"stage"`
	Owner   string `json:"owner"`
	Key     string `json:"public_key"`
	Account bool   `json:"account_required"`
}
type rules struct {
	Consent string    `json:"consent_version"`
	Window  int64     `json:"delivery_window_ns"`
	Stages  []partner `json:"stages"`
}

type document struct {
	ID      string `json:"document_id"`
	Subject string `json:"subject"`
	Expires string `json:"expires_at"`
}
type consent struct {
	Version  string   `json:"version"`
	Purposes []string `json:"purposes"`
	Granted  string   `json:"granted_at"`
	Expires  string   `json:"expires_at"`
}
type application struct {
	Label     string   `json:"label"`
	Rules     string   `json:"rule_set_id"`
	Case      string   `json:"case_id"`
	Applicant string   `json:"applicant"`
	Document  document `json:"document"`
	Consent   consent  `json:"consent"`
	Submitted string   `json:"submitted_at"`
}
type message struct {
	Application string `json:"application_hash"`
	Nonce       string `json:"nonce"`
	ID          string `json:"request_id"`
	Stage       string `json:"stage"`
	Owner       string `json:"owner"`
	Status      string `json:"status"`
	Token       string `json:"account_token"`
	Requested   string `json:"requested_at"`
	At          string `json:"occurred_at"`
}
type event struct {
	Message   message `json:"message"`
	Signature string  `json:"signature"`
	Received  string  `json:"received_at"`
}
type journey struct {
	Application application `json:"application"`
	Events      []event     `json:"events"`
	AsOf        string      `json:"as_of"`
}

// Request is the safe status view. The private records retain signatures
// and opaque account tokens for review, never in the public status stream.
type Request struct {
	ID       string `json:"request_id"`
	Stage    string `json:"stage"`
	Owner    string `json:"owner"`
	Status   string `json:"status"`
	Created  string `json:"requested_at"`
	Updated  string `json:"updated_at"`
	Evidence string `json:"evidence_hash"`
}
type State struct {
	Label       string    `json:"label"`
	Rules       string    `json:"rule_set_id"`
	Case        string    `json:"case_id"`
	Application string    `json:"application_hash"`
	AsOf        string    `json:"as_of"`
	Status      string    `json:"status"`
	Next        string    `json:"next_stage"`
	Requests    []Request `json:"requests"`
}

var (
	caseID     = regexp.MustCompile(`^SYN-CASE-[0-9]{6}$`)
	subject    = regexp.MustCompile(`^SYN-PERSON-[0-9]{6}$`)
	documentID = regexp.MustCompile(`^SYN-ID-[0-9]{6}$`)
	requestID  = regexp.MustCompile(`^SYN-REQ-[0-9]{6}$`)
	nonce      = regexp.MustCompile(`^SYN-EVT-[0-9]{6}$`)
	account    = regexp.MustCompile(`^SYN-REF-[0-9]{8}$`)
)

func (r rules) valid() bool {
	if r.Window <= 0 || r.Consent == "" || len(r.Stages) != 5 {
		return false
	}
	keys := map[string]bool{}
	owners := map[string]string{"IDENTITY": "STUB_IDENTITY", "NITA": "STUB_AD", "BO": "STUB_CDBL", "CUSTODIAN": "STUB_CUSTODIAN", "BROKER": "STUB_BROKER"}
	for i, p := range r.Stages {
		if (i == 0 && p.Stage != "IDENTITY") || p.Owner == "" || owners[p.Stage] != p.Owner || !ref.PublicKey(p.Key) || keys[p.Key] {
			return false
		}
		keys[p.Key] = true
		delete(owners, p.Stage)
	}
	return len(owners) == 0
}

func (a application) validate(p ref.Pack[rules], id string) error {
	c, d := a.Consent, a.Document
	if !p.Rules.valid() || a.Label != ref.Label || a.Rules != id || !caseID.MatchString(a.Case) || !subject.MatchString(a.Applicant) ||
		!documentID.MatchString(d.ID) || d.Subject != a.Applicant || !ref.Timestamp(d.Expires) || d.Expires <= a.Submitted ||
		!ref.Timestamp(a.Submitted) || a.Submitted[:10] < p.Effective || c.Version != p.Rules.Consent ||
		!slices.Equal(c.Purposes, []string{"IDENTITY", "PARTNER_SHARING", "REQUEST_TRACKING"}) ||
		!ref.Timestamp(c.Granted) || c.Granted > a.Submitted || !ref.Timestamp(c.Expires) || c.Expires <= a.Submitted {
		return errors.New("invalid synthetic application, consent or document")
	}
	return nil
}

// Replay validates the entire proposed history before writing. The first
// private record holds the vault entry. A shorter history cannot undo a
// rejection, withdrawal or previously accepted callback.
func Replay(root, input, vault string) ([]byte, error) {
	p, id, err := ref.Load[rules](root, "syn-access", "onboarding")
	if err != nil {
		return nil, err
	}
	var j journey
	if _, err = ref.Read(input, &j); err != nil {
		return nil, errors.New("invalid journey document")
	}
	a := j.Application
	if err = a.validate(p, id); err != nil {
		return nil, err
	}
	state, events, err := j.project(p.Rules)
	if err != nil {
		return nil, err
	}
	err = ref.WithArchive(vault, true, func(log *ref.Archive) error {
		if log.Count() > len(events)+1 {
			return errors.New("truncated history")
		}
		if err := log.Put(1, a); err != nil {
			return err
		}
		for i, e := range events {
			if err := log.Put(i+2, e); err != nil {
				return err
			}
		}
		return nil
	})
	if err != nil {
		return nil, err
	}
	return ref.Canonical(state)
}

func (j journey) project(r rules) (State, []event, error) {
	a := j.Application
	raw, err := ref.Canonical(a)
	if err != nil {
		return State{}, nil, err
	}
	s := State{Label: a.Label, Rules: a.Rules, Case: a.Case, Application: ref.Hash(raw), AsOf: j.AsOf, Status: "PENDING", Next: r.Stages[0].Stage, Requests: []Request{}}
	if !ref.Timestamp(j.AsOf) || j.AsOf < a.Submitted {
		return State{}, nil, errors.New("invalid workflow clock")
	}
	expiry := min(a.Document.Expires, a.Consent.Expires)
	idx := map[string]int{}
	seen := map[string]event{}
	var history []event
	last := a.Submitted
	var ad partner
	for _, p := range r.Stages {
		if p.Stage == "NITA" {
			ad = p
		}
	}
	stage := 0
	for _, e := range j.Events {
		m := e.Message
		if prior, ok := seen[m.Nonce]; ok {
			if prior != e {
				return State{}, nil, errors.New("conflicting event")
			}
			continue
		}
		received, er := envelope.ParseTime(e.Received)
		occurred, et := envelope.ParseTime(m.At)
		if er != nil || et != nil || occurred > received || received-occurred > r.Window || e.Received < last || e.Received > j.AsOf || e.Received >= expiry ||
			m.Application != s.Application || !nonce.MatchString(m.Nonce) || s.Status == "REVOKED" || s.Status == "REJECTED" {
			return State{}, nil, errors.New("stale or unrelated event")
		}
		last = e.Received
		seen[m.Nonce] = e
		history = append(history, e)
		if m.Status == "REVOKED" {
			if e.Signature != "" || m.Owner != "APPLICANT" || m.Stage != "CONSENT" || m.ID != "" || m.Token != "" || m.Requested != "" || m.At != e.Received {
				return State{}, nil, errors.New("invalid withdrawal")
			}
			s.Status = "REVOKED"
			s.Next = ""
			continue
		}
		tracking := m.Stage == "FX" || m.Stage == "REPATRIATION"
		authority := ad
		if !tracking && stage < len(r.Stages) {
			authority = r.Stages[stage]
		}
		if !requestID.MatchString(m.ID) || m.Owner != authority.Owner || (tracking && s.Status != "APPROVED") || (!tracking && m.Stage != s.Next) || m.Stage == "" {
			return State{}, nil, errors.New("unexpected request or authority")
		}
		i, exists := idx[m.ID]
		if m.Status == "REQUESTED" {
			if exists || e.Signature != "" || m.Token != "" || m.Requested != m.At || m.At != e.Received || (!tracking && len(s.Requests) > stage) {
				return State{}, nil, errors.New("invalid request")
			}
			idx[m.ID] = len(s.Requests)
			s.Requests = append(s.Requests, Request{ID: m.ID, Stage: m.Stage, Owner: m.Owner, Status: m.Status, Created: m.At, Updated: m.At})
			continue
		}
		if !exists {
			return State{}, nil, errors.New("unknown request")
		}
		if err := s.Requests[i].apply(e, authority, tracking); err != nil {
			return State{}, nil, err
		}
		if tracking || m.Status == "IN_REVIEW" {
			continue
		}
		if m.Status == "REJECTED" {
			s.Status = "REJECTED"
			s.Next = ""
			continue
		}
		stage++
		if stage == len(r.Stages) {
			s.Status = "APPROVED"
			s.Next = ""
		} else {
			s.Next = r.Stages[stage].Stage
		}
	}
	if j.AsOf >= expiry && s.Status != "REVOKED" && s.Status != "REJECTED" {
		s.Status = "EXPIRED"
		s.Next = ""
	}
	return s, history, nil
}

// apply is the only place a request can leave REQUESTED. The signature binds
// both the private application digest and the original request creation time.
func (q *Request) apply(e event, authority partner, tracking bool) error {
	m := e.Message
	if !ref.Verify(domain, authority.Key, e.Signature, m) {
		return errors.New("unverified callback")
	}
	if q.Stage != m.Stage || q.Owner != m.Owner || q.Created != m.Requested || m.At < q.Updated {
		return errors.New("mismatched callback")
	}
	if q.Status != "REQUESTED" && q.Status != "IN_REVIEW" {
		return errors.New("terminal request")
	}
	switch m.Status {
	case "IN_REVIEW":
		if q.Status == m.Status {
			return errors.New("duplicate review")
		}
	case "APPROVED", "REJECTED":
	default:
		return errors.New("invalid decision")
	}
	if !tracking && authority.Account && m.Status == "APPROVED" {
		if !account.MatchString(m.Token) {
			return errors.New("account token required")
		}
	} else if m.Token != "" {
		return errors.New("unexpected account reference")
	}
	body, err := ref.Canonical(e)
	if err != nil {
		return err
	}
	q.Status, q.Updated, q.Evidence = m.Status, m.At, ref.Hash(body)
	return nil
}

// Status reconstructs a private archive without needing the applicant input.
// Its as-of clock must include every recorded event.
func Status(root, vault, asOf string) ([]byte, error) {
	p, id, err := ref.Load[rules](root, "syn-access", "onboarding")
	if err != nil {
		return nil, err
	}
	j := journey{AsOf: asOf}
	err = ref.WithArchive(vault, false, func(log *ref.Archive) error {
		if _, err := log.Get(1, &j.Application); err != nil {
			return err
		}
		if err := j.Application.validate(p, id); err != nil {
			return err
		}
		for i := 2; i <= log.Count(); i++ {
			var e event
			if _, err := log.Get(i, &e); err != nil {
				return err
			}
			j.Events = append(j.Events, e)
		}
		return nil
	})
	if err != nil {
		return nil, errors.New("unavailable vault")
	}
	state, events, err := j.project(p.Rules)
	if err != nil || len(events) != len(j.Events) {
		return nil, errors.New("invalid archived journey")
	}
	return ref.Canonical(state)
}
