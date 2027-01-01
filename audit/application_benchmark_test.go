// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

package audit

import "testing"

func BenchmarkEvaluateApplication(b *testing.B) {
	e, _ := applicationFixture(b, Remove)
	b.ReportAllocs()
	for b.Loop() {
		if _, err := EvaluateApplication(e); err != nil {
			b.Fatal(err)
		}
	}
}
