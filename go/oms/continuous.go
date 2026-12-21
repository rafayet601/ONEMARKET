package oms

import (
	"crypto/sha256"
	"encoding/binary"
	"errors"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"reflect"
	"time"
	"unicode/utf8"

	"onemarket/go/internal/reference"
	"onemarket/go/internal/runenv"
)

// PortfolioConfig is a synthetic opening ledger. Account and instrument
// arrays are canonical and strictly sorted. Shares align with Instruments.
type PortfolioConfig struct {
	Label          string           `json:"label"`
	Date           string           `json:"business_date"`
	Step           int64            `json:"step_ns"`
	Instruments    []int64          `json:"instruments"`
	Accounts       []OpeningAccount `json:"accounts"`
	MemberEnabled  bool             `json:"member_enabled"`
	SessionEnabled bool             `json:"session_enabled"`
	RiskAvailable  bool             `json:"risk_available"`
}

type OpeningAccount struct {
	ID       string  `json:"account"`
	Cash     int64   `json:"cash_minor"`
	Shares   []int64 `json:"shares"`
	Entitled []bool  `json:"entitled"`
}

type Instruction struct {
	Account    string `json:"account"`
	Key        string `json:"key"`
	Instrument int64  `json:"instrument_id"`
	Action     string `json:"action"`
	Price      int64  `json:"price_ticks"`
	Qty        int64  `json:"qty_units"`
	Target     int64  `json:"target_order"`
	Automated  bool   `json:"automated"`
	Replaces   int64  `json:"replaces,omitempty"`
}

type Wave struct {
	Requests []Instruction `json:"requests"`
	Kill     bool          `json:"kill"`
	Close    bool          `json:"close"`
}

type Outcome struct {
	Status string `json:"status"`
	Rule   string `json:"rule_set_id"`
	Order  int64  `json:"order_id"`
	Retry  bool   `json:"retry"`
}

type Execution struct {
	ID         string `json:"id"`
	Instrument int64  `json:"instrument_id"`
	Buy        int64  `json:"buy_order_id"`
	Sell       int64  `json:"sell_order_id"`
	Price      int64  `json:"price_ticks"`
	Qty        int64  `json:"qty_units"`
}

type AccountState struct {
	Account  string  `json:"account"`
	Cash     int64   `json:"cash_minor"`
	Held     int64   `json:"held_minor"`
	Shares   []int64 `json:"shares"`
	Reserved []int64 `json:"reserved"`
}

type WaveRecord struct {
	Schema    string         `json:"schema"`
	Label     string         `json:"label"`
	Opening   string         `json:"opening_sha256"`
	Previous  string         `json:"previous"`
	Sequence  int            `json:"sequence"`
	Wave      Wave           `json:"wave"`
	Decisions []Outcome      `json:"decisions"`
	Trades    []Execution    `json:"trades"`
	Accounts  []AccountState `json:"accounts"`
	Killed    bool           `json:"killed"`
	Book      string         `json:"book_sha256"`
	Open      string         `json:"open_sha256"`
	Live      int            `json:"live_orders"`
}

type Acknowledgement struct {
	Head   string     `json:"head"`
	Record WaveRecord `json:"record"`
}

type lane struct {
	*Session
	next      int64
	local     map[int64]int64 // exchange command ID -> broker ID
	wire      []int64         // broker ID -> exchange command ID, zero sentinel
	execution executionBook
}
type instructionReceipt struct {
	input  Instruction
	result Outcome
}

type portfolio struct {
	config         PortfolioConfig
	opening        string
	cash           map[string]funds
	totalCash      int64
	lanes          map[int64]*lane
	seen           map[clientKey]instructionReceipt
	gateway        string
	book           *bookPipe
	spare          *batchGate
	spareSince     time.Time
	timing         *waveTiming // optional diagnostics, never part of the record
	count          int64
	killed, closed bool
}

type matchingRules struct {
	Method  string `json:"matching"`
	Pricing string `json:"pricing"`
	Replace string `json:"replace"`
	Low     int64  `json:"min_price_ticks"`
	High    int64  `json:"max_price_ticks"`
	Tick    int64  `json:"tick"`
	Lot     int64  `json:"lot"`
	Max     int64  `json:"max_qty_units"`
}

func marketRules(fixtures string) (Rules, error) {
	var r Rules
	if _, err := reference.Read(filepath.Join(fixtures, "risk.json"), &r); err != nil {
		return r, err
	}
	var pack reference.Pack[matchingRules]
	digest, err := reference.Read(filepath.Join(fixtures, "syn-book.r1.json"), &pack)
	if err != nil {
		return r, err
	}
	if r.Market != "sha256:"+digest || !r.STP || r.Currency != "BDT" || pack.Label != reference.Label ||
		pack.Scope != "market" || pack.Name != "syn-book" || pack.Revision != 1 || pack.Schema != "onemarket.rule_pack.v1" ||
		pack.Effective != r.Effective || len(pack.Blocked) != 0 || len(pack.Requires) != 0 ||
		pack.Rules != (matchingRules{"PRICE_TIME", "RESTING", "RESET_PRIORITY", r.Low, r.High, r.Tick, r.Lot, r.Max}) {
		return r, errors.New("unsupported or inconsistent synthetic reference")
	}
	return r, nil
}

func startPortfolio(cfg PortfolioConfig, fixtures, bin string) (*portfolio, error) {
	if _, err := runenv.Parse(os.Getenv("ONEMARKET_ENV")); err != nil {
		return nil, err
	}
	n := len(cfg.Instruments)
	if cfg.Label != reference.Label || n < 1 || n > 1024 || len(cfg.Accounts) < 1 || len(cfg.Accounts) > 4096 ||
		n*len(cfg.Accounts) > 32768 || cfg.Step < 1 || cfg.Step > 1000000000 {
		return nil, errors.New("invalid continuous opening bounds")
	}
	base, err := marketRules(fixtures)
	if err != nil {
		return nil, err
	}
	p := &portfolio{config: cfg, cash: make(map[string]funds), lanes: make(map[int64]*lane),
		seen: make(map[clientKey]instructionReceipt), gateway: filepath.Join(bin, "risk_gateway", "risk-gateway")}
	last := ""
	for _, a := range cfg.Accounts {
		if a.ID <= last || !utf8.ValidString(a.ID) || len(a.ID) > 64 || a.Cash < 0 || a.Cash > math.MaxInt64-p.totalCash ||
			len(a.Shares) != n || len(a.Entitled) != n {
			return nil, errors.New("invalid or unsorted opening accounts")
		}
		last = a.ID
		p.cash[a.ID] = funds{cash: a.Cash}
		p.totalCash += a.Cash
	}
	rates := map[string]counter{}
	rules := make([]Rules, n)
	for i, id := range cfg.Instruments {
		if i > 0 && id <= cfg.Instruments[i-1] {
			return nil, errors.New("unsorted or duplicate instrument")
		}
		rules[i] = base
		rules[i].Instrument = id
		balances := map[string]Balance{}
		for _, a := range cfg.Accounts {
			balances[a.ID] = Balance{Shares: a.Shares[i]}
		}
		s, err := New(cfg.Date, rules[i], balances)
		if err != nil {
			return nil, err
		}
		s.rates, s.shared = rates, p.cash
		// No authoritative freshness source is present in offline replay.
		s.SetControls(Controls{MemberEnabled: cfg.MemberEnabled, SessionEnabled: cfg.SessionEnabled,
			RiskAvailable: cfg.RiskAvailable, InstrumentEnabled: true})
		for _, a := range cfg.Accounts {
			s.Enable(a.ID, a.Entitled[i])
		}
		p.lanes[id] = &lane{Session: s, local: make(map[int64]int64), wire: []int64{0},
			execution: newExecutionBook()}
	}
	raw, err := reference.Canonical(struct {
		Config PortfolioConfig `json:"config"`
		Rules  []Rules         `json:"rules"`
	}{cfg, rules})
	if err != nil {
		return nil, err
	}
	p.opening = reference.Hash(raw)
	p.book, err = startBook(filepath.Join(bin, "exchange_sim", "continuous-book"), rules)
	if err != nil {
		return nil, err
	}
	return p, nil
}

func (q Instruction) validIdentity() bool {
	return len(q.Account) > 0 && len(q.Account) <= 64 && len(q.Key) > 0 && len(q.Key) <= 128 && len(q.Action) <= 16 &&
		utf8.ValidString(q.Account) && utf8.ValidString(q.Key) && utf8.ValidString(q.Action)
}

func (p *portfolio) decide(q Instruction, rec *WaveRecord) (Outcome, error) {
	key := clientKey{q.Account, q.Key}
	if !q.validIdentity() {
		return Outcome{}, errors.New("invalid instruction identity")
	}
	if old, ok := p.seen[key]; ok {
		if old.input != q {
			return Outcome{Status: "CONFLICT"}, nil
		}
		result := old.result
		result.Retry = true
		return result, nil
	}
	result := Outcome{Status: "DENIED"}
	if l := p.lanes[q.Instrument]; l != nil {
		var err error
		result, err = l.route(p, q, rec)
		if err != nil {
			return Outcome{}, err
		}
	}
	p.seen[key] = instructionReceipt{q, result}
	return result, nil
}

func (l *lane) cancel(p *portfolio, o *Order) error {
	c := command{l.next + 1, l.wire[o.ID], "CANCEL", 0, 0}
	if _, err := p.applyBook(l.rules.Instrument, c); err != nil {
		return err
	}
	if err := l.execution.cancel(c.Order, o); err != nil {
		return err
	}
	if err := l.Notice(o.ID, "CANCELED"); err != nil {
		return err
	}
	l.next = c.ID
	return nil
}

// The portfolio owns all lanes and has already checked the complete
// instruction's idempotency key, including the original exchange ID.
func (l *lane) amend(p *portfolio, prior *Order, request Request) (Decision, error) {
	b, err := l.released(prior)
	if err != nil {
		return Decision{}, err
	}
	d := Decision{RuleID: l.ruleID, Status: l.authorize(request, &b)}
	if d.Status != "ROUTED" {
		return d, nil
	}
	// No external receipt or intervening request between cancel and new.
	// Any worker or reconciliation failure discards the private wave.
	if err := l.cancel(p, prior); err != nil {
		return Decision{}, err
	}
	d.Order = l.accept(request, b)
	return d, nil
}

func (l *lane) route(p *portfolio, q Instruction, rec *WaveRecord) (Outcome, error) {
	d := Outcome{Rule: l.ruleID, Status: "INVALID_ORDER"}
	if q.Action == "CANCEL" {
		if q.Target < 1 || q.Price != 0 || q.Qty != 0 || q.Automated || q.Replaces != 0 {
			return d, nil
		}
		o := l.live(l.local[q.Target])
		if o == nil || o.Account != q.Account || !l.enabled[q.Account] {
			d.Status = "NOT_OPEN"
			return d, nil
		}
		if err := l.cancel(p, o); err != nil {
			return d, err
		}
		d.Status, d.Order = "CANCELED", q.Target
		return d, nil
	}
	if q.Target != 0 {
		return d, nil
	}
	var prior *Order
	if q.Replaces != 0 {
		if q.Replaces < 0 || q.Automated || (q.Action != "BUY" && q.Action != "SELL") {
			return d, nil
		}
		prior = l.live(l.local[q.Replaces])
		if prior == nil || prior.Account != q.Account || !l.enabled[q.Account] {
			d.Status = "NOT_OPEN"
			return d, nil
		}
		if prior.Side != q.Action {
			return d, nil
		}
	}
	if err := l.Advance(p.count * p.config.Step); err != nil {
		return d, err
	}
	var start time.Time
	var matched time.Duration
	if p.timing != nil {
		start = time.Now()
		matched = p.timing.Match
	}
	request := Request{q.Account, q.Key, q.Action, q.Instrument, q.Price, q.Qty, q.Automated}
	var decision Decision
	if prior == nil {
		decision = l.Submit(request)
	} else {
		var err error
		decision, err = l.amend(p, prior, request)
		if err != nil {
			return d, err
		}
	}
	if p.timing != nil {
		// The cancel command of an amendment already counts as book IPC.
		p.timing.Submit += time.Since(start) - (p.timing.Match - matched)
	}
	d.Status = decision.Status
	if d.Status == "GATE_DENIED" {
		return d, errors.New("risk worker unavailable or disagrees")
	}
	if d.Status != "ROUTED" {
		return d, nil
	}
	if prior != nil {
		d.Status = "REPLACED"
	}
	if decision.Order != int64(len(l.wire)) {
		return d, errors.New("unexpected local order ID")
	}
	c := command{l.next + 1, l.next + 1, q.Action, q.Price, q.Qty}
	fills, err := p.applyBook(q.Instrument, c)
	if err != nil {
		return d, err
	}
	if err := l.execution.verify(c, fills); err != nil {
		return d, err
	}
	l.next, d.Order = c.ID, c.Order
	l.local[c.Order] = decision.Order
	l.wire = append(l.wire, c.Order)
	for i, f := range fills {
		maker := f.Buy
		if maker == c.Order {
			maker = f.Sell
		}
		resting := l.live(l.local[maker])
		incoming := l.live(decision.Order)
		if resting == nil || incoming == nil || resting.Account == incoming.Account ||
			resting.Price != f.Price || f.Qty != min(resting.Remaining, incoming.Remaining) ||
			(q.Action == "BUY" && f.Buy != c.Order) || (q.Action == "SELL" && f.Sell != c.Order) {
			return d, errors.New("unverified resting execution")
		}
		id := fmt.Sprintf("C-%d-%d-%d", q.Instrument, c.ID, i+1)
		trade := Trade{"exchange-sim", l.date, id, l.rules.Market, q.Instrument, l.local[f.Buy], l.local[f.Sell], f.Price, f.Qty}
		fresh, err := l.Book(trade)
		if err != nil {
			return d, err
		}
		if !fresh {
			return d, errors.New("duplicate projection trade")
		}
		rec.Trades = append(rec.Trades, Execution{id, q.Instrument, f.Buy, f.Sell, f.Price, f.Qty})
	}
	return d, nil
}

// Recompute every hold from residual orders independently of accounting.
// The worker emits its own digest using exchange IDs, never broker IDs.
func (p *portfolio) reconcile(rec *WaveRecord) error {
	open := sha256.New()
	open.Write([]byte("onemarket.open.v1"))
	expected := map[string]int64{}
	remainingCash := p.totalCash
	for _, a := range p.config.Accounts {
		b := p.cash[a.ID]
		if b.cash < 0 || b.cash > remainingCash || b.held < 0 || b.held > b.cash {
			return errors.New("cash conservation")
		}
		remainingCash -= b.cash
		rec.Accounts = append(rec.Accounts, AccountState{Account: a.ID, Cash: b.cash, Held: b.held})
	}
	if remainingCash != 0 {
		return errors.New("cash total mismatch")
	}
	for _, id := range p.config.Instruments {
		l := p.lanes[id]
		before := rec.Live
		held := map[string]int64{}
		for _, o := range l.orders {
			if o.Remaining == 0 {
				continue
			}
			if o.Remaining < 0 || o.Remaining > o.Qty || rec.Wave.Close {
				return errors.New("invalid or outstanding order")
			}
			if !l.execution.side(o.Side).matches(l.wire[o.ID], &o) {
				return errors.New("execution index disagrees with live order")
			}
			rec.Live++
			var buy uint64
			if o.Side == "BUY" {
				buy = 1
				v, err := l.cost(o.Price, o.Remaining)
				if err != nil || v > p.cash[o.Account].held-expected[o.Account] {
					return errors.New("unfunded order")
				}
				expected[o.Account] += v
			} else {
				if o.Remaining > l.balances[o.Account].HeldShares-held[o.Account] {
					return errors.New("uncovered sale")
				}
				held[o.Account] += o.Remaining
			}
			for _, x := range [...]uint64{uint64(id), uint64(l.wire[o.ID]), buy, uint64(o.Price), uint64(o.Remaining)} {
				var buf [8]byte
				binary.LittleEndian.PutUint64(buf[:], x)
				open.Write(buf[:])
			}
		}
		if rec.Live-before != l.execution.live() {
			return errors.New("execution index disagrees with live count")
		}
		remainingShares := l.initialShares
		for i, a := range p.config.Accounts {
			b := l.balances[a.ID]
			if b.Shares < 0 || b.Shares > remainingShares || b.HeldShares != held[a.ID] || b.HeldShares > b.Shares {
				return errors.New("position or reservation mismatch")
			}
			remainingShares -= b.Shares
			state := &rec.Accounts[i]
			state.Shares = append(state.Shares, b.Shares)
			state.Reserved = append(state.Reserved, b.HeldShares)
		}
		if remainingShares != 0 {
			return errors.New("share conservation")
		}
	}
	for k, b := range p.cash {
		if expected[k] != b.held {
			return errors.New("cash reservation mismatch")
		}
	}
	hash, err := p.book.digest("OPEN")
	if err != nil {
		return err
	}
	if hash != fmt.Sprintf("%x", open.Sum(nil)) {
		return errors.New("open orders disagree")
	}
	rec.Open = hash
	rec.Book, err = p.book.digest("CHECK")
	return err
}

const maxRequests = 65536
const maxWaves = 1024

func (p *portfolio) project(seq int, previous string, w Wave) (WaveRecord, error) {
	return p.projectWave(seq, previous, w, nil)
}

// A replay group is only provided for records read directly from the
// locked archive. Each new wave owns and closes its own risk process.
func (p *portfolio) projectWave(seq int, previous string, w Wave, replay *replayRisk) (WaveRecord, error) {
	rec := WaveRecord{Schema: "onemarket.sim.portfolio.v1", Label: reference.Label, Opening: p.opening,
		Previous: previous, Sequence: seq, Wave: w, Decisions: []Outcome{}, Trades: []Execution{}}
	if p.closed || seq > maxWaves || len(w.Requests) > 512 || w.Requests == nil ||
		len(w.Requests) == 0 && !w.Close && !w.Kill || p.count+int64(len(w.Requests)) > maxRequests {
		return rec, errors.New("closed or invalid wave bounds")
	}
	var gate *batchGate
	if replay == nil {
		gate = p.takeGate()
		defer gate.abort()
	} else {
		var err error
		if gate, err = replay.acquire(len(w.Requests)); err != nil {
			return rec, err
		}
	}
	p.killed = p.killed || w.Kill
	rec.Killed = p.killed
	for _, l := range p.lanes {
		l.controls.Killed = p.killed
		l.gate = l.gateway(gate)
	}
	for _, q := range w.Requests {
		d, err := p.decide(q, &rec)
		if err != nil {
			return rec, err
		}
		rec.Decisions = append(rec.Decisions, d)
		p.count++
	}
	var start time.Time
	if p.timing != nil {
		start = time.Now()
	}
	if replay == nil {
		if gate.sequence == 0 {
			// An unused process cannot authorize or block a reduction in risk.
			gate.abort()
		} else if err := gate.finish(); err != nil {
			return rec, err
		}
	}
	if p.timing != nil {
		p.timing.RiskExit = time.Since(start)
		start = time.Now()
	}
	if err := p.reconcile(&rec); err != nil {
		return rec, err
	}
	if p.timing != nil {
		p.timing.Reconcile = time.Since(start)
	}
	// Keep enough room for a confirmed cancel for every live order.
	// The final allowed wave must explicitly close even an empty book.
	if !w.Close && (int64(rec.Live) > maxRequests-p.count || rec.Live > 512*(maxWaves-seq) ||
		p.count == maxRequests || seq == maxWaves) {
		return rec, errors.New("reserve session capacity for closure")
	}
	p.closed = w.Close
	return rec, nil
}

// RunContinuous replays a sealed prefix, then appends and acknowledges each
// wave independently. With no waves it is a read-only verification of head.
// A lost reply can be recovered by resubmitting the original suffix and pin.
func RunContinuous(dir, fixtures, bin string, cfg PortfolioConfig, previous string, waves []Wave, emit func(Acknowledgement) error) error {
	return runPortfolio(dir, fixtures, bin, cfg, previous, portfolioRun{waves: waves, emit: emit})
}

// VerifiedPortfolio is a read-only projection of a pinned, closed portfolio.
// Rules align with Config.Instruments. Records are in commit order.
type VerifiedPortfolio struct {
	Config  PortfolioConfig
	Rules   []Rules
	Records []WaveRecord
	Head    string
}

func VerifyPortfolio(root, openingPath, dir, head string) (VerifiedPortfolio, error) {
	var v VerifiedPortfolio
	if _, err := reference.Read(openingPath, &v.Config); err != nil {
		return VerifiedPortfolio{}, err
	}
	done := func(a Acknowledgement) error {
		if !a.Record.Wave.Close || a.Record.Live != 0 {
			return errors.New("portfolio is still open")
		}
		v.Head = a.Head
		return nil
	}
	if err := runPortfolio(dir, filepath.Join(root, "tests/fixtures/sim"), filepath.Join(root, "build/release/cpp"),
		v.Config, head, portfolioRun{emit: done, verified: &v}); err != nil {
		return VerifiedPortfolio{}, err
	}
	return v, nil
}

type portfolioRun struct {
	waves    []Wave
	emit     func(Acknowledgement) error
	verified *VerifiedPortfolio
	stream   *waveStream
}

func runPortfolio(dir, fixtures, bin string, cfg PortfolioConfig, previous string, run portfolioRun) error {
	waves, emit, v := run.waves, run.emit, run.verified
	if previous == "" || len(waves) > maxWaves || emit == nil {
		return errors.New("missing head or invalid session arguments")
	}
	if _, err := runenv.Parse(os.Getenv("ONEMARKET_ENV")); err != nil {
		return err
	}
	write := len(waves) > 0 || run.stream != nil
	return reference.WithArchive(dir, write, func(a *reference.Archive) error {
		if a.Count() > maxWaves || !write && a.Count() == 0 {
			return errors.New("invalid archive length")
		}
		p, err := startPortfolio(cfg, fixtures, bin)
		if err != nil {
			return err
		}
		defer p.book.abort()
		if v != nil {
			for _, id := range cfg.Instruments {
				v.Rules = append(v.Rules, p.lanes[id].rules)
			}
		}
		head := "GENESIS"
		var last WaveRecord
		var retries []Acknowledgement
		matched := false
		replay := replayRisk{binary: p.gateway}
		defer replay.abort()
		for i := 1; i <= a.Count(); i++ {
			var saved WaveRecord
			hash, err := a.Get(i, &saved)
			if err != nil {
				return err
			}
			rebuilt, err := p.projectWave(i, head, saved.Wave, &replay)
			if err != nil {
				return err
			}
			if !reflect.DeepEqual(rebuilt, saved) {
				return fmt.Errorf("divergent continuous record %d", i)
			}
			if v != nil {
				v.Records = append(v.Records, saved)
			}
			if head == previous {
				matched = true
			}
			if matched {
				if len(retries) >= len(waves) || !reflect.DeepEqual(waves[len(retries)], saved.Wave) {
					return errors.New("stale head or conflicting retry")
				}
				retries = append(retries, Acknowledgement{hash, saved})
			}
			head, last = hash, saved
		}
		// No externally visible result, writer access to the tail, or new
		// command until the final replay child has exited successfully.
		if err := replay.finish(); err != nil {
			return err
		}
		if !matched && previous != head {
			return errors.New("missing or rolled back session head")
		}
		if !write {
			if err := p.book.finish(); err != nil {
				return err
			}
			return emit(Acknowledgement{head, last})
		}
		// A previous writer might have died after link and before dir sync.
		if a.Count() > 0 {
			if err := a.Put(a.Count(), last); err != nil {
				return err
			}
		}
		if run.stream != nil {
			if p.closed {
				return errors.New("portfolio already closed")
			}
			if err := run.stream.ready(head); err != nil {
				return err
			}
			p.timing = &run.stream.timing
			defer p.discardSpare()
		}
		for _, reply := range retries {
			if err := emit(reply); err != nil {
				return err
			}
		}
		for i := len(retries); ; i++ {
			var wave Wave
			if run.stream != nil {
				var end bool
				wave, end, err = run.stream.next(head)
				if err != nil {
					return err
				}
				if end {
					break
				}
			} else if i < len(waves) {
				wave = waves[i]
			} else {
				break
			}
			rec, err := p.project(a.Count()+1, head, wave)
			if err != nil {
				return err
			}
			var start time.Time
			if p.timing != nil {
				start = time.Now()
				p.prepareGate()
				p.timing.Prelaunch = time.Since(start)
				start = time.Now()
			}
			head, err = a.PutDigest(rec.Sequence, rec)
			if err != nil {
				return err
			}
			if p.timing != nil {
				p.timing.Commit = time.Since(start)
			}
			if err := emit(Acknowledgement{head, rec}); err != nil {
				return err
			}
			if run.stream != nil && p.closed {
				break
			}
		}
		return p.book.finish()
	})
}

// RunPortfolioFiles decodes closed canonical documents before opening a
// writer. Limit aggregate input as well as the per-record archive size.
func RunPortfolioFiles(opening, dir, previous string, paths []string, emit func(Acknowledgement) error) error {
	var cfg PortfolioConfig
	if _, err := reference.Read(opening, &cfg); err != nil {
		return err
	}
	if len(paths) > maxWaves {
		return errors.New("too many waves")
	}
	waves := make([]Wave, len(paths))
	n := 0
	for i, path := range paths {
		if info, err := os.Lstat(path); err != nil || info.Size() > 1<<20 {
			return errors.New("invalid wave input")
		}
		if _, err := reference.Read(path, &waves[i]); err != nil {
			return err
		}
		for _, q := range waves[i].Requests {
			if !q.validIdentity() {
				return errors.New("invalid instruction identity")
			}
		}
		n += len(waves[i].Requests)
		if n > maxRequests || len(waves[i].Requests) > 512 {
			return errors.New("too many instructions")
		}
	}
	return RunContinuous(dir, "tests/fixtures/sim", "build/release/cpp", cfg, previous, waves, emit)
}
