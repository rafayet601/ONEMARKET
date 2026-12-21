// Command settleportfolio verifies one closed synthetic portfolio and emits
// the complete canonical gross settlement projection or no result.
package main

import (
	"fmt"
	"os"

	settlement "onemarket/go/settlement_mock"
)

func main() {
	if len(os.Args) != 5 {
		fmt.Fprintln(os.Stderr, "usage: settleportfolio OPENING ARCHIVE HEAD SCENARIO")
		os.Exit(2)
	}
	data, err := settlement.RunPortfolio(".", os.Args[1], os.Args[2], os.Args[3], os.Args[4])
	if err == nil {
		_, err = os.Stdout.Write(append(data, '\n'))
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "settleportfolio refused:", err)
		os.Exit(1)
	}
}
