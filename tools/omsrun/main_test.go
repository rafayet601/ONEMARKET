package main

import (
	"onemarket/go/oms"
	"os"
	"strings"
	"testing"
)

func TestStrictBatch(t *testing.T) {
	var b oms.Batch
	for _, s := range []string{
		`{"Controls":{"Killed":true,"killed":false}}`,
		`{"Accounts":{"A":{},"A":{}}}`,
		`{"Requests":[{"Qty":1,"Qty":2}]}`,
		`{"Controls":{"RiskAvailable":null}}`,
		`{"unexpected":1}`, `{}{}`, `{}?`, `{"Seed":1.1}`,
	} {
		if err := decodeBatch(strings.NewReader(s), &b); err == nil {
			t.Fatal("accepted", s)
		}
	}
	f, err := os.Open("../../tests/fixtures/sim/batch.json")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	if err = decodeBatch(f, &b); err != nil || len(b.Requests) != 4 {
		t.Fatal(err)
	}
}
