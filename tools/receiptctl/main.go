// Command receiptctl appends deliveries to a private SIM receipt chain,
// or verifies the current projection without changing the chain.
package main

import (
	"fmt"
	"os"

	settlement "onemarket/go/settlement_mock"
)

func main() {
	if len(os.Args) < 6 {
		fmt.Fprintln(os.Stderr, "usage: receiptctl OPENING PORTFOLIO PORTFOLIO_HEAD INBOX EXPECTED [DELIVERY ...]")
		os.Exit(2)
	}
	data, err := settlement.RunReceipts(".", os.Args[1], os.Args[2], os.Args[3], os.Args[4], os.Args[5], os.Args[6:]...)
	if err == nil {
		_, err = os.Stdout.Write(append(data, '\n'))
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "receiptctl refused:", err)
		os.Exit(1)
	}
}
