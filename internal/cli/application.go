package cli

import (
	"flag"
	"fmt"
	"io"
	"os"

	"github.com/haawklabs/afterstate/audit"
)

func application(args []string, in io.Reader, out, diagnostics io.Writer) int {
	f := flag.NewFlagSet("evaluate-application", flag.ContinueOnError)
	f.SetOutput(io.Discard)
	path := f.String("input", "-", "evidence JSON path, or - for stdin")
	format := f.String("format", "json", "json, junit or sarif")
	var expectedPath string
	f.Func("expected", "expected binding JSON path, or - for stdin", func(value string) error {
		if value == "" || expectedPath != "" {
			return audit.ErrInvalid
		}
		expectedPath = value
		return nil
	})
	if f.Parse(args) != nil || f.NArg() != 0 || (*path == "-" && expectedPath == "-") {
		_, _ = fmt.Fprintln(diagnostics, "invalid command options")
		return 2
	}
	evidenceIn := in
	if *path != "-" {
		file, err := os.Open(*path)
		if err != nil {
			_, _ = fmt.Fprintln(diagnostics, "evidence input unavailable")
			return 2
		}
		defer func() { _ = file.Close() }()
		evidenceIn = file
	}
	evidence, err := audit.DecodeApplicationEvidence(evidenceIn)
	if err != nil {
		_, _ = fmt.Fprintln(diagnostics, "invalid application evidence")
		return 2
	}
	var report audit.ApplicationReport
	if expectedPath == "" {
		report, err = audit.EvaluateApplication(evidence)
		if err != nil {
			_, _ = fmt.Fprintln(diagnostics, "invalid application evidence")
			return 2
		}
	} else {
		if expectedPath != "-" {
			file, err := os.Open(expectedPath)
			if err != nil {
				_, _ = fmt.Fprintln(diagnostics, "expected binding input unavailable")
				return 2
			}
			defer func() { _ = file.Close() }()
			in = file
		}
		var expected audit.ApplicationExpected
		if err = audit.DecodeStrict(in, &expected); err == nil {
			report, err = audit.EvaluateApplicationFor(evidence, expected)
		}
		if err != nil {
			_, _ = fmt.Fprintln(diagnostics, "invalid application expected binding")
			return 2
		}
	}
	switch *format {
	case "json":
		err = audit.WriteApplicationJSON(out, report)
	case "junit":
		err = audit.WriteApplicationJUnit(out, report)
	case "sarif":
		err = audit.WriteApplicationSARIF(out, report)
	default:
		err = audit.ErrInvalid
	}
	if err != nil {
		_, _ = fmt.Fprintln(diagnostics, "report output failed")
		return 2
	}
	return report.ExitCode
}
