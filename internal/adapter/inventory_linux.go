// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

//go:build linux

package adapter

import (
	"bytes"
	"context"
	"encoding/json/v2"
	"errors"
	"io"
	"net"
	"net/http"
	"net/url"
	"path/filepath"
	"regexp"
	"strings"
	"sync/atomic"
	"time"

	"github.com/haawklabs/afterstate/audit"
	"github.com/haawklabs/afterstate/internal/safefile"
)

const (
	inventoryLimit = 64
	inventoryBytes = 1 << 20
)

var (
	labelKeyPattern       = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$`)
	volumeNamePattern     = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]{0,255}$`)
	visibleASCIIPattern   = regexp.MustCompile(`^[!-~]{1,256}$`)
	errInventoryOversize  = errors.New("Docker inventory limit exceeded")
	errInventoryAmbiguous = errors.New("Docker inventory identity ambiguous")
	errInventoryMismatch  = errors.New("Docker inventory daemon mismatch")
)

type dockerOwnership struct {
	Version    string `json:"version"`
	DaemonID   string `json:"daemon_id"`
	LabelKey   string `json:"label_key"`
	LabelValue string `json:"label_value"`
	Allocation string `json:"allocation"`
}

type InventoryResult struct {
	Version string           `json:"version"`
	Status  string           `json:"status"`
	Counts  *InventoryCounts `json:"counts"`
}

type InventoryCounts struct {
	Containers int `json:"containers"`
	Networks   int `json:"networks"`
	Volumes    int `json:"volumes"`
}

// DockerInventory reads one coordinator-supplied ownership record and observes
// resources through the selected Unix socket.
func DockerInventory(ctx context.Context, endpoint, ownershipPath string) InventoryResult {
	result := InventoryResult{Version: "afterstate/docker-inventory/v1"}
	path, err := filepath.Abs(ownershipPath)
	if err != nil {
		result.Status = "invalid_ownership"
		return result
	}
	raw, err := safefile.ReadRegular(filepath.Dir(path), filepath.Base(path), 4096)
	var owner dockerOwnership
	if err != nil || audit.DecodeStrict(bytes.NewReader(raw), &owner) != nil ||
		owner.Version != "afterstate/docker-ownership/v1" || !visibleASCIIPattern.MatchString(owner.DaemonID) ||
		!labelKeyPattern.MatchString(owner.LabelKey) || !visibleASCIIPattern.MatchString(owner.LabelValue) ||
		(owner.Allocation != "settled" && owner.Allocation != "pending" && owner.Allocation != "unknown") {
		result.Status = "invalid_ownership"
		return result
	}
	socket := strings.TrimPrefix(endpoint, "unix://")
	if !localEndpoint(endpoint) || !filepath.IsAbs(socket) || strings.ContainsAny(socket, "%?#\x00") {
		result.Status = "invalid_endpoint"
		return result
	}

	ctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	var dialed atomic.Bool
	transport := &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		// A second connection could reach a replacement daemon at the same path.
		if dialed.Swap(true) {
			return nil, ErrCommand
		}
		return (&net.Dialer{}).DialContext(ctx, "unix", socket)
	}, MaxResponseHeaderBytes: 16 << 10, DisableCompression: true}
	defer transport.CloseIdleConnections()
	client := &http.Client{
		Transport: transport,
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}

	counts, err := scanDockerInventory(ctx, client, owner)
	switch {
	case errors.Is(err, errInventoryOversize):
		result.Status = "oversize"
	case errors.Is(err, errInventoryAmbiguous):
		result.Status = "ambiguous_identity"
	case errors.Is(err, errInventoryMismatch):
		result.Status = "daemon_mismatch"
	case err != nil:
		result.Status = "unavailable"
	default:
		result.Counts = &counts
		switch {
		case owner.Allocation != "settled":
			result.Status = "unresolved_allocation"
		case counts == (InventoryCounts{}):
			result.Status = "empty"
		default:
			result.Status = "present"
		}
	}
	return result
}

type inventoryResource struct {
	ID     string            `json:"Id"`
	Name   string            `json:"Name"`
	Labels map[string]string `json:"Labels"`
}

func scanDockerInventory(ctx context.Context, client *http.Client, owner dockerOwnership) (InventoryCounts, error) {
	var counts InventoryCounts
	if err := checkInventoryDaemon(ctx, client, owner.DaemonID); err != nil {
		return counts, err
	}

	// Use the engine filter to bound the scan to the selected run. Verify every
	// returned label independently before counting any resource.
	filter, err := json.Marshal(map[string]map[string]bool{"label": {owner.LabelKey + "=" + owner.LabelValue: true}})
	if err != nil {
		return counts, err
	}
	query := url.Values{"filters": {string(filter)}}.Encode()
	var containers, networks []inventoryResource
	var volumes struct {
		Volumes  []inventoryResource `json:"Volumes"`
		Warnings []string            `json:"Warnings"`
	}
	for _, scan := range []struct {
		path   string
		target any
	}{
		{"/containers/json?all=1&" + query, &containers},
		{"/networks?" + query, &networks},
		{"/volumes?" + query, &volumes},
	} {
		if err := getInventory(ctx, client, scan.path, scan.target); err != nil {
			return counts, err
		}
	}
	if len(volumes.Warnings) != 0 {
		return counts, ErrCommand
	}
	for _, group := range []struct {
		resources []inventoryResource
		volumes   bool
	}{
		{containers, false},
		{networks, false},
		{volumes.Volumes, true},
	} {
		if err := validateInventoryResources(owner, group.resources, group.volumes); err != nil {
			return counts, err
		}
	}
	if err := checkInventoryDaemon(ctx, client, owner.DaemonID); err != nil {
		return counts, err
	}
	return InventoryCounts{len(containers), len(networks), len(volumes.Volumes)}, nil
}

func validateInventoryResources(owner dockerOwnership, resources []inventoryResource, volumes bool) error {
	if resources == nil {
		return errInventoryAmbiguous
	}
	if len(resources) > inventoryLimit {
		return errInventoryOversize
	}
	seen := make(map[string]bool, len(resources))
	for _, item := range resources {
		identity := item.ID
		valid := validHex(identity, 64) && identity == strings.ToLower(identity)
		if volumes {
			identity = item.Name
			valid = volumeNamePattern.MatchString(identity)
		}
		if !valid || seen[identity] || item.Labels[owner.LabelKey] != owner.LabelValue {
			return errInventoryAmbiguous
		}
		seen[identity] = true
	}
	return nil
}

func checkInventoryDaemon(ctx context.Context, client *http.Client, expected string) error {
	var identity struct {
		ID     string `json:"ID"`
		OSType string `json:"OSType"`
	}
	if err := getInventory(ctx, client, "/info", &identity); err != nil {
		return err
	}
	if !visibleASCIIPattern.MatchString(identity.ID) || identity.OSType != "linux" {
		return errInventoryAmbiguous
	}
	if identity.ID != expected {
		return errInventoryMismatch
	}
	return nil
}

func getInventory(ctx context.Context, client *http.Client, path string, target any) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://docker"+path, nil)
	if err != nil {
		return ErrCommand
	}
	resp, err := client.Do(req)
	if err != nil {
		return ErrCommand
	}
	defer func() { _ = resp.Body.Close() }()
	if resp.StatusCode != http.StatusOK {
		return ErrCommand
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, inventoryBytes+1))
	if err != nil {
		return ErrCommand
	}
	if len(body) > inventoryBytes {
		return errInventoryOversize
	}
	if json.Unmarshal(body, target) != nil {
		return errInventoryAmbiguous
	}
	return nil
}
