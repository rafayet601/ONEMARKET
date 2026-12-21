// accessctl evaluates one synthetic case. No signing or override flags.
package main

import (
	"fmt"
	"os"

	onboarding "onemarket/go/onboarding_mock"
)

func main() {
	var b []byte
	var err error
	switch {
	case len(os.Args) == 4 && os.Args[1] == "status":
		b, err = onboarding.Status(".", os.Args[2], os.Args[3])
	case len(os.Args) == 3:
		b, err = onboarding.Replay(".", os.Args[1], os.Args[2])
	default:
		fmt.Fprintln(os.Stderr, "usage: accessctl JOURNEY.json PRIVATE_VAULT | status PRIVATE_VAULT AS_OF")
		os.Exit(2)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "accessctl refused:", err)
		os.Exit(1)
	}
	fmt.Println(string(b))
}
