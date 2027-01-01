// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

package audit

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"testing"
)

func setApplicationFixture(t *testing.T, operation Operation, expectation Expectation, store, record int) (ApplicationEvidence, ApplicationExpected) {
	t.Helper()
	e, x := applicationFixture(t, expectation)
	e.Contract.Operation = operation
	var err error
	x.Contract, err = e.Contract.Fingerprint()
	if err != nil {
		t.Fatal(err)
	}
	x.Store, x.Record = fmt.Sprintf("%032x", store), fmt.Sprintf("%032x", record)
	e.Store, e.Record = x.Store, x.Record
	for _, receipt := range []*ApplicationReceipt{&e.Prepared, &e.Transition, &e.Observed, &e.Cleanup} {
		receipt.Binding.Contract, receipt.Binding.Store, receipt.Binding.Record = x.Contract, x.Store, x.Record
	}
	return e, x
}

func mixedApplicationSet(t *testing.T) (ApplicationEvidenceSet, ApplicationExpectedSet) {
	t.Helper()
	a, wantA := setApplicationFixture(t, Restore, Retain, 1, 1)
	b, wantB := setApplicationFixture(t, Restore, Remove, 2, 1)
	return ApplicationEvidenceSet{ApplicationSetVersion, []ApplicationEvidence{b, a}},
		ApplicationExpectedSet{ApplicationSetVersion, Restore, []ApplicationExpected{wantA, wantB}}
}

func TestEvaluateApplicationSetMixedRestore(t *testing.T) {
	for _, test := range []struct {
		name         string
		update       func(*ApplicationEvidence)
		status       Status
		reason       string
		recordStatus Status
		predicate    Status
		code         int
	}{
		{"pass", func(*ApplicationEvidence) {}, Pass, "all_records_passed", Pass, Pass, 0},
		{"violation", func(e *ApplicationEvidence) { e.Observed.Observations[0].State = Changed }, Fail, "owned_record_survives", Fail, Fail, 1},
		{"unknown store", func(e *ApplicationEvidence) { e.Observed.Observations[0].Continuity = "unknown" }, Inconclusive, "store_identity_uncertain", Inconclusive, Inconclusive, 3},
		{"transition incomplete", func(e *ApplicationEvidence) { e.Transition.Status = "unknown" }, Inconclusive, "execution_incomplete", Inconclusive, Pass, 3},
		{"transition unsupported", func(e *ApplicationEvidence) { e.Transition.Status = "unsupported" }, Unsupported, "operation_unsupported", Unsupported, Pass, 3},
		{"cleanup incomplete", func(e *ApplicationEvidence) { e.Cleanup.Status = "unknown" }, Error, "cleanup_incomplete", Error, Pass, 2},
		{"cleanup failed", func(e *ApplicationEvidence) { e.Cleanup.Status = "error" }, Error, "cleanup_failed", Error, Pass, 2},
	} {
		t.Run(test.name, func(t *testing.T) {
			evidence, expected := mixedApplicationSet(t)
			test.update(&evidence.Records[0])
			outcome, err := EvaluateApplicationSet(evidence, expected)
			if err != nil {
				t.Fatal(err)
			}
			var output bytes.Buffer
			if err := WriteApplicationSetJSON(&output, outcome); err != nil {
				t.Fatal(err)
			}
			var report applicationSetReport
			if err := json.Unmarshal(output.Bytes(), &report); err != nil {
				t.Fatal(err)
			}
			if report.Status != test.status || report.Reason != test.reason || report.ExitCode != test.code ||
				outcome.ExitCode() != test.code || report.Operation != Restore || len(report.Records) != 2 {
				t.Fatalf("unexpected final decision: %+v", report)
			}
			a, b := report.Records[0], report.Records[1]
			if a.Expectation != Retain || a.Status != Pass || a.ExitCode != 0 ||
				b.Expectation != Remove || b.Status != test.recordStatus || b.ExitCode != test.code || b.Predicate.Status != test.predicate {
				t.Fatalf("unexpected record decisions: %+v", report.Records)
			}
			for _, binding := range expected.Records {
				for _, private := range []string{binding.Session, binding.Attempt, binding.Contract, binding.Store, binding.Record} {
					if strings.Contains(output.String(), private) {
						t.Fatal("report disclosed a private binding")
					}
				}
			}
		})
	}
}

func TestEvaluateApplicationSetPrecedence(t *testing.T) {
	evidence, expected := mixedApplicationSet(t)
	evidence.Records[1].Transition.Status = "error"
	evidence.Records[0].Cleanup.Status = "unknown"
	for _, want := range []string{"execution_failed", "cleanup_incomplete"} {
		outcome, err := EvaluateApplicationSet(evidence, expected)
		if err != nil || outcome.report.Reason != want || outcome.ExitCode() != 2 {
			t.Fatalf("got %+v, %v; want error/%s", outcome.report, err, want)
		}
		expected.Records[0], expected.Records[1] = expected.Records[1], expected.Records[0]
	}
	evidence.Records[0].Observed.Observations[0].State = Matching
	evidence.Records[0].Cleanup.Status = "complete"
	outcome, err := EvaluateApplicationSet(evidence, expected)
	if err != nil || outcome.report.Status != Error || outcome.ExitCode() != 2 {
		t.Fatal("later execution error did not outrank a violation")
	}
}

func TestEvaluateApplicationSetRejectsSubstitution(t *testing.T) {
	for name, change := range map[string]func(*ApplicationEvidenceSet, *ApplicationExpectedSet){
		"no records": func(e *ApplicationEvidenceSet, x *ApplicationExpectedSet) { e.Records, x.Records = nil, nil },
		"missing":    func(e *ApplicationEvidenceSet, _ *ApplicationExpectedSet) { e.Records = e.Records[:1] },
		"extra": func(e *ApplicationEvidenceSet, _ *ApplicationExpectedSet) {
			e.Records = append(e.Records, e.Records[0])
		},
		"duplicate evidence": func(e *ApplicationEvidenceSet, _ *ApplicationExpectedSet) {
			e.Records[1] = e.Records[0]
		},
		"duplicate ledger": func(_ *ApplicationEvidenceSet, x *ApplicationExpectedSet) {
			x.Records[1] = x.Records[0]
		},
		"wrong record": func(_ *ApplicationEvidenceSet, x *ApplicationExpectedSet) {
			x.Records[1].Record = strings.Repeat("5", 32)
		},
		"wrong store": func(_ *ApplicationEvidenceSet, x *ApplicationExpectedSet) {
			x.Records[1].Store = strings.Repeat("5", 32)
		},
		"wrong contract": func(_ *ApplicationEvidenceSet, x *ApplicationExpectedSet) {
			x.Records[1].Contract = x.Records[0].Contract
		},
		"mixed operation": func(e *ApplicationEvidenceSet, x *ApplicationExpectedSet) {
			e.Records[0], x.Records[1] = setApplicationFixture(t, Reset, Remove, 2, 1)
		},
		"wrong operation": func(_ *ApplicationEvidenceSet, x *ApplicationExpectedSet) { x.Operation = Reset },
		"mixed session": func(e *ApplicationEvidenceSet, x *ApplicationExpectedSet) {
			r := &e.Records[0]
			x.Records[1].Session = strings.Repeat("5", 32)
			for _, receipt := range []*ApplicationReceipt{&r.Prepared, &r.Transition, &r.Observed, &r.Cleanup} {
				receipt.Binding.Session = x.Records[1].Session
			}
		},
		"mixed attempt": func(e *ApplicationEvidenceSet, x *ApplicationExpectedSet) {
			r := &e.Records[0]
			x.Records[1].Attempt = strings.Repeat("5", 32)
			for _, receipt := range []*ApplicationReceipt{&r.Prepared, &r.Transition, &r.Observed, &r.Cleanup} {
				receipt.Binding.Attempt = x.Records[1].Attempt
			}
		},
		"wrong receipt phase": func(e *ApplicationEvidenceSet, _ *ApplicationExpectedSet) {
			e.Records[1].Transition.Binding.Phase = "prepared"
		},
	} {
		t.Run(name, func(t *testing.T) {
			evidence, expected := mixedApplicationSet(t)
			change(&evidence, &expected)
			outcome, err := EvaluateApplicationSet(evidence, expected)
			var output bytes.Buffer
			if !errors.Is(err, ErrInvalid) || outcome.ExitCode() != 2 || !errors.Is(WriteApplicationSetJSON(&output, outcome), ErrInvalid) || output.Len() != 0 {
				t.Fatal("invalid set did not fail closed")
			}
		})
	}
}

func TestEvaluateApplicationSetLimitsAndShape(t *testing.T) {
	evidence := ApplicationEvidenceSet{Version: ApplicationSetVersion}
	expected := ApplicationExpectedSet{Version: ApplicationSetVersion, Operation: Reset}
	for i := 0; i <= MaxApplicationSetRecords; i++ {
		e, x := setApplicationFixture(t, Reset, Remove, 1, i)
		evidence.Records = append(evidence.Records, e)
		expected.Records = append(expected.Records, x)
	}
	if _, err := EvaluateApplicationSet(evidence, expected); !errors.Is(err, ErrInvalid) {
		t.Fatal("more than the supported number of records was accepted")
	}
	evidence.Records, expected.Records = evidence.Records[:MaxApplicationSetRecords], expected.Records[:MaxApplicationSetRecords]
	e, err := json.Marshal(evidence)
	if err != nil {
		t.Fatal(err)
	}
	x, err := json.Marshal(expected)
	if err != nil {
		t.Fatal(err)
	}
	boundary := string(e) + strings.Repeat(" ", MaxDocumentBytes-len(e)-len(x))
	outcome, err := EvaluateApplicationSetJSON(strings.NewReader(boundary), bytes.NewReader(x))
	if err != nil || outcome.ExitCode() != 0 || len(outcome.report.Records) != MaxApplicationSetRecords {
		t.Fatal("valid set at both limits did not pass")
	}
	for name, inputs := range map[string][2]string{
		"combined oversized": {boundary + " ", string(x)},
		"oversized expected": {string(e), string(x) + strings.Repeat(" ", MaxDocumentBytes)},
		"duplicate key":      {strings.Replace(string(e), "{", `{"records":[],`, 1), string(x)},
		"unknown key":        {string(e), strings.Replace(string(x), "{", `{"unknown":"canary",`, 1)},
		"case variant":       {strings.Replace(string(e), `"records"`, `"Records"`, 1), string(x)},
		"trailing JSON":      {string(e), string(x) + "{}"},
		"null records":       {`{"version":"afterstate/application-set/v1","records":null}`, string(x)},
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := EvaluateApplicationSetJSON(strings.NewReader(inputs[0]), strings.NewReader(inputs[1])); !errors.Is(err, ErrInvalid) {
				t.Fatal("malformed or oversized set was accepted")
			}
		})
	}
}
