// Package runenv enforces the environment ceiling for this phase: DEV or SIM.
//
// It accepts and rejects the same values as onemarket/common/environment.hpp
// and tools/scripts/check_env.py.
package runenv

import (
	"errors"
	"fmt"
)

// Environment is a permitted environment class.
type Environment string

// The only environment classes permitted in this phase.
const (
	Dev Environment = "DEV"
	Sim Environment = "SIM"
)

// Errors returned by Parse.
var (
	ErrMissing      = errors.New("ONEMARKET_ENV is not set")
	ErrNotPermitted = errors.New("ONEMARKET_ENV is not permitted, only DEV or SIM")
)

// Parse matches exactly and is case-sensitive. A missing value is an error, not
// a default.
func Parse(value string) (Environment, error) {
	switch e := Environment(value); e {
	case Dev, Sim:
		return e, nil
	case "":
		return "", ErrMissing
	default:
		return "", fmt.Errorf("%w: got %q", ErrNotPermitted, value)
	}
}
