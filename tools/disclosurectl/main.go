// disclosurectl publishes and reads synthetic single-series archives.
package main

import (
	"errors"
	"fmt"
	"os"
	"strconv"

	disclosure "onemarket/go/disclosure_mock"
)

func run(args []string) (string, error) {
	switch {
	case len(args) == 2 && args[0] == "validate":
		return disclosure.Validate(".", args[1])
	case len(args) == 3 && args[0] == "publish":
		return disclosure.Publish(".", args[1], args[2])
	case len(args) == 4 && args[0] == "read":
		version := 0
		if args[2] != "latest" {
			n, err := strconv.Atoi(args[2])
			if err != nil || n < 1 || strconv.Itoa(n) != args[2] {
				return "", errors.New("invalid version")
			}
			version = n
		}
		data, err := disclosure.Read(".", args[1], version, args[3])
		return string(data), err
	default:
		return "", errors.New("usage: disclosurectl validate SOURCE.json | publish SOURCE.json ARCHIVE | read ARCHIVE VERSION|latest en|bn")
	}
}
func main() {
	data, err := run(os.Args[1:])
	if err != nil {
		fmt.Fprintln(os.Stderr, "disclosurectl refused:", err)
		os.Exit(1)
	}
	fmt.Println(data)
}
