// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

package audit

import (
	"bytes"
	"encoding/json"
	"encoding/xml"
	"io"
	"os"
	"strings"
	"testing"
)

func TestApplicationReports(t *testing.T) {
	data, err := os.ReadFile("../examples/evidence/application-removed.json")
	if err != nil {
		t.Fatal(err)
	}
	base, err := DecodeApplicationEvidence(bytes.NewReader(data))
	if err != nil {
		t.Fatal(err)
	}
	for _, state := range []State{Absent, Matching, Denied, Unavailable, Broken, Replaced} {
		for _, cleanup := range []string{"complete", "unknown", "error"} {
			e := base
			e.Observed.Observations = []ApplicationObservation{{Continuity: "verified", State: state}}
			e.Cleanup.Status = cleanup
			r, err := EvaluateApplication(e)
			if err != nil {
				t.Fatal(err)
			}
			for name, write := range map[string]func(io.Writer, ApplicationReport) error{
				"json": WriteApplicationJSON, "junit": WriteApplicationJUnit, "sarif": WriteApplicationSARIF,
			} {
				var out bytes.Buffer
				if err := write(&out, r); err != nil {
					t.Fatal(name, err)
				}
				for _, private := range []string{base.Store, base.Record, base.Prepared.Binding.Session, base.Prepared.Binding.Attempt, base.Prepared.Binding.Contract} {
					if strings.Contains(out.String(), private) {
						t.Fatal("private binding in public output")
					}
				}
				switch name {
				case "json":
					var decoded ApplicationReport
					if json.Unmarshal(out.Bytes(), &decoded) != nil || decoded != r {
						t.Fatal("JSON report differs")
					}
				case "junit":
					var suite junitSuite
					if xml.Unmarshal(out.Bytes(), &suite) != nil || suite.Tests != len(suite.Cases) || (r.ExitCode >= 2 && suite.Errors == 0) || (r.ExitCode == 1 && suite.Failures == 0) {
						t.Fatal("JUnit hides incomplete execution or a violation")
					}
				case "sarif":
					var document struct {
						Runs []struct {
							Invocations []struct {
								Success bool `json:"executionSuccessful"`
							} `json:"invocations"`
						} `json:"runs"`
					}
					if json.Unmarshal(out.Bytes(), &document) != nil || len(document.Runs) != 1 || len(document.Runs[0].Invocations) != 1 || document.Runs[0].Invocations[0].Success != (r.ExitCode < 2) {
						t.Fatal("SARIF execution status differs")
					}
				}
				invalid := r
				invalid.Reason = "private-database-path-key-value"
				out.Reset()
				if write(&out, invalid) == nil || out.Len() != 0 {
					t.Fatal("invalid report disclosed caller data")
				}
			}
		}
	}
}

func TestApplicationDecisionReportsDistinguishPredicateAndCleanup(t *testing.T) {
	data, err := os.ReadFile("../examples/evidence/application-removed.json")
	if err != nil {
		t.Fatal(err)
	}
	base, err := DecodeApplicationEvidence(bytes.NewReader(data))
	if err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		name, cleanup, reason, level string
		state                        State
		decision, predicate          Status
		exit                         int
	}{
		{"pass", "complete", "owned_record_absent", "", Absent, Pass, Pass, 0},
		{"fail", "complete", "owned_record_survives", "error", Matching, Fail, Fail, 1},
		{"inconclusive", "complete", "access_denied", "warning", Denied, Inconclusive, Inconclusive, 3},
		{"cleanup-failed", "error", "cleanup_failed", "error", Absent, Error, Pass, 2},
	} {
		t.Run(tc.name, func(t *testing.T) {
			e := base
			e.Observed.Observations = []ApplicationObservation{{Continuity: "verified", State: tc.state}}
			e.Cleanup.Status = tc.cleanup
			outcome, err := EvaluateApplicationOutcome(e)
			if err != nil {
				t.Fatal(err)
			}
			for name, write := range map[string]func(io.Writer, ApplicationOutcome) error{
				"json": WriteApplicationDecisionJSON, "junit": WriteApplicationDecisionJUnit, "sarif": WriteApplicationDecisionSARIF,
			} {
				var out bytes.Buffer
				if err := write(&out, outcome); err != nil {
					t.Fatal(name, err)
				}
				for _, private := range []string{base.Store, base.Record, base.Prepared.Binding.Session, base.Prepared.Binding.Attempt, base.Prepared.Binding.Contract} {
					if strings.Contains(out.String(), private) {
						t.Fatalf("%s disclosed private binding", name)
					}
				}
				switch name {
				case "json":
					var report struct {
						Version   string
						Status    Status
						Reason    string
						Predicate applicationFinding
						Exit      int `json:"exit_code"`
					}
					if json.Unmarshal(out.Bytes(), &report) != nil || report.Version != ApplicationDecisionVersion ||
						report.Status != tc.decision || report.Reason != tc.reason ||
						report.Predicate.Status != tc.predicate || report.Exit != tc.exit {
						t.Fatalf("wrong JSON decision: %s", &out)
					}
				case "junit":
					var suite junitSuite
					if xml.Unmarshal(out.Bytes(), &suite) != nil || suite.Tests != 1 || len(suite.Cases) != 1 {
						t.Fatalf("wrong JUnit suite: %s", &out)
					}
					c := suite.Cases[0]
					if (c.Failure != nil) != (tc.decision == Fail) || (c.Error != nil) != (tc.exit >= 2) ||
						!strings.Contains(c.SystemOut, "predicate.status="+string(tc.predicate)+"\n") {
						t.Fatalf("wrong JUnit decision: %s", &out)
					}
				case "sarif":
					var report struct {
						Runs []struct {
							Results    []struct{ Level string }
							Properties struct {
								Status    Status
								Predicate applicationFinding
							}
						}
					}
					if json.Unmarshal(out.Bytes(), &report) != nil || len(report.Runs) != 1 {
						t.Fatalf("wrong SARIF runs: %s", &out)
					}
					run := report.Runs[0]
					if run.Properties.Status != tc.decision || run.Properties.Predicate.Status != tc.predicate ||
						(tc.level == "" && len(run.Results) != 0) ||
						(tc.level != "" && (len(run.Results) != 1 || run.Results[0].Level != tc.level)) {
						t.Fatalf("wrong SARIF decision: %s", &out)
					}
				}
				out.Reset()
				if write(&out, ApplicationOutcome{}) == nil || out.Len() != 0 {
					t.Fatalf("%s emitted an invalid decision", name)
				}
			}
		})
	}
}
