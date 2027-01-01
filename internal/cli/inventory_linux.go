// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

//go:build linux && (amd64 || arm64)

package cli

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"

	"github.com/haawklabs/afterstate/internal/adapter"
)

func inventory(ctx context.Context, args []string, out, diagnostics io.Writer) int {
	flags := flag.NewFlagSet("inventory", flag.ContinueOnError)
	flags.SetOutput(io.Discard)
	endpoint := flags.String("endpoint", "", "explicit local Docker endpoint")
	ownership := flags.String("ownership", "", "private Docker ownership record")
	if flags.Parse(args) != nil || flags.NArg() != 0 || *endpoint == "" || *ownership == "" {
		_, _ = fmt.Fprintln(diagnostics, "usage: afterstate inventory --endpoint UNIX_ENDPOINT --ownership FILE")
		return 2
	}
	result := adapter.DockerInventory(ctx, *endpoint, *ownership)
	if json.NewEncoder(out).Encode(result) != nil {
		return 2
	}
	switch result.Status {
	case "empty", "present":
		return 0
	case "unresolved_allocation":
		return 1
	default:
		return 2
	}
}
