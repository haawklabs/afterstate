// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

package audit

import (
	"testing"
)

func BenchmarkEvaluateClone(b *testing.B) {
	e := cloneFixture()
	b.ReportAllocs()
	for b.Loop() {
		if _, err := EvaluateClone(e); err != nil {
			b.Fatal(err)
		}
	}
}
