// Command schemactl checks the event schemas and samples in contracts/events.
//
//	schemactl check [dir]          profile, metaschema and sample checks
//	schemactl compat <old> <new>   ADR-0002 section 8 rules between two versions
//	                               of one schema file or of the whole directory
//
// It exits 0 if everything holds, 1 on findings and 2 on misuse.
package main

import (
	"fmt"
	"io"
	"os"
	"path/filepath"
)

const usage = "usage: schemactl check [dir] | schemactl compat <old> <new>"

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }

func run(args []string, stdout, stderr io.Writer) int {
	var findings []string
	var summary string
	switch {
	case len(args) == 1 && args[0] == "check":
		summary, findings = check(filepath.Join("contracts", "events"))
	case len(args) == 2 && args[0] == "check":
		summary, findings = check(args[1])
	case len(args) == 3 && args[0] == "compat":
		summary, findings = compat(args[1], args[2])
	default:
		fmt.Fprintln(stderr, usage)
		return 2
	}
	for _, f := range findings {
		fmt.Fprintln(stderr, f)
	}
	if len(findings) > 0 {
		fmt.Fprintf(stderr, "schemactl %s: FAILED, %d finding(s)\n", args[0], len(findings))
		return 1
	}
	fmt.Fprintf(stdout, "schemactl %s: ok (%s)\n", args[0], summary)
	return 0
}
