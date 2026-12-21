package runenv

import (
	"errors"
	"testing"
)

func TestParse(t *testing.T) {
	tests := []struct {
		in      string
		want    Environment
		wantErr error
	}{
		{"DEV", Dev, nil},
		{"SIM", Sim, nil},
		{"", "", ErrMissing},
		{"VENDOR-CERT", "", ErrNotPermitted},
		{"BROKER-PILOT", "", ErrNotPermitted},
		{"PREPROD", "", ErrNotPermitted},
		{"PROD", "", ErrNotPermitted},
		{"sim", "", ErrNotPermitted},
		{"Dev", "", ErrNotPermitted},
		{" SIM", "", ErrNotPermitted},
		{"SIM ", "", ErrNotPermitted},
		{"SIM\n", "", ErrNotPermitted},
	}
	for _, tt := range tests {
		got, err := Parse(tt.in)
		if got != tt.want || !errors.Is(err, tt.wantErr) {
			t.Errorf("Parse(%q) = %q, %v; want %q, %v", tt.in, got, err, tt.want, tt.wantErr)
		}
	}
}
