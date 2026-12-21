package settlement

import (
	"cmp"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"

	"onemarket/go/common/canonjson"
	"onemarket/go/internal/reference"
)

const (
	receiptSchema   = "onemarket.sim.receipt.v1"
	genesis         = "GENESIS"
	maxDeliveries   = 1024
	maxDeliveryLegs = 512
)

var deliveryID = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$`)

// Only encode the closed output types here. Untrusted inputs and the
// persisted receipt log always go through the standard archive codec.
var (
	appendScenario = canonjson.StructAppender[portfolioScenario]()
	appendState    = canonjson.StructAppender[portfolioState]()
	appendAck      = canonjson.StructAppender[receiptAck]()
)

type delivery struct {
	ID string `json:"delivery_id"`
	portfolioScenario
}

type receiptRecord struct {
	Schema    string   `json:"schema"`
	Sequence  int      `json:"sequence"`
	Previous  string   `json:"previous"`
	Delivery  delivery `json:"delivery"`
	StateHash string   `json:"state_hash"`
}

type receiptAck struct {
	Head       string          `json:"head"`
	Sequence   int             `json:"sequence"`
	Projection portfolioResult `json:"projection"`
}

// Only the commands and verified result hashes are persisted. This working
// set is private to one replay/append attempt and is discarded on any error.
type receiptHistory struct {
	source  portfolioSource
	asOf    string
	seen    map[string]bool
	legs    map[legKey]Receipt
	ordered []Receipt
	last    portfolioResult
	scratch []byte
}

func compareLeg(a, b Receipt) int {
	if c := cmp.Compare(a.TradeID, b.TradeID); c != 0 {
		return c
	}
	return cmp.Compare(a.Leg, b.Leg)
}

func (h *receiptHistory) advance(d delivery) (portfolioResult, error) {
	if !deliveryID.MatchString(d.ID) || h.seen[d.ID] || d.Label != reference.Label || d.Head != h.source.head ||
		d.Settlement != h.source.pin || d.Receipts == nil || len(d.Receipts) > maxDeliveryLegs || d.AsOf < h.asOf {
		return portfolioResult{}, errors.New("invalid, duplicate or unbound receipt delivery")
	}
	if len(h.seen) == 0 && (d.AsOf != h.source.cfg.Date || len(d.Receipts) != 0) {
		return portfolioResult{}, errors.New("first delivery must open an empty trade-date ledger")
	}
	h.seen[d.ID] = true
	changed := h.asOf != d.AsOf
	h.asOf = d.AsOf
	before := len(h.ordered)
	for _, r := range d.Receipts {
		key := legKey{r.TradeID, r.Leg}
		if prior, ok := h.legs[key]; ok {
			if prior != r {
				return portfolioResult{}, errors.New("conflicting leg confirmation")
			}
			continue
		}
		h.legs[key] = r
		h.ordered = append(h.ordered, r)
		changed = true
	}
	if !changed && h.last.Hash != "" {
		return h.last, nil
	}
	// Only the scenario encoding and a single projection borrow this list.
	// No published state retains it. Keep the canonical non-null empty array.
	switch len(h.ordered) - before {
	case 0:
		if h.ordered == nil {
			h.ordered = []Receipt{}
		}
	case 1:
		next := h.ordered[before]
		i, _ := slices.BinarySearchFunc(h.ordered[:before], next, compareLeg)
		h.ordered = slices.Insert(h.ordered[:before], i, next)
	default:
		slices.SortFunc(h.ordered, compareLeg)
	}
	scenario := d.portfolioScenario
	scenario.Receipts = h.ordered
	data, err := appendScenario(h.scratch[:0], scenario)
	if err != nil {
		return portfolioResult{}, err
	}
	state, err := h.source.project(scenario, reference.Hash(data))
	if err != nil {
		return portfolioResult{}, err
	}
	h.scratch, err = appendState(data[:0], state)
	if err != nil {
		return portfolioResult{}, err
	}
	h.last = portfolioResult{reference.Hash(h.scratch), state}
	return h.last, nil
}

// Replay the entire chain, even when a lost reply refers to an earlier
// delivery. Matching only the delivery ID would allow altered retries.
func (s portfolioSource) receive(a *reference.Archive, expected string, batch []delivery) (receiptAck, error) {
	if a.Count() > maxDeliveries {
		return receiptAck{}, errors.New("receipt archive exceeds revision limit")
	}
	h := receiptHistory{source: s, seen: map[string]bool{}, legs: map[legKey]Receipt{}}
	tip := receiptAck{Head: genesis}
	var retry receiptAck
	for i := 1; i <= a.Count(); i++ {
		var rec receiptRecord
		digest, err := a.Get(i, &rec)
		if err != nil {
			return receiptAck{}, err
		}
		if rec.Schema != receiptSchema || rec.Sequence != i || rec.Previous != tip.Head {
			return receiptAck{}, fmt.Errorf("broken receipt chain at revision %d", i)
		}
		projection, err := h.advance(rec.Delivery)
		if err != nil {
			return receiptAck{}, fmt.Errorf("receipt revision %d: %w", i, err)
		}
		if rec.StateHash != projection.Hash {
			return receiptAck{}, fmt.Errorf("receipt projection mismatch at revision %d", i)
		}
		tip = receiptAck{digest, i, projection}
		if len(batch) > 0 && expected == rec.Previous {
			if !batch[0].equal(rec.Delivery) {
				return receiptAck{}, errors.New("conflicting receipt retry")
			}
			expected, batch = tip.Head, batch[1:]
			retry = tip
		}
	}
	if len(batch) == 0 && retry.Sequence != 0 {
		return retry, nil
	}
	if tip.Head != expected {
		return receiptAck{}, errors.New("stale or missing receipt head")
	}
	if len(batch) > maxDeliveries-tip.Sequence {
		return receiptAck{}, errors.New("receipt revision limit reached")
	}
	for _, next := range batch {
		projection, err := h.advance(next)
		if err != nil {
			return receiptAck{}, fmt.Errorf("receipt revision %d: %w", tip.Sequence+1, err)
		}
		rec := receiptRecord{receiptSchema, tip.Sequence + 1, tip.Head, next, projection.Hash}
		digest, err := a.PutDigest(rec.Sequence, rec)
		if err != nil {
			return receiptAck{}, err
		}
		tip = receiptAck{digest, rec.Sequence, projection}
	}
	if tip.Sequence == 0 {
		return receiptAck{}, errors.New("empty receipt archive")
	}
	return tip, nil
}

func (d delivery) equal(other delivery) bool {
	return d.ID == other.ID && d.Label == other.Label && d.Head == other.Head && d.Settlement == other.Settlement &&
		d.AsOf == other.AsOf && d.Receipts != nil && slices.Equal(d.Receipts, other.Receipts)
}

// Resolve the parent only. WithArchive must still see and reject any
// symlink in the final component.
func archivePath(path string) (string, error) {
	abs, err := filepath.Abs(path)
	if err != nil {
		return "", err
	}
	parent, err := filepath.EvalSymlinks(filepath.Dir(abs))
	if err != nil {
		return "", err
	}
	return filepath.Join(parent, filepath.Base(abs)), nil
}

// Reject overlapping directories before WithArchive can create a child
// inside the read-only trading archive. Check filesystem identities as well
// as names because hosts can have case-insensitive or aliased paths.
func separateArchives(source, target string) error {
	for _, pair := range [][2]string{{source, target}, {target, source}} {
		info, err := os.Stat(pair[0])
		if os.IsNotExist(err) {
			continue
		}
		if err != nil {
			return err
		}
		path := pair[1]
		for {
			ancestor, e := os.Stat(path)
			if e != nil && !os.IsNotExist(e) {
				return e
			}
			if e == nil && os.SameFile(info, ancestor) {
				return errors.New("receipt and portfolio archives must be separate")
			}
			if filepath.Dir(path) == path {
				break
			}
			path = filepath.Dir(path)
		}
	}
	return nil
}

// RunReceipts verifies the closed source before acquiring a receipt lock.
// No deliveries reads the exact current head. Each revision is individually
// durable. To recover a committed prefix, retry with the original parent.
func RunReceipts(root, opening, portfolio, head, inbox, expected string, paths ...string) ([]byte, error) {
	if os.Getenv("ONEMARKET_ENV") != "SIM" || expected == "" || inbox == "" || portfolio == "" {
		return nil, errors.New("SIM, two archive paths and an expected receipt head required")
	}
	portfolio, err := archivePath(portfolio)
	if err != nil {
		return nil, err
	}
	inbox, err = archivePath(inbox)
	if err != nil {
		return nil, err
	}
	if err := separateArchives(portfolio, inbox); err != nil {
		return nil, err
	}
	if len(paths) > maxDeliveries {
		return nil, errors.New("too many deliveries")
	}
	batch := make([]delivery, len(paths))
	var total int64
	for i, path := range paths {
		info, err := os.Lstat(path)
		if err != nil || !info.Mode().IsRegular() || info.Size() > (64<<20)-total {
			return nil, errors.New("invalid or oversized delivery input")
		}
		total += info.Size()
		if _, err := reference.Read(path, &batch[i]); err != nil {
			return nil, err
		}
	}
	s, err := settlementSource(root, opening, portfolio, head)
	if err != nil {
		return nil, err
	}
	var result receiptAck
	err = reference.WithArchive(inbox, len(batch) > 0, func(a *reference.Archive) error {
		var e error
		result, e = s.receive(a, expected, batch)
		return e
	})
	if err != nil {
		return nil, err
	}
	return appendAck(nil, result)
}
