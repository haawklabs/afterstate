// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

package audit

import (
	"encoding/json"
	"encoding/xml"
	"fmt"
	"io"
)

const ApplicationDecisionVersion = "afterstate/application-report/v2"

type applicationFinding struct {
	Status Status `json:"status"`
	Reason string `json:"reason"`
}

// ApplicationOutcome contains the record report and the final application decision.
type ApplicationOutcome struct {
	report    ApplicationReport
	decision  applicationFinding
	predicate applicationFinding
}

// Report returns the version 1 application report.
func (o ApplicationOutcome) Report() ApplicationReport {
	return o.report
}

// WriteApplicationDecisionJSON writes the version 2 application report.
func WriteApplicationDecisionJSON(w io.Writer, o ApplicationOutcome) error {
	r := o.Report()
	if err := r.Validate(); err != nil {
		return err
	}
	return json.NewEncoder(w).Encode(map[string]any{
		"tool_version":     r.ToolVersion,
		"version":          ApplicationDecisionVersion,
		"evidence_version": r.Version,
		"evidence":         r.Evidence,
		"operation":        r.Operation,
		"probe":            r.Probe,
		"expectation":      r.Expectation,
		"status":           o.decision.Status,
		"reason":           o.decision.Reason,
		"predicate":        o.predicate,
		"exit_code":        r.ExitCode,
	})
}

// WriteApplicationDecisionJUnit writes one test case for the final decision.
func WriteApplicationDecisionJUnit(w io.Writer, o ApplicationOutcome) error {
	r := o.Report()
	if err := r.Validate(); err != nil {
		return err
	}
	s := junitSuite{Name: "afterstate-application-v2", Tests: 1}
	c := junitCase{Name: string(r.Probe) + "/" + string(r.Expectation)}
	c.SystemOut = fmt.Sprintf("status=%s\nreason=%s\nexit_code=%d\npredicate.status=%s\npredicate.reason=%s",
		o.decision.Status, o.decision.Reason, r.ExitCode, o.predicate.Status, o.predicate.Reason)
	switch o.decision.Status {
	case Pass:
	case Fail:
		c.Failure = &junitMessage{o.decision.Reason}
		s.Failures = 1
	default:
		c.Error = &junitMessage{o.decision.Reason}
		s.Errors = 1
	}
	s.Cases = []junitCase{c}
	return xml.NewEncoder(w).Encode(s)
}

// WriteApplicationDecisionSARIF writes findings for the final decision and records the predicate as metadata.
func WriteApplicationDecisionSARIF(w io.Writer, o ApplicationOutcome) error {
	r := o.Report()
	if err := r.Validate(); err != nil {
		return err
	}
	results := []any{}
	if o.decision.Status != Pass {
		level := "warning"
		if o.decision.Status == Fail || o.decision.Status == Error {
			level = "error"
		}
		results = append(results, map[string]any{
			"ruleId": string(r.Probe), "level": level,
			"message": map[string]string{"text": o.decision.Reason},
		})
	}
	return json.NewEncoder(w).Encode(map[string]any{
		"version": "2.1.0", "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
		"runs": []any{map[string]any{
			"tool":        map[string]any{"driver": map[string]string{"name": "afterstate", "version": r.ToolVersion}},
			"invocations": []any{map[string]any{"executionSuccessful": r.Execution == "complete", "exitCode": r.ExitCode}},
			"results":     results,
			"properties": map[string]any{
				"reportVersion": ApplicationDecisionVersion,
				"status":        o.decision.Status,
				"reason":        o.decision.Reason,
				"predicate":     o.predicate,
			},
		}},
	})
}
