package posttrade

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"testing"

	"onemarket/go/oms"
	settlement "onemarket/go/settlement_mock"
	"onemarket/go/surveillance"
)

const root = "../.."
const testdir = root + "/tests/fixtures/posttrade/"
const market = root + "/tests/fixtures/sim/syn-book.r1.json"
const bin = root + "/build/release/cpp"
const rules = root + "/config/rules"

func file(t *testing.T, path string) []byte {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return raw
}
func write(t *testing.T, path string, b []byte) {
	t.Helper()
	if err := os.WriteFile(path, b, 0600); err != nil {
		t.Fatal(err)
	}
}
func session(t *testing.T, fixture string) string {
	t.Helper()
	t.Setenv("ONEMARKET_ENV", "SIM")
	if _, err := os.Stat(bin + "/exchange_sim/exchange-sim"); os.IsNotExist(err) {
		t.Skip("make build required")
	}
	var b oms.Batch
	if err := json.Unmarshal(file(t, fixture), &b); err != nil {
		t.Fatal(err)
	}
	dir := t.TempDir()
	if _, err := oms.RunBatch(dir, market, bin, b); err != nil {
		t.Fatal(err)
	}
	return dir
}

func TestGoldenReports(t *testing.T) {
	standard := session(t, testdir+"../sim/batch.json")
	abuse := session(t, testdir+"activity.json")
	for _, name := range []string{"clean", "failure", "review"} {
		dir := standard
		if name == "review" {
			dir = abuse
		}
		input := testdir + name + ".json"
		before := file(t, dir+"/result.json")
		data, err := Run(root, dir, input)
		if err != nil {
			t.Fatal(name, err)
		}
		var want Result
		if _, err = read(testdir+"expected-"+name+".json", &want); err != nil {
			t.Fatal(err)
		}
		expected, err := canonical(want)
		if err != nil || !bytes.Equal(expected, data) {
			t.Fatal("golden mismatch", name, err)
		}
		state, err := canonical(want.State)
		if err != nil || hash(state) != want.Hash || !want.State.Ledger.Reconciled {
			t.Fatal("digest or reconciliation", name)
		}
		again, err := Run(root, dir, input)
		if err != nil || !bytes.Equal(data, again) || !bytes.Equal(before, file(t, dir+"/result.json")) {
			t.Fatal("replay changed result", name, err)
		}
		if name != "review" && len(want.State.Cases) != 0 {
			t.Fatal("false positive", name)
		}
		if name == "failure" {
			l := want.State.Ledger
			if len(l.Exceptions) != 1 || l.Settled != 0 || l.Positions[0].SettledCash != 101000 || l.Positions[1].SettledShares != 60 {
				t.Fatal(l)
			}
		}
	}
}

func TestLabeledReviewAndControls(t *testing.T) {
	dir := session(t, testdir+"activity.json")
	a, err := oms.VerifyCompleted(dir, market, bin)
	if err != nil {
		t.Fatal(err)
	}
	before, _ := json.Marshal(a)
	var c scenario
	if _, err = read(testdir+"review.json", &c); err != nil {
		t.Fatal(err)
	}
	var labels struct {
		Label    string `json:"label"`
		Expected []struct {
			Participant string `json:"participant"`
			Pattern     string `json:"pattern"`
		} `json:"expected"`
	}
	if _, err = read(testdir+"labels.json", &labels); err != nil || labels.Label != label || len(labels.Expected) != 4 {
		t.Fatal(err)
	}
	r, err := load[surveillance.Rules](rules, "syn-review", "surveillance", c.Surveillance, a)
	if err != nil {
		t.Fatal(err)
	}
	cases, err := surveillance.Review(a, c.Owners, r, c.Surveillance)
	if err != nil || len(cases) != 4 {
		t.Fatal(cases, err)
	}
	for i, tc := range cases {
		expected := labels.Expected[i]
		if tc.Pattern != expected.Pattern || tc.Participant != expected.Participant || tc.Status != "REVIEW" ||
			tc.RuleID != c.Surveillance || tc.Journal != c.Journal || len(tc.Evidence) < 2 {
			t.Fatal(tc)
		}
		var prior int64
		for _, ref := range tc.Evidence {
			if ref.Seq <= prior || ref.Seq > int64(len(a.Events)) || a.Events[ref.Seq-1].ID != ref.ID || a.Events[ref.Seq-1].At != ref.Time {
				t.Fatal(ref)
			}
			prior = ref.Seq
		}
	}
	// Each separate control should remove exactly its own signal.
	for _, label := range labels.Expected {
		cfg := r
		owners := append([]surveillance.Owner{}, c.Owners...)
		switch label.Pattern {
		case "WASH":
			owners[0].Participant = "independent"
		case "SPOOFING":
			cfg.Large++
		case "LAYERING":
			cfg.Levels++
		case "EXCESS_CANCEL":
			cfg.MinCancels++
		}
		got, err := surveillance.Review(a, owners, cfg, c.Surveillance)
		if err != nil || len(got) != 3 {
			t.Fatal(label, got, err)
		}
		for _, alert := range got {
			if alert.Pattern == label.Pattern {
				t.Fatal("false positive", label)
			}
		}
	}
	after, _ := json.Marshal(a)
	if !bytes.Equal(before, after) {
		t.Fatal("review mutated private evidence")
	}
	if _, err = surveillance.Review(a, c.Owners[1:], r, c.Surveillance); err == nil {
		t.Fatal("missing owner")
	}
	a.Events[1].Seq++
	if _, err = surveillance.Review(a, c.Owners, r, c.Surveillance); err == nil {
		t.Fatal("gap accepted")
	}
}

func TestNoRepairOrUnverifiedInputs(t *testing.T) {
	dir := session(t, testdir+"../sim/batch.json")
	input := testdir + "clean.json"
	refuse := func(path string) {
		t.Helper()
		if out, err := Run(root, dir, path); err == nil || len(out) != 0 {
			t.Fatal("accepted changed evidence", path)
		}
	}
	refuse(testdir + "review.json")
	for _, name := range []string{"result.json", "receipts.json", "intent.json", "dispatched", "orders.json", "journal/durable.mark"} {
		path := filepath.Join(dir, name)
		raw := file(t, path)
		write(t, path, append(raw, ' '))
		refuse(input)
		if err := os.Remove(path); err != nil {
			t.Fatal(err)
		}
		refuse(input)
		if _, err := os.Stat(path); !os.IsNotExist(err) {
			t.Fatal("recreated lost evidence", name)
		}
		write(t, path, raw)
	}
	var c scenario
	if _, err := read(input, &c); err != nil {
		t.Fatal(err)
	}
	path := t.TempDir() + "/case.json"
	for _, raw := range [][]byte{
		append(file(t, input), []byte("{}")...),
		bytes.Replace(file(t, input), []byte("sha256:"), []byte("sha256:0"), 1),
		bytes.Replace(file(t, input), []byte("{"), []byte(`{"as_of":"2026-12-15",`), 1),
		bytes.Replace(file(t, input), []byte("{"), []byte(`{"approved":true,`), 1),
	} {
		write(t, path, raw)
		refuse(path)
	}
	t.Setenv("ONEMARKET_ENV", "PROD")
	refuse(input)
}

func TestRuleGates(t *testing.T) {
	var cfg pack[settlement.Rules]
	pin, err := read(rules+"/syn-gross.r1.json", &cfg)
	if err != nil {
		t.Fatal(err)
	}
	a := oms.Evidence{Batch: oms.Batch{Date: "2026-12-12", Rules: oms.Rules{Market: cfg.Requires[0]}}}
	tmp := t.TempDir()
	for _, bad := range []string{"hash", "future", "blocked", "t1", "net", "wrong market"} {
		var p pack[settlement.Rules]
		if _, err = read(rules+"/syn-gross.r1.json", &p); err != nil {
			t.Fatal(err)
		}
		switch bad {
		case "hash":
			p.Revision++
		case "future":
			p.Effective = "2027-01-04"
		case "blocked":
			p.Blocked = []string{"U-007"}
		case "t1":
			p.Rules.Instruments[0].Days = 1
		case "net":
			p.Rules.Netting = true
		case "wrong market":
			p.Requires[0] = "wrong"
		}
		data, err := canonical(p)
		if err != nil {
			t.Fatal(err)
		}
		write(t, tmp+"/syn-gross.r1.json", data)
		digest := hash(data)
		if bad == "hash" {
			digest = pin
		}
		got, err := load[settlement.Rules](tmp, "syn-gross", "settlement", "sha256:"+digest, a)
		if err == nil {
			_, _, err = got.Schedule(123456, a.Batch.Date)
		}
		if err == nil || reflect.DeepEqual(got, cfg.Rules) {
			t.Fatal("allowed unauthorized rule", bad)
		}
	}
}
