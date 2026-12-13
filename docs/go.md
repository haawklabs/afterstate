# Go library and command-line tool

The Go module is `github.com/haawklabs/afterstate`. Its public [`audit` package](https://pkg.go.dev/github.com/haawklabs/afterstate@v0.1.0-dev/audit) evaluates supplied lifecycle evidence in process. Python is not required for this API or to install the Go command-line tool. Individual probes and framework integrations can have additional runtime dependencies. Python integration packages connect the executable to supported Inspect and Harbor workloads.

The initial development version is `v0.1.0-dev`. It is not a stable API commitment. Use Go 1.27 or later.

## Use the library

From your own Go module:

```sh
go get github.com/haawklabs/afterstate@v0.1.0-dev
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

Evaluation checks the supplied evidence and its declared contract. It does not collect evidence, authenticate its origin, clean resources or grant permission to schedule another task. Clone, application and boundary evaluation have separate APIs and contracts. See the [design](design.md) and [safety model](security.md).

## Install the command-line tool

```sh
go install github.com/haawklabs/afterstate/cmd/afterstate@v0.1.0-dev
```

Alternatively, use the platform binaries in the [GitHub prerelease](https://github.com/haawklabs/afterstate/releases/tag/v0.1.0-dev) and follow [release verification](../RELEASING.md). See the [quickstart](quickstart.md) for commands and the [compatibility matrix](compatibility.md) for platform limits.
