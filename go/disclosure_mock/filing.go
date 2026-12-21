// Package disclosure validates and publishes synthetic, signed issuer filings.
// Its small JSON taxonomy exercises XBRL-style concepts, contexts and units.
package disclosure

import (
	"errors"
	"regexp"
	"strings"
	"unicode"

	"onemarket/go/common/envelope"
	ref "onemarket/go/internal/reference"
)

const domain = "onemarket.disclosure.filing.v1"

type grant struct {
	Issuer string `json:"issuer"`
	Key    string `json:"public_key"`
	From   string `json:"valid_from"`
	Until  string `json:"valid_until"`
}
type rules struct {
	Taxonomy   string   `json:"taxonomy"`
	Currency   string   `json:"currency"`
	Exponent   int      `json:"minor_exponent"`
	Total      string   `json:"total"`
	Components []string `json:"components"`
	Issuers    []grant  `json:"issuers"`
}
type context struct {
	Entity   string `json:"entity"`
	Period   string `json:"period_end"`
	Currency string `json:"currency"`
	Exponent int    `json:"minor_exponent"`
}
type fact struct {
	Concept string `json:"concept"`
	Amount  int64  `json:"amount_minor"`
}
type text struct {
	Title      string `json:"title"`
	Summary    string `json:"summary"`
	Correction string `json:"correction"`
}
type filing struct {
	Label    string  `json:"label"`
	Rules    string  `json:"rule_set_id"`
	Taxonomy string  `json:"taxonomy"`
	Issuer   string  `json:"issuer"`
	Series   string  `json:"series"`
	Version  int     `json:"version"`
	Parent   string  `json:"previous_hash"`
	Filed    string  `json:"filed_at"`
	Context  context `json:"context"`
	Facts    []fact  `json:"facts"`
	English  text    `json:"en"`
	Bengali  text    `json:"bn"`
}
type source struct {
	Filing    filing `json:"filing"`
	Signature string `json:"signature"`
}
type registry struct {
	pack    ref.Pack[rules]
	pin     string
	issuers map[string]grant
}

var (
	issuerID = regexp.MustCompile(`^SYN-ISSUER-[0-9]{4}$`)
	seriesID = regexp.MustCompile(`^SYN-FILING-[0-9]{6}$`)
	concept  = regexp.MustCompile(`^syn_[a-z_]{1,48}$`)
	currency = regexp.MustCompile(`^[A-Z]{3}$`)
	digest   = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

func load(root string) (registry, error) {
	p, id, err := ref.Load[rules](root, "syn-disclosure", "disclosure")
	if err != nil {
		return registry{}, err
	}
	r := p.Rules
	if !strings.HasPrefix(r.Taxonomy, "SYN-") || !currency.MatchString(r.Currency) || r.Exponent < 0 || r.Exponent > 9 || !concept.MatchString(r.Total) || len(r.Components) < 2 || len(r.Issuers) == 0 {
		return registry{}, errors.New("invalid synthetic taxonomy")
	}
	names := map[string]bool{r.Total: true}
	for _, name := range r.Components {
		if !concept.MatchString(name) || names[name] {
			return registry{}, errors.New("invalid concept")
		}
		names[name] = true
	}
	issuers := map[string]grant{}
	keys := map[string]bool{}
	for _, g := range r.Issuers {
		if !issuerID.MatchString(g.Issuer) || issuers[g.Issuer].Issuer != "" || !ref.PublicKey(g.Key) || keys[g.Key] || envelope.CheckDate(g.From) != nil || envelope.CheckDate(g.Until) != nil || g.From >= g.Until {
			return registry{}, errors.New("invalid synthetic issuer registry")
		}
		keys[g.Key] = true
		issuers[g.Issuer] = g
	}
	return registry{p, id, issuers}, nil
}

func localized(s string, script *unicode.RangeTable) bool {
	if len(s) > 4096 || strings.TrimSpace(s) == "" {
		return false
	}
	letter := false
	for _, c := range s {
		if unicode.IsControl(c) || unicode.In(c, unicode.Cf) {
			return false
		}
		if unicode.IsLetter(c) && unicode.In(c, script) {
			letter = true
		}
	}
	return letter
}
func (t text) valid(script *unicode.RangeTable, amendment bool) bool {
	return localized(t.Title, script) && localized(t.Summary, script) &&
		((amendment && localized(t.Correction, script)) || (!amendment && t.Correction == ""))
}

// The draft profile gives every fact one common context and unit.
// Subtract from the total so even a malicious sum cannot overflow.
func (r rules) balances(facts []fact) bool {
	if len(facts) != len(r.Components)+1 {
		return false
	}
	amounts := map[string]int64{}
	for _, f := range facts {
		if _, ok := amounts[f.Concept]; ok || f.Amount < 0 {
			return false
		}
		amounts[f.Concept] = f.Amount
	}
	remaining, ok := amounts[r.Total]
	if !ok {
		return false
	}
	for _, component := range r.Components {
		n, ok := amounts[component]
		if !ok || n > remaining {
			return false
		}
		remaining -= n
	}
	return remaining == 0
}

func (r registry) validate(s source) error {
	f := s.Filing
	t := r.pack.Rules
	c := f.Context
	if f.Label != ref.Label || f.Rules != r.pin || f.Taxonomy != t.Taxonomy || !seriesID.MatchString(f.Series) || !ref.Timestamp(f.Filed) || f.Filed[:10] < r.pack.Effective {
		return errors.New("invalid filing or inactive taxonomy")
	}
	g, ok := r.issuers[f.Issuer]
	if !ok || f.Filed[:10] < g.From || f.Filed[:10] >= g.Until || !ref.Verify(domain, g.Key, s.Signature, f) {
		return errors.New("unverified issuer")
	}
	if c.Entity != f.Issuer || envelope.CheckDate(c.Period) != nil || c.Period > f.Filed[:10] || c.Currency != t.Currency || c.Exponent != t.Exponent || !t.balances(f.Facts) {
		return errors.New("invalid filing context, unit or facts")
	}
	if f.Version < 1 || (f.Version == 1 && f.Parent != "") || (f.Version > 1 && !digest.MatchString(f.Parent)) ||
		!f.English.valid(unicode.Latin, f.Version > 1) || !f.Bengali.valid(unicode.Bengali, f.Version > 1) {
		return errors.New("invalid revision or missing bilingual text")
	}
	return nil
}

func (r registry) parse(path string) (source, string, error) {
	var s source
	id, err := ref.Read(path, &s)
	if err != nil {
		return source{}, "", errors.New("invalid source document")
	}
	return s, id, r.validate(s)
}

// Validate verifies the standalone source. Publish also verifies its parent.
func Validate(root, input string) (string, error) {
	r, err := load(root)
	if err != nil {
		return "", err
	}
	_, id, err := r.parse(input)
	if err != nil {
		return "", err
	}
	return id, nil
}
