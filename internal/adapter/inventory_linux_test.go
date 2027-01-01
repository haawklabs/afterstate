// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

//go:build linux

package adapter

import (
	"context"
	"errors"
	"io"
	"net/http"
	"strings"
	"testing"
)

type inventoryTransport func(*http.Request) (*http.Response, error)

func (f inventoryTransport) RoundTrip(r *http.Request) (*http.Response, error) {
	return f(r)
}

type inventoryTestBody struct {
	io.Reader
	closed bool
}

func (b *inventoryTestBody) Close() error {
	b.closed = true
	return nil
}

type brokenInventoryReader struct{}

func (brokenInventoryReader) Read([]byte) (int, error) { return 0, io.ErrUnexpectedEOF }

func TestInventoryResponseFailureClosesBody(t *testing.T) {
	for _, tc := range []struct {
		name   string
		status int
		reader io.Reader
		want   error
	}{
		{"failed HTTP status", http.StatusServiceUnavailable, strings.NewReader("{}"), ErrCommand},
		{"interrupted body", http.StatusOK, brokenInventoryReader{}, ErrCommand},
		{"ambiguous JSON", http.StatusOK, strings.NewReader(`{"ID":"one","ID":"two"}`), errInventoryAmbiguous},
		{"response limit", http.StatusOK, strings.NewReader(strings.Repeat(" ", inventoryBytes+1)), errInventoryOversize},
	} {
		t.Run(tc.name, func(t *testing.T) {
			body := &inventoryTestBody{Reader: tc.reader}
			client := &http.Client{Transport: inventoryTransport(func(request *http.Request) (*http.Response, error) {
				if request.Method != http.MethodGet || request.URL.String() != "http://docker/info" {
					t.Fatalf("unexpected inventory request: %s %s", request.Method, request.URL)
				}
				return &http.Response{StatusCode: tc.status, Body: body}, nil
			})}
			err := checkInventoryDaemon(t.Context(), client, "one")
			if !errors.Is(err, tc.want) || !body.closed {
				t.Fatalf("inventory returned %v, want %v, body closed=%v", err, tc.want, body.closed)
			}
		})
	}
}

func TestInventoryTransportFailureStopsBeforeListingResources(t *testing.T) {
	calls := 0
	client := &http.Client{Transport: inventoryTransport(func(request *http.Request) (*http.Response, error) {
		calls++
		if !errors.Is(request.Context().Err(), context.Canceled) || request.URL.Path != "/info" {
			t.Fatalf("unexpected request after cancellation: %s, %v", request.URL, request.Context().Err())
		}
		return nil, request.Context().Err()
	})}
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	counts, err := scanDockerInventory(ctx, client, dockerOwnership{DaemonID: "fixture"})
	if !errors.Is(err, ErrCommand) || counts != (InventoryCounts{}) || calls != 1 {
		t.Fatalf("cancelled inventory yielded %+v, %v after %d calls", counts, err, calls)
	}
}
