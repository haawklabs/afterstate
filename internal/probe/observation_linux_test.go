// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

//go:build linux && (amd64 || arm64)

package probe

import (
	"bytes"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/haawklabs/afterstate/audit"
	"golang.org/x/sys/unix"
)

func TestSharedMemoryObservationChecksIdentityAndContent(t *testing.T) {
	id, err := unix.SysvShmGet(unix.IPC_PRIVATE, 32, unix.IPC_CREAT|0600)
	if errors.Is(err, unix.ENOSYS) || errors.Is(err, unix.EPERM) || errors.Is(err, unix.EACCES) {
		t.Skip("System V shared memory unavailable")
	}
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := unix.SysvShmCtl(id, unix.IPC_RMID, nil); err != nil {
			t.Errorf("remove test segment: %v", err)
		}
	})
	payload := bytes.Repeat([]byte{7}, 32)
	mem, err := unix.SysvShmAttach(id, 0, 0)
	if err != nil {
		t.Fatal(err)
	}
	copy(mem, payload)
	if err := unix.SysvShmDetach(mem); err != nil {
		t.Fatal(err)
	}
	var meta unix.SysvShmDesc
	if _, err := unix.SysvShmCtl(id, unix.IPC_STAT, &meta); err != nil {
		t.Fatal(err)
	}
	m := Manifest{Shmid: id, ShmCreated: int(meta.Ctime), ShmSequence: int(meta.Perm.Seq), Hash: hash(payload)}
	if got := inspectShm(m); got != audit.Matching {
		t.Fatalf("matching segment reported %s", got)
	}
	m.Hash = hash(nil)
	if got := inspectShm(m); got != audit.Changed {
		t.Fatalf("different payload reported %s", got)
	}
	m.ShmSequence++
	if got := inspectShm(m); got != audit.Replaced {
		t.Fatalf("different sequence reported %s", got)
	}
	m.Shmid = -1
	if got := inspectShm(m); got != audit.Replaced {
		t.Fatalf("invalid identifier reported %s", got)
	}
	if _, err := unix.SysvShmCtl(id, unix.IPC_STAT, &meta); err != nil || meta.Nattch != 0 {
		t.Fatalf("observation leaked an attachment: %d, %v", meta.Nattch, err)
	}
}

func TestProcessIdentityStatParsing(t *testing.T) {
	root := t.TempDir()
	dir, err := os.Open(root)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = dir.Close() }()
	if _, _, err := processIdentity(dir); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("missing stat returned %v", err)
	}
	for _, content := range []string{"missing delimiter", "42 (nested) S 0"} {
		if err := os.WriteFile(filepath.Join(root, "stat"), []byte(content), 0600); err != nil {
			t.Fatal(err)
		}
		if _, _, err := processIdentity(dir); !errors.Is(err, ErrGuest) {
			t.Fatalf("invalid stat returned %v", err)
		}
	}
	stat := "42 (name with ) spaces) Z " + strings.Repeat("0 ", 18) + "12345 0"
	if err := os.WriteFile(filepath.Join(root, "stat"), []byte(stat), 0600); err != nil {
		t.Fatal(err)
	}
	if start, state, err := processIdentity(dir); start != "12345" || state != "Z" || err != nil {
		t.Fatalf("stat identity = %q, %q, %v", start, state, err)
	}
}

func TestQueueReceiveFailureKeepsStateUncertain(t *testing.T) {
	for _, tc := range []struct {
		err  error
		n    int
		want audit.State
	}{
		{unix.EAGAIN, 0, audit.Changed},
		{unix.EACCES, 0, audit.Denied},
		{nil, -1, audit.Broken},
		{nil, 33, audit.Broken},
	} {
		got := inspectQueuePayload(0, Manifest{}, func(int, []byte) (int, uint32, error) {
			return tc.n, 0, tc.err
		}, func(int, []byte, uint32) error {
			t.Fatal("invalid receive result was sent to the queue")
			return nil
		})
		if got != tc.want {
			t.Errorf("receive (%d, %v) reported %s, want %s", tc.n, tc.err, got, tc.want)
		}
	}
}

func TestPrepareFilesRecordsOwnedMarkersAndStopsOnJournalFailure(t *testing.T) {
	for _, failSave := range []bool{false, true} {
		root := t.TempDir()
		id := strings.Repeat("a", 32)
		marker := bytes.Repeat([]byte{8}, 32)
		m := Manifest{ID: id, Hash: hash(marker)}
		fileRoots := map[audit.Probe]string{
			"tmp_visible": root, "tmp_hidden": root, "persistent_file": filepath.Join(root, "missing"),
		}
		hiddenPath := filepath.Join(root, name(id, "tmp_hidden"))
		if err := os.WriteFile(hiddenPath, []byte("preexisting"), 0600); err != nil {
			t.Fatal(err)
		}
		var saved []Resource
		err := prepareFiles(&m, marker, fileRoots, func(current Manifest) error {
			resource := current.Resources[len(current.Resources)-1]
			if resource.Probe == "tmp_visible" {
				data, err := os.ReadFile(filepath.Join(root, name(id, resource.Probe)))
				if err != nil || !bytes.Equal(data, marker) || resource.State != audit.Matching || resource.Identity.Inode == 0 {
					t.Fatalf("journal callback did not receive the owned marker: %+v, %v", resource, err)
				}
			}
			if failSave {
				return unix.EIO
			}
			saved = append(saved, resource)
			return nil
		})
		if failSave {
			if !errors.Is(err, ErrGuest) || len(m.Resources) != 1 || len(saved) != 0 {
				t.Fatalf("preparation continued after journal failure: %+v, %v", m.Resources, err)
			}
		} else if err != nil || len(saved) != 2 || saved[1].Probe != "tmp_hidden" || saved[1].State != audit.Broken {
			t.Fatalf("journal did not record the file collision: %+v, %v", saved, err)
		}
		if data, err := os.ReadFile(hiddenPath); err != nil || string(data) != "preexisting" {
			t.Fatalf("preparation modified a preexisting marker: %q, %v", data, err)
		}
	}
}
