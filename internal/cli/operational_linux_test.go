// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

//go:build linux && (amd64 || arm64)

package cli

import (
	"context"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

type failedWriter struct{}

func (failedWriter) Write([]byte) (int, error) { return 0, errors.New("output unavailable") }

func TestRecoveryOutputFailure(t *testing.T) {
	root := t.TempDir()
	script := `#!/bin/sh
shift 2
case "$1 $2" in
 "info --format") printf synthetic-engine ;;
 "container ls"|"volume ls") ;;
 *) exit 7 ;;
esac
`
	if err := os.WriteFile(filepath.Join(root, "docker"), []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", root+":"+os.Getenv("PATH"))
	for _, tc := range []struct {
		name string
		out  io.Writer
		code int
	}{{"complete", io.Discard, 0}, {"failed-output", failedWriter{}, 2}} {
		code := Run(context.Background(), []string{"recover", "--disposable", "--endpoint", "unix:///synthetic.sock", "--workdir", filepath.Join(root, tc.name)}, strings.NewReader(""), tc.out, io.Discard)
		if code != tc.code {
			t.Fatalf("%s returned %d, want %d", tc.name, code, tc.code)
		}
	}
}

func TestOperationalRejectsInvalidArgumentsBeforeDocker(t *testing.T) {
	root := t.TempDir()
	contract := filepath.Join(root, "contract.json")
	if err := os.WriteFile(contract, []byte(`{"version":"afterstate/v1","version":"afterstate/v1"}`), 0600); err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		args       []string
		diagnostic string
	}{
		{[]string{"docker", "--workdir", root}, "disposable acknowledgement required"},
		{[]string{"docker", "--disposable", "--workdir", root, "--contract", contract}, "invalid contract"},
		{[]string{"docker", "--disposable", "--workdir", root}, "contract input unavailable"},
		{[]string{"adapter", "--disposable", "--workdir", root}, "contract input unavailable"},
		{[]string{"adapter", "--disposable", "--workdir", root, "--contract", contract}, ""},
		{[]string{"guest-hold", "extra"}, ""},
		{[]string{"guest-hold"}, ""},
	} {
		var output, diagnostics strings.Builder
		code := Run(t.Context(), tc.args, strings.NewReader("{}"), &output, &diagnostics)
		if code != 2 || output.Len() != 0 || !strings.Contains(diagnostics.String(), tc.diagnostic) {
			t.Fatalf("%s: exit %d, output %q, diagnostics %q", tc.args[0], code, output.String(), diagnostics.String())
		}
		if strings.Contains(diagnostics.String(), root) {
			t.Fatal("diagnostic exposed the private directory")
		}
	}
	if _, err := os.Stat(filepath.Join(root, "journal.json")); !os.IsNotExist(err) {
		t.Fatalf("invalid input created recovery state: %v", err)
	}
}

func TestExecutableOperationalReportsAndRecovery(t *testing.T) {
	root := t.TempDir()
	contract := filepath.Join(root, "contract.json")
	executable := filepath.Join(root, "adapter")
	script := `#!/usr/bin/env python3
import json,os,sys
q=json.load(sys.stdin)
op=q['operation']
capabilities=['create','prepare','reset','observe','cleanup','reconcile']
if os.environ.get('AFTERSTATE_TEST_NO_RESET')=='1':
 capabilities.remove('reset')
state='matching' if op=='prepare' else 'absent'
observations=[{'probe':'tmp_visible','state':state}] if op in ('prepare','observe') else []
print(json.dumps(dict(version='afterstate/adapter/v1',request=q['request'],session=q['session'],operation=op,status='complete',capabilities=capabilities,generation='1'*32,allocations=int(op not in ('cleanup','reconcile')),observations=observations)))
`
	if err := os.WriteFile(executable, []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(contract, []byte(`{"version":"afterstate/v1","operation":"reset","rules":[{"probe":"tmp_visible","expectation":"remove"}]}`), 0600); err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		name, command, output, diagnostic string
		failedWriter, noReset             bool
		code                              int
	}{
		{name: "report", command: "adapter", output: `"exit_code":0`},
		{name: "report-write-failed", command: "adapter", failedWriter: true, code: 2},
		{name: "capability-unavailable", command: "adapter", noReset: true, diagnostic: "required adapter capability unavailable\n", code: 3},
		{name: "recovery", command: "recover", output: `{"recovery":"complete"}`},
		{name: "recovery-write-failed", command: "recover", failedWriter: true, code: 2},
	} {
		t.Run(tc.name, func(t *testing.T) {
			work := filepath.Join(root, tc.name)
			args := []string{"--adapter", executable, "--contract", contract, "--workdir", work, "--disposable"}
			if tc.command == "recover" {
				if code := Run(t.Context(), append([]string{"adapter"}, args...), strings.NewReader(""), io.Discard, io.Discard); code != 0 {
					t.Fatalf("seed recovery journal returned %d", code)
				}
			}
			if tc.noReset {
				t.Setenv("AFTERSTATE_TEST_NO_RESET", "1")
			}
			var out, diagnostics strings.Builder
			var writer io.Writer = &out
			if tc.failedWriter {
				writer = failedWriter{}
			}
			code := Run(t.Context(), append([]string{tc.command}, args...), strings.NewReader(""), writer, &diagnostics)
			if code != tc.code || diagnostics.String() != tc.diagnostic {
				t.Fatalf("exit = %d, diagnostics = %q", code, diagnostics.String())
			}
			if (tc.output == "" && out.Len() != 0) || !strings.Contains(out.String(), tc.output) {
				t.Fatalf("unexpected output %q", out.String())
			}
		})
	}
}
