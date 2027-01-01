# Go library and command-line tool

The Go module is `github.com/haawklabs/afterstate`. Its public [`audit` package](https://pkg.go.dev/github.com/haawklabs/afterstate@v0.3.0/audit) evaluates supplied lifecycle evidence in process. Python is not required for this API or to install the Go command-line tool. Individual probes and framework integrations can have additional runtime dependencies. Python integration packages connect the executable to supported Inspect and Harbor workloads.

The current stable release is `v0.3.0`. Use Go 1.27 or later. The module remains pre-1.0; future minor releases may change APIs, so review release notes before upgrading.

## Use the library

From your own Go module:

```sh
go get github.com/haawklabs/afterstate@v0.3.0
```

This program reads reset or resume evidence from standard input and writes a JSON report:

```go
package main

import (
    "encoding/json"
    "log"
    "os"

    "github.com/haawklabs/afterstate/audit"
)

func main() {
    evidence, err := audit.DecodeEvidence(os.Stdin)
    if err != nil {
        log.Fatal(err)
    }
    report, err := audit.Evaluate(evidence)
    if err != nil {
        log.Fatal(err)
    }
    if err := json.NewEncoder(os.Stdout).Encode(report); err != nil {
        log.Fatal(err)
    }
    os.Exit(report.ExitCode)
}
```

The committed [synthetic clean-reset evidence](../examples/evidence/reset-clean.json) is a runnable example. Report exit codes are 0 for pass, 1 for a contract violation, 2 for execution error and 3 for incomplete coverage. Invalid input is returned as a Go error; this sample logs it and exits before producing a report.

Evaluation checks the supplied evidence and its declared contract. It does not collect evidence, authenticate its origin, clean resources or grant permission to schedule another task. Clone, application and boundary evaluation have separate APIs and contracts. For [registered application records](application-state.md), use `audit.EvaluateApplicationFor` for a single record or `audit.EvaluateApplicationSet` for a set, and check the final outcome before reusing the state. See the [design](design.md) and [safety model](security.md).

## Install the command-line tool

```sh
go install github.com/haawklabs/afterstate/cmd/afterstate@v0.3.0
```

Alternatively, use the platform binaries in the [GitHub release](https://github.com/haawklabs/afterstate/releases/tag/v0.3.0) and follow [release verification](../RELEASING.md). See the [quickstart](quickstart.md) for commands and the [compatibility matrix](compatibility.md) for platform limits.
