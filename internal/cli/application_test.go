// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

package cli

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/haawklabs/afterstate/audit"
)

const applicationLedger = `{
	"session":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
	"attempt":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
	"contract":"ab0df4c3d45436016ad10abfe85746dec57fd01e2316b6f1217eaa4c2e5c4391",
	"store":"cccccccccccccccccccccccccccccccc",
	"record":"dddddddddddddddddddddddddddddddd"
}`

func TestApplicationCLI(t *testing.T) {
	data, err := os.ReadFile("../../examples/evidence/application-removed.json")
	if err != nil {
		t.Fatal(err)
	}
	ledgerPath := filepath.Join(t.TempDir(), "expected.json")
	if err := os.WriteFile(ledgerPath, []byte(applicationLedger), 0600); err != nil {
		t.Fatal(err)
	}
	for state, expected := range map[audit.State]int{audit.Absent: 0, audit.Matching: 1, audit.Broken: 2, audit.Denied: 3} {
		e, err := audit.DecodeApplicationEvidence(bytes.NewReader(data))
		if err != nil {
			t.Fatal(err)
		}
		e.Observed.Observations[0].State = state
		payload, err := json.Marshal(e)
		if err != nil {
			t.Fatal(err)
		}
		for _, format := range []string{"json", "junit", "sarif"} {
			var out, diagnostics bytes.Buffer
			code := Run(context.Background(), []string{"evaluate-application", "--format", format}, bytes.NewReader(payload), &out, &diagnostics)
			if code != expected || out.Len() == 0 || diagnostics.Len() != 0 {
				t.Fatal("application CLI lost the report or outcome")
			}
			var explicitOut, explicitDiagnostics bytes.Buffer
			explicitCode := Run(context.Background(), []string{"evaluate-application", "--format", format, "--report-version", "1"}, bytes.NewReader(payload), &explicitOut, &explicitDiagnostics)
			if explicitCode != code || explicitDiagnostics.Len() != 0 || !bytes.Equal(explicitOut.Bytes(), out.Bytes()) {
				t.Errorf("%s %s: explicit v1 changed the default report or outcome", state, format)
			}
			var boundOut, boundDiagnostics bytes.Buffer
			boundCode := Run(context.Background(), []string{"evaluate-application", "--format", format, "--expected", ledgerPath}, bytes.NewReader(payload), &boundOut, &boundDiagnostics)
			if boundCode != code || boundDiagnostics.Len() != 0 || !bytes.Equal(boundOut.Bytes(), out.Bytes()) {
				t.Errorf("%s %s: matching ledger changed the report or outcome", state, format)
			}
			for _, value := range strings.Split(applicationLedger, `"`) {
				if len(value) >= 32 && strings.Contains(boundOut.String(), value) {
					t.Errorf("%s %s: report disclosed private binding", state, format)
				}
			}
		}
	}
	for _, options := range [][]string{{"--unknown", "private-canary"}, {"--input", "private-canary"}, {"--format", "private-canary"}, {"private-canary"}, {"--expected="}, {"--expected"}, {"--expected", "private-canary", "--expected=another"}, {"--expected", "-"}, {"--input", "-", "--expected=-"}, {"--expected", "private-canary"}, {}} {
		var out, diagnostics bytes.Buffer
		payload := data
		if len(options) == 0 {
			payload = []byte(`{"version":"private-canary"}`)
		}
		code := Run(context.Background(), append([]string{"evaluate-application"}, options...), bytes.NewReader(payload), &out, &diagnostics)
		if code != 2 || out.Len() != 0 || diagnostics.Len() == 0 || strings.Contains(diagnostics.String(), "private-canary") {
			t.Fatal("application CLI accepted or disclosed invalid input")
		}
	}
}

func TestApplicationCLIExpectedFromStdin(t *testing.T) {
	args := []string{"evaluate-application", "--input", "../../examples/evidence/application-removed.json", "--expected", "-"}
	var out, diagnostics bytes.Buffer
	code := Run(context.Background(), args, strings.NewReader(applicationLedger), &out, &diagnostics)
	if code != 0 || out.Len() == 0 || diagnostics.Len() != 0 {
		t.Fatal("matching ledger on stdin did not pass")
	}

	for name, ledger := range map[string]string{
		"prior attempt":  strings.Replace(applicationLedger, strings.Repeat("b", 32), strings.Repeat("e", 32), 1),
		"wrong session":  strings.Replace(applicationLedger, strings.Repeat("a", 32), strings.Repeat("e", 32), 1),
		"wrong store":    strings.Replace(applicationLedger, strings.Repeat("c", 32), strings.Repeat("e", 32), 1),
		"wrong record":   strings.Replace(applicationLedger, strings.Repeat("d", 32), strings.Repeat("e", 32), 1),
		"wrong contract": strings.Replace(applicationLedger, "ab0df4", "cb0df4", 1),
		"unknown key":    strings.Replace(applicationLedger, "{", `{"private-canary":"value",`, 1),
		"duplicate key":  strings.Replace(applicationLedger, "{", `{"session":"private-canary",`, 1),
		"case variant":   strings.Replace(applicationLedger, `"attempt"`, `"Attempt"`, 1),
		"missing key":    strings.Replace(applicationLedger, `"attempt":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",`, "", 1),
		"trailing JSON":  applicationLedger + `{"private-canary":0}`,
	} {
		t.Run(name, func(t *testing.T) {
			for _, format := range []string{"json", "junit", "sarif"} {
				var out, diagnostics bytes.Buffer
				code := Run(context.Background(), append(args, "--format", format), strings.NewReader(ledger), &out, &diagnostics)
				if code != 2 || out.Len() != 0 || diagnostics.String() != "invalid application expected binding\n" {
					t.Errorf("%s: expected a non-reporting binding rejection", format)
				}
			}
		})
	}
}

func TestApplicationCLIDecisionRejectsInvalidInputs(t *testing.T) {
	for _, format := range []string{"json", "junit", "sarif"} {
		for _, test := range []struct {
			version   string
			inputPath string
			ledger    []string
			want      string
		}{
			{"private-canary", "not-an-evidence-file", nil, "invalid command options"},
			{"2", "not-an-evidence-file", []string{"--report-version=1"}, "invalid command options"},
			{"2", "-", nil, "invalid application evidence"},
			{"2", "../../examples/evidence/application-removed.json", []string{"--expected", "-"}, "invalid application expected binding"},
		} {
			args := []string{"evaluate-application", "--input", test.inputPath, "--report-version", test.version, "--format", format}
			var out, diagnostics bytes.Buffer
			code := Run(context.Background(), append(args, test.ledger...), strings.NewReader(`{"private-canary":0}`), &out, &diagnostics)
			if code != 2 || out.Len() != 0 || diagnostics.String() != test.want+"\n" {
				t.Errorf("%s: expected %q with no report", format, test.want)
			}
		}
	}
}
