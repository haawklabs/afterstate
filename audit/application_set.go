// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

package audit

import (
	"encoding/json"
	"io"
)

const ApplicationSetVersion = "afterstate/application-set/v1"
const MaxApplicationSetRecords = 64

type ApplicationEvidenceSet struct {
	Version string                `json:"version"`
	Records []ApplicationEvidence `json:"records"`
}

// ApplicationExpectedSet comes from the trusted ledger before collection.
type ApplicationExpectedSet struct {
	Version   string                `json:"version"`
	Operation Operation             `json:"operation"`
	Records   []ApplicationExpected `json:"records"`
}

type applicationRecordID struct {
	store  string
	record string
}

type applicationRecordDecision struct {
	Probe       Probe       `json:"probe"`
	Expectation Expectation `json:"expectation"`
	applicationFinding
	Predicate applicationFinding `json:"predicate"`
	ExitCode  int                `json:"exit_code"`
}

type applicationSetReport struct {
	ToolVersion string    `json:"tool_version"`
	Version     string    `json:"version"`
	Operation   Operation `json:"operation"`
	applicationFinding
	ExitCode int                         `json:"exit_code"`
	Records  []applicationRecordDecision `json:"records"`
}

// ApplicationSetOutcome contains a normalized decision for an entire registered set.
type ApplicationSetOutcome struct {
	report applicationSetReport
}

func (o ApplicationSetOutcome) ExitCode() int {
	if len(o.report.Records) == 0 {
		return 2
	}
	return o.report.ExitCode
}

// EvaluateApplicationSetJSON decodes both closed documents within one byte budget,
// binds every record to its trusted ledger entry and evaluates the complete set.
func EvaluateApplicationSetJSON(evidence, expected io.Reader) (ApplicationSetOutcome, error) {
	input := &io.LimitedReader{R: expected, N: MaxDocumentBytes + 1}
	var ledger ApplicationExpectedSet
	if err := DecodeStrict(input, &ledger); err != nil {
		return ApplicationSetOutcome{}, err
	}
	input.R = evidence
	var supplied ApplicationEvidenceSet
	if err := DecodeStrict(input, &supplied); err != nil || input.N == 0 {
		return ApplicationSetOutcome{}, ErrInvalid
	}
	return EvaluateApplicationSet(supplied, ledger)
}

// EvaluateApplicationSet requires exactly one valid evidence document per ledger
// entry. Results use ledger order even if collection supplied a different order.
func EvaluateApplicationSet(evidence ApplicationEvidenceSet, expected ApplicationExpectedSet) (ApplicationSetOutcome, error) {
	count := len(expected.Records)
	if expected.Version != ApplicationSetVersion || evidence.Version != ApplicationSetVersion ||
		count == 0 || count > MaxApplicationSetRecords || len(evidence.Records) != count {
		return ApplicationSetOutcome{}, ErrInvalid
	}

	remaining := make(map[applicationRecordID]ApplicationEvidence, count)
	for _, e := range evidence.Records {
		id := applicationRecordID{e.Store, e.Record}
		if _, exists := remaining[id]; exists {
			return ApplicationSetOutcome{}, ErrInvalid
		}
		remaining[id] = e
	}
	report := applicationSetReport{
		ToolVersion: ToolVersion, Version: ApplicationSetVersion, Operation: expected.Operation,
		applicationFinding: applicationFinding{Pass, "all_records_passed"},
		Records:            make([]applicationRecordDecision, 0, count),
	}
	active := expected.Records[0]
	for _, binding := range expected.Records {
		id := applicationRecordID{binding.Store, binding.Record}
		e, found := remaining[id]
		if !found || binding.Session != active.Session || binding.Attempt != active.Attempt ||
			e.Contract.Operation != expected.Operation {
			return ApplicationSetOutcome{}, ErrInvalid
		}
		outcome, err := EvaluateApplicationOutcomeFor(e, binding)
		if err != nil {
			return ApplicationSetOutcome{}, err
		}
		delete(remaining, id)
		record := applicationRecordDecision{
			Probe: outcome.report.Probe, Expectation: outcome.report.Expectation,
			applicationFinding: outcome.decision, Predicate: outcome.predicate,
			ExitCode: outcome.report.ExitCode,
		}
		report.Records = append(report.Records, record)
		if applicationSeverity(record.Status) > applicationSeverity(report.Status) {
			report.applicationFinding = record.applicationFinding
			report.ExitCode = record.ExitCode
		}
	}
	return ApplicationSetOutcome{report: report}, nil
}

// WriteApplicationSetJSON writes the final set and per-record decisions without
// emitting any input identities.
func WriteApplicationSetJSON(w io.Writer, o ApplicationSetOutcome) error {
	if len(o.report.Records) == 0 {
		return ErrInvalid
	}
	return json.NewEncoder(w).Encode(o.report)
}
