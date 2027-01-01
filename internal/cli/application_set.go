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

func applicationSet(args []string, in io.Reader, out, diagnostics io.Writer) int {
	f := flag.NewFlagSet("evaluate-application-set", flag.ContinueOnError)
	f.SetOutput(io.Discard)
	var inputPath, expectedPath string
	f.Func("input", "evidence set JSON path, or - for stdin (default)", setApplicationPath(&inputPath))
	f.Func("expected", "required trusted ledger JSON path, or - for stdin", setApplicationPath(&expectedPath))
	if f.Parse(args) != nil || f.NArg() != 0 || expectedPath == "" {
		_, _ = fmt.Fprintln(diagnostics, "invalid command options")
		return 2
	}
	if inputPath == "" {
		inputPath = "-"
	}
	if inputPath == "-" && expectedPath == "-" {
		_, _ = fmt.Fprintln(diagnostics, "invalid command options")
		return 2
	}

	evidence, expected := in, in
	if inputPath != "-" {
		file, err := os.Open(inputPath)
		if err != nil {
			_, _ = fmt.Fprintln(diagnostics, "evidence set input unavailable")
			return 2
		}
		defer func() { _ = file.Close() }()
		evidence = file
	}
	if expectedPath != "-" {
		file, err := os.Open(expectedPath)
		if err != nil {
			_, _ = fmt.Fprintln(diagnostics, "expected set input unavailable")
			return 2
		}
		defer func() { _ = file.Close() }()
		expected = file
	}
	outcome, err := audit.EvaluateApplicationSetJSON(evidence, expected)
	if err != nil {
		_, _ = fmt.Fprintln(diagnostics, "invalid application record set")
		return 2
	}
	if err := audit.WriteApplicationSetJSON(out, outcome); err != nil {
		_, _ = fmt.Fprintln(diagnostics, "report output failed")
		return 2
	}
	return outcome.ExitCode()
}

func setApplicationPath(path *string) func(string) error {
	return func(value string) error {
		if value == "" || *path != "" {
			return audit.ErrInvalid
		}
		*path = value
		return nil
	}
}
