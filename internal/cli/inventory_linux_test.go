// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

//go:build linux && (amd64 || arm64)

package cli

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"sync"
	"testing"

	"github.com/haawklabs/afterstate/internal/adapter"
)

const fixtureOwner = "synthetic-owner-1"

func TestDockerInventory(t *testing.T) {
	t.Setenv("DOCKER_HOST", "tcp://unselected.example:2375")
	t.Setenv("DOCKER_CONTEXT", "unselected")
	container := fmt.Sprintf(`{"Id":%q,"Labels":{"org.example.owner":%q}}`, strings.Repeat("a", 64), fixtureOwner)
	network := fmt.Sprintf(`{"Id":%q,"Labels":{"org.example.owner":%q}}`, strings.Repeat("b", 64), fixtureOwner)
	volume := fmt.Sprintf(`{"Name":"synthetic-volume","Labels":{"org.example.owner":%q}}`, fixtureOwner)
	manyVolumes := make([]string, 65)
	for i := range manyVolumes {
		manyVolumes[i] = strings.Replace(volume, "synthetic-volume", fmt.Sprintf("synthetic-volume-%d", i), 1)
	}

	const (
		info       = "/info"
		containers = "/containers/json"
		networks   = "/networks"
		volumes    = "/volumes"
	)
	fullScan := []string{info, containers, networks, volumes, info}
	counts := func(c, n, v int) *adapter.InventoryCounts {
		return &adapter.InventoryCounts{Containers: c, Networks: n, Volumes: v}
	}
	cases := []struct {
		name       string
		allocation string
		responses  map[string]string
		order      []string
		status     string
		counts     *adapter.InventoryCounts
		exit       int
	}{
		{"empty", "settled", nil, fullScan, "empty", counts(0, 0, 0), 0},
		{"present", "settled", map[string]string{
			containers: "[" + container + "]",
			networks:   "[" + network + "]",
			volumes:    `{"Volumes":[` + volume + `],"Warnings":null}`,
		}, fullScan, "present", counts(1, 1, 1), 0},
		{"pending", "pending", nil, fullScan, "unresolved_allocation", counts(0, 0, 0), 1},
		{"unknown", "unknown", map[string]string{
			containers: "[" + container + "]",
		}, fullScan, "unresolved_allocation", counts(1, 0, 0), 1},
		{"invalid ownership", "invalid", nil, nil, "invalid_ownership", nil, 2},
		{"daemon mismatch", "settled", map[string]string{
			info: `{"ID":"synthetic-foreign-daemon","OSType":"linux"}`,
		}, []string{info}, "daemon_mismatch", nil, 2},
		{"changed daemon", "settled", map[string]string{
			"final info": `{"ID":"synthetic-foreign-daemon","OSType":"linux"}`,
		}, fullScan, "daemon_mismatch", nil, 2},
		{"foreign peer under matching filter", "settled", map[string]string{
			containers: "[" + container + "," + strings.ReplaceAll(
				strings.ReplaceAll(container, strings.Repeat("a", 64), strings.Repeat("c", 64)),
				fixtureOwner, fixtureOwner+"-peer",
			) + "]",
		}, fullScan[:4], "ambiguous_identity", nil, 2},
		{"key comparison is exact", "settled", map[string]string{
			networks: "[" + strings.ReplaceAll(network, "org.example.owner", "Org.example.owner") + "]",
		}, fullScan[:4], "ambiguous_identity", nil, 2},
		{"duplicate volume label keys", "settled", map[string]string{
			volumes: `{"Volumes":[` + strings.Replace(
				volume, `"org.example.owner":`, `"org.example.owner":"other-owner","org.example.owner":`, 1,
			) + `]}`,
		}, fullScan[:4], "ambiguous_identity", nil, 2},
		{"duplicate container identity", "settled", map[string]string{
			containers: "[" + container + "," + container + "]",
		}, fullScan[:4], "ambiguous_identity", nil, 2},
		{"noncanonical container identity", "settled", map[string]string{
			containers: "[" + strings.ReplaceAll(container, strings.Repeat("a", 64), strings.Repeat("A", 64)) + "]",
		}, fullScan[:4], "ambiguous_identity", nil, 2},
		{"oversize count", "settled", map[string]string{
			volumes: `{"Volumes":[` + strings.Join(manyVolumes, ",") + `]}`,
		}, fullScan[:4], "oversize", nil, 2},
		{"oversize response", "settled", map[string]string{
			volumes: strings.Repeat(" ", (1<<20)+1),
		}, fullScan[:4], "oversize", nil, 2},
		{"volume warnings", "settled", map[string]string{
			volumes: `{"Volumes":[],"Warnings":["private daemon error"]}`,
		}, fullScan[:4], "unavailable", nil, 2},
		{"missing volumes", "settled", map[string]string{
			volumes: `{}`,
		}, fullScan[:4], "ambiguous_identity", nil, 2},
		{"null containers", "settled", map[string]string{
			containers: `null`,
		}, fullScan[:4], "ambiguous_identity", nil, 2},
		{"unavailable", "settled", map[string]string{
			networks: "unavailable",
		}, fullScan[:3], "unavailable", nil, 2},
		{"redirect", "settled", map[string]string{
			networks: "redirect",
		}, fullScan[:3], "unavailable", nil, 2},
		{"closed connection", "settled", map[string]string{
			networks: "close",
		}, fullScan[:3], "unavailable", nil, 2},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			directory := t.TempDir()
			socket := filepath.Join(directory, "docker.sock")
			listener, err := net.Listen("unix", socket)
			if err != nil {
				t.Fatal(err)
			}
			var mu sync.Mutex
			var requests []string
			server := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				mu.Lock()
				defer mu.Unlock()
				requests = append(requests, r.URL.Path)
				if r.Method != http.MethodGet {
					t.Errorf("unexpected method %s", r.Method)
				}
				if r.URL.Path != info {
					if r.URL.Query().Get("filters") != `{"label":{"org.example.owner=synthetic-owner-1":true}}` {
						t.Error("list received an inexact ownership filter")
					}
					if r.URL.Path == containers && r.URL.Query().Get("all") != "1" {
						t.Error("container list omitted stopped containers")
					}
				}
				response := tc.responses[r.URL.Path]
				if r.URL.Path == info && len(requests) > 1 && tc.responses["final info"] != "" {
					response = tc.responses["final info"]
				}
				switch response {
				case "unavailable":
					http.Error(w, "private daemon error", http.StatusServiceUnavailable)
					return
				case "redirect":
					http.Redirect(w, r, "http://unselected.example/info", http.StatusFound)
					return
				case "close":
					w.Header().Set("Connection", "close")
					response = "[]"
				case "":
					switch r.URL.Path {
					case info:
						response = `{"ID":"synthetic-daemon","OSType":"linux","Other":true}`
					case volumes:
						response = `{"Volumes":[],"Warnings":null}`
					default:
						response = "[]"
					}
				}
				_, _ = fmt.Fprint(w, response)
			})}
			finished := make(chan struct{})
			go func() {
				defer close(finished)
				_ = server.Serve(listener)
			}()
			t.Cleanup(func() {
				_ = server.Close()
				<-finished
			})
			path := filepath.Join(directory, "ownership.json")
			record := fmt.Sprintf(`{"version":"afterstate/docker-ownership/v1","daemon_id":"synthetic-daemon","label_key":"org.example.owner","label_value":%q,"allocation":%q}`, fixtureOwner, tc.allocation)
			if err := os.WriteFile(path, []byte(record), 0600); err != nil {
				t.Fatal(err)
			}
			var out, diagnostics bytes.Buffer
			code := Run(t.Context(), []string{"inventory", "--endpoint", "unix://" + socket, "--ownership", path}, strings.NewReader(""), &out, &diagnostics)
			expected, err := json.Marshal(adapter.InventoryResult{
				Version: "afterstate/docker-inventory/v1", Status: tc.status, Counts: tc.counts,
			})
			if err != nil {
				t.Fatal(err)
			}
			if code != tc.exit || strings.TrimSpace(out.String()) != string(expected) || diagnostics.Len() != 0 {
				t.Errorf("exit=%d output=%q diagnostics=%q", code, out.String(), diagnostics.String())
			}
			mu.Lock()
			if !reflect.DeepEqual(requests, tc.order) {
				t.Errorf("requests=%v, want %v", requests, tc.order)
			}
			mu.Unlock()
			after, err := os.ReadFile(path)
			if err != nil || string(after) != record {
				t.Error("ownership record changed")
			}
			files, err := os.ReadDir(directory)
			if err != nil || len(files) != 2 {
				t.Error("inventory modified the fixture directory")
			}
		})
	}
}

func TestInventoryEndpointUnavailable(t *testing.T) {
	directory := t.TempDir()
	path := filepath.Join(directory, "ownership.json")
	if err := os.WriteFile(path, []byte(`{"version":"afterstate/docker-ownership/v1","daemon_id":"synthetic-daemon","label_key":"org.example.owner","label_value":"synthetic-owner","allocation":"settled"}`), 0600); err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		endpoint string
		status   string
	}{
		{"unix://" + filepath.Join(directory, "missing.sock"), "unavailable"},
		{"tcp://example.invalid:2375", "invalid_endpoint"},
		{"unix:///tmp/../var/run/docker.sock", "invalid_endpoint"},
	} {
		var out, diagnostics bytes.Buffer
		code := Run(context.Background(), []string{"inventory", "--endpoint", tc.endpoint, "--ownership", path}, nil, &out, &diagnostics)
		if code != 2 || out.String() != fmt.Sprintf("{\"version\":\"afterstate/docker-inventory/v1\",\"status\":%q,\"counts\":null}\n", tc.status) || diagnostics.Len() != 0 {
			t.Errorf("exit=%d output=%q diagnostics=%q", code, out.String(), diagnostics.String())
		}
	}
}
