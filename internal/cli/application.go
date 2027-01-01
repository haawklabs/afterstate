// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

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
	var reportVersion string
	f.Func("report-version", "application report version, 1 (default) or 2", func(value string) error {
		if reportVersion != "" || (value != "1" && value != "2") {
			return audit.ErrInvalid
		}
		reportVersion = value
		return nil
	})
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
	var outcome audit.ApplicationOutcome
	if expectedPath == "" {
		outcome, err = audit.EvaluateApplicationOutcome(evidence)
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
			outcome, err = audit.EvaluateApplicationOutcomeFor(evidence, expected)
		}
		if err != nil {
			_, _ = fmt.Fprintln(diagnostics, "invalid application expected binding")
			return 2
		}
	}
	err = writeApplicationReport(out, outcome, *format, reportVersion)
	if err != nil {
		_, _ = fmt.Fprintln(diagnostics, "report output failed")
		return 2
	}
	return outcome.Report().ExitCode
}

func writeApplicationReport(out io.Writer, outcome audit.ApplicationOutcome, format, version string) error {
	if version == "2" {
		switch format {
		case "json":
			return audit.WriteApplicationDecisionJSON(out, outcome)
		case "junit":
			return audit.WriteApplicationDecisionJUnit(out, outcome)
		case "sarif":
			return audit.WriteApplicationDecisionSARIF(out, outcome)
		default:
			return audit.ErrInvalid
		}
	}
	report := outcome.Report()
	switch format {
	case "json":
		return audit.WriteApplicationJSON(out, report)
	case "junit":
		return audit.WriteApplicationJUnit(out, report)
	case "sarif":
		return audit.WriteApplicationSARIF(out, report)
	default:
		return audit.ErrInvalid
	}
}
