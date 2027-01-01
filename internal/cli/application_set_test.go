// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

package cli

import (
	"bytes"
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestApplicationSetCLI(t *testing.T) {
	data, err := os.ReadFile("../../examples/evidence/application-removed.json")
	if err != nil {
		t.Fatal(err)
	}
	const envelope = `{"version":"afterstate/application-set/v1",`
	evidence := envelope + `"records":[` + string(data) + "]}"
	expected := envelope + `"operation":"reset","records":[` + applicationLedger + "]}"
	dir := t.TempDir()
	expectedPath := filepath.Join(dir, "expected.json")
	evidencePath := filepath.Join(dir, "evidence.json")
	for path, content := range map[string]string{expectedPath: expected, evidencePath: evidence} {
		if err := os.WriteFile(path, []byte(content), 0600); err != nil {
			t.Fatal(err)
		}
	}

	for _, test := range []struct {
		name string
		args []string
		in   string
		code int
	}{
		{"evidence stdin", []string{"--expected", expectedPath}, evidence, 0},
		{"ledger stdin", []string{"--input", evidencePath, "--expected", "-"}, expected, 0},
		{"evidence violation", []string{"--expected", expectedPath}, strings.Replace(evidence, `"absent"`, `"matching"`, 1), 1},
		{"invalid evidence", []string{"--expected", expectedPath}, `{"private-canary": null}`, 2},
		{"invalid ledger", []string{"--input", evidencePath, "--expected", "-"}, `{"private-canary": null}`, 2},
		{"missing ledger option", nil, evidence, 2},
		{"both stdin", []string{"--expected", "-"}, expected, 2},
		{"duplicate evidence path", []string{"--input", evidencePath, "--input", "-", "--expected", expectedPath}, evidence, 2},
		{"duplicate ledger path", []string{"--expected", expectedPath, "--expected", expectedPath}, evidence, 2},
		{"unreadable ledger", []string{"--expected", filepath.Join(dir, "private-canary")}, evidence, 2},
		{"unreadable evidence", []string{"--input", filepath.Join(dir, "private-canary"), "--expected", expectedPath}, evidence, 2},
	} {
		t.Run(test.name, func(t *testing.T) {
			var out, diagnostics bytes.Buffer
			code := Run(context.Background(), append([]string{"evaluate-application-set"}, test.args...), strings.NewReader(test.in), &out, &diagnostics)
			if code != test.code {
				t.Fatalf("unexpected exit code %d, want %d", code, test.code)
			}
			if code == 2 {
				if out.Len() != 0 || diagnostics.Len() == 0 || strings.Contains(diagnostics.String(), "private-canary") {
					t.Fatal("invalid request leaked input or produced a report")
				}
			} else if out.Len() == 0 || diagnostics.Len() != 0 {
				t.Fatal("completed evaluation did not emit just the report")
			}
		})
	}
}
