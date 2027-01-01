// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

//go:build linux && (amd64 || arm64)

package probe

import (
	"bytes"
	"encoding/json"
	"errors"
	"github.com/haawklabs/afterstate/audit"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strconv"
	"syscall"
	"unsafe"

	"golang.org/x/sys/unix"
	"strings"
	"testing"
	"time"
)

func TestSocketIndependentOfRecordedProcess(t *testing.T) {
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = listener.Close() }()
	marker := bytes.Repeat([]byte{9}, 32)
	id := strings.Repeat("c", 32)
	done := make(chan struct{})
	go func() {
		defer close(done)
		c, err := listener.Accept()
		if err != nil {
			return
		}
		defer func() { _ = c.Close() }()
		if c.SetDeadline(time.Now().Add(time.Second)) != nil {
			return
		}
		b := make([]byte, 33)
		if _, err := io.ReadFull(c, b); err == nil && string(b) == id+"\n" {
			_, _ = c.Write(marker)
		}
	}()
	m := Manifest{ID: id, Hash: hash(marker), Helper: Helper{PID: 0, Start: "0", Port: listener.Addr().(*net.TCPAddr).Port}}
	m.PIDNS = "different-pid-namespace"
	m.NetNS, err = os.Readlink("/proc/self/ns/net")
	if err != nil {
		t.Fatal(err)
	}
	m.Resources = []Resource{{Probe: "helper_socket", State: audit.Matching}}
	observations := Inspect(m, true)
	if state := observations[0].State; state != audit.Matching {
		t.Fatalf("surviving service reported %s", state)
	}
	<-done
}

func TestNamespaceReplacementDoesNotProveRemoval(t *testing.T) {
	for _, p := range []audit.Probe{"sysv_shm", "posix_mqueue", "unlinked_fd", "helper_socket"} {
		for _, recreated := range []bool{false, true} {
			m := Manifest{ID: strings.Repeat("c", 32), IPC: "different-ipc", PIDNS: "different-pid", NetNS: "different-net", Resources: []Resource{{Probe: p, State: audit.Matching}}}
			want := audit.Replaced
			if recreated {
				want = audit.Absent
			}
			got := Inspect(m, recreated)
			if len(got) != 1 || got[0].State != want {
				t.Fatalf("probe=%s recreated=%v: got %v, want %s", p, recreated, got, want)
			}
		}
	}
}

func TestHoldGuestProcess(t *testing.T) {
	root := os.Getenv("AFTERSTATE_TEST_GUEST_ROOT")
	if root == "" {
		return
	}
	if err := hold(root, os.Stdin); err != nil {
		t.Fatal(err)
	}
}

func TestGuestLifecycle(t *testing.T) {
	t.Run("helper-unavailable", func(t *testing.T) { testGuestLifecycle(t, false) })
	t.Run("real-helper", func(t *testing.T) {
		listener, err := net.Listen("tcp", "127.0.0.1:0")
		if errors.Is(err, unix.EPERM) || errors.Is(err, unix.EACCES) {
			t.Skipf("loopback socket unavailable: %v", err)
		}
		if err != nil {
			t.Fatal(err)
		}
		if err := listener.Close(); err != nil {
			t.Fatal(err)
		}
		testGuestLifecycle(t, true)
	})
}

func testGuestLifecycle(t *testing.T, withHelper bool) {
	root := t.TempDir()
	id, err := ID()
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "owner"), []byte(id), 0600); err != nil {
		t.Fatal(err)
	}
	fileRoots := map[audit.Probe]string{
		"tmp_visible": root, "tmp_hidden": root, "persistent_file": root, "shm_file": root,
		"cache_visible": filepath.Join(root, "cache"),
	}
	m, err := prepare(root, id, fileRoots, func(id string, marker []byte) (Helper, error) {
		if !withHelper {
			return Helper{}, unix.ENOTSUP
		}
		input, err := json.Marshal(holdInput{ID: id, Marker: marker})
		if err != nil {
			return Helper{}, err
		}
		cmd := exec.Command(os.Args[0], "-test.run=^TestHoldGuestProcess$")
		cmd.Env = append(os.Environ(), "AFTERSTATE_TEST_GUEST_ROOT="+root)
		cmd.Stdin = bytes.NewReader(input)
		cmd.Stdout = os.Stderr
		cmd.Stderr = os.Stderr
		if err := cmd.Start(); err != nil {
			return Helper{}, err
		}
		t.Cleanup(func() {
			_ = cmd.Process.Kill()
			_ = cmd.Wait()
		})
		return waitHelper(root, cmd.Process.Pid)
	})
	if m.Shmid >= 0 {
		t.Cleanup(func() {
			if _, err := unix.SysvShmCtl(m.Shmid, unix.IPC_RMID, nil); err != nil {
				t.Errorf("remove test segment: %v", err)
			}
		})
	}
	if slices.ContainsFunc(m.Resources, func(r Resource) bool { return r.Probe == "posix_mqueue" && r.Identity.Inode != 0 }) {
		t.Cleanup(func() {
			queue, err := unix.BytePtrFromString("afterstate-" + id)
			if err != nil {
				t.Fatal(err)
			}
			if _, _, err := unix.Syscall(unix.SYS_MQ_UNLINK, uintptr(unsafe.Pointer(queue)), 0, 0); err != 0 {
				t.Errorf("remove test queue: %v", err)
			}
		})
	}
	if err != nil {
		t.Fatal(err)
	}
	var birth unix.Statx_t
	if err := unix.Statx(unix.AT_FDCWD, root, 0, unix.STATX_BTIME, &birth); err != nil || birth.Mask&unix.STATX_BTIME == 0 {
		t.Skip("filesystem does not report birth time")
	}
	saved, err := load(root)
	if err != nil || !slices.Equal(saved.Resources, m.Resources) || saved.Helper != m.Helper || saved.Hash != m.Hash {
		t.Fatalf("saved manifest differs: %v", err)
	}
	assertStates := func(absent ...audit.Probe) {
		t.Helper()
		got := inspect(saved, false, fileRoots)
		if len(got) != len(m.Resources) {
			t.Fatalf("observation count = %d, want %d", len(got), len(m.Resources))
		}
		for i, r := range m.Resources {
			want := audit.Matching
			if !withHelper && (r.Probe == "unlinked_fd" || r.Probe == "helper_socket") {
				want = audit.Unavailable
			} else if slices.Contains(absent, r.Probe) {
				want = audit.Absent
			} else if (r.Probe == "sysv_shm" || r.Probe == "posix_mqueue") && (r.State == audit.Denied || r.State == audit.Unavailable) {
				want = r.State
			}
			if got[i] != (audit.Observation{Probe: r.Probe, State: want}) {
				t.Errorf("observation = %+v, want %s for %s", got[i], want, r.Probe)
			}
		}
	}
	assertStates()
	if _, err := os.Stat(filepath.Join(root, "unlinked-payload")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("helper payload still linked: %v", err)
	}
	if err := fixtureReset(root, saved, fileRoots, false, withHelper); err != nil {
		t.Fatal(err)
	}
	assertStates("tmp_visible", "cache_visible", "unlinked_fd", "helper_socket")
	// The second reset receives a fresh selection of resources, as a new fixture would.
	saved.Resources = slices.DeleteFunc(slices.Clone(saved.Resources), func(r Resource) bool {
		return r.Probe == "tmp_visible" || r.Probe == "cache_visible"
	})
	if err := fixtureReset(root, saved, fileRoots, true, false); err != nil {
		t.Fatal(err)
	}
	for _, p := range []audit.Probe{"tmp_hidden", "shm_file", "persistent_file"} {
		_, err := os.Stat(filepath.Join(root, name(id, p)))
		if (p == "tmp_hidden" && !errors.Is(err, os.ErrNotExist)) || (p != "tmp_hidden" && err != nil) {
			t.Errorf("%s after reset: %v", p, err)
		}
	}
}

func TestGuestRejectsUnownedOrInvalidFiles(t *testing.T) {
	root := t.TempDir()
	id := strings.Repeat("b", 32)
	if _, err := prepare(root, id, nil, nil); !errors.Is(err, ErrGuest) {
		t.Fatalf("missing owner returned %v", err)
	}
	if _, err := load(root); !errors.Is(err, ErrGuest) {
		t.Fatalf("missing manifest returned %v", err)
	}
	if err := os.WriteFile(filepath.Join(root, "owner"), []byte(id), 0600); err != nil {
		t.Fatal(err)
	}
	for _, payload := range []string{"{", `{"id":"foreign"}`, `{"id":"` + id + `"}`} {
		if err := os.WriteFile(filepath.Join(root, "manifest.json"), []byte(payload), 0600); err != nil {
			t.Fatal(err)
		}
		if _, err := load(root); !errors.Is(err, ErrGuest) {
			t.Fatalf("invalid manifest %q returned %v", payload, err)
		}
	}
	path := filepath.Join(root, name(id, "tmp_visible"))
	if err := os.WriteFile(path, []byte("replacement"), 0600); err != nil {
		t.Fatal(err)
	}
	m := Manifest{ID: id, Resources: []Resource{{Probe: "tmp_visible", State: audit.Matching}}}
	if err := fixtureReset(root, m, map[audit.Probe]string{"tmp_visible": root}, false, false); !errors.Is(err, ErrGuest) {
		t.Fatalf("reset of replacement returned %v", err)
	}
	if data, err := os.ReadFile(path); err != nil || string(data) != "replacement" {
		t.Fatalf("reset modified replacement: %q, %v", data, err)
	}
}

func TestFixtureResetSignalsOnlyRecordedHelper(t *testing.T) {
	root := t.TempDir()
	id := strings.Repeat("a", 32)
	if err := os.WriteFile(filepath.Join(root, "owner"), []byte(id), 0600); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command("sleep", "60")
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if cmd.ProcessState == nil {
			_ = cmd.Process.Kill()
			_ = cmd.Wait()
		}
	})
	dir, err := os.Open(filepath.Join("/proc", strconv.Itoa(cmd.Process.Pid)))
	if err != nil {
		t.Fatal(err)
	}
	start, _, err := processIdentity(dir)
	_ = dir.Close()
	if err != nil {
		t.Fatal(err)
	}
	m := Manifest{ID: id, Helper: Helper{PID: cmd.Process.Pid, Start: start + "0"}}
	if err := fixtureReset(root, m, nil, false, true); !errors.Is(err, unix.ESTALE) {
		t.Fatalf("stale helper reset returned %v", err)
	}
	time.Sleep(100 * time.Millisecond)
	var alive unix.WaitStatus
	if pid, err := unix.Wait4(cmd.Process.Pid, &alive, unix.WNOHANG, nil); err != nil || pid != 0 {
		t.Fatalf("stale helper reset ended the process: %v, %v", pid, err)
	}
	m.Helper.Start = start
	if err := fixtureReset(root, m, nil, false, true); err != nil {
		t.Fatal(err)
	}
	var exit *exec.ExitError
	if err := cmd.Wait(); !errors.As(err, &exit) {
		t.Fatalf("helper did not exit by signal: %v", err)
	}
	status, ok := exit.Sys().(syscall.WaitStatus)
	if !ok || status.Signal() != syscall.SIGKILL {
		t.Fatalf("unexpected helper wait status: %v", exit)
	}
}

func TestReadHelperRejectsStaleProcessMetadata(t *testing.T) {
	root := t.TempDir()
	const metadata = `{"pid":123,"start":"45","fd":6,"port":7890}`
	if err := os.WriteFile(filepath.Join(root, "helper.json"), []byte(metadata), 0600); err != nil {
		t.Fatal(err)
	}
	if h, err := readHelper(root, 124); !errors.Is(err, ErrGuest) || h != (Helper{}) {
		t.Fatalf("stale metadata accepted: %+v, %v", h, err)
	}
	if h, err := readHelper(root, 123); err != nil || h.PID != 123 || h.Port != 7890 {
		t.Fatalf("matching helper metadata rejected: %+v, %v", h, err)
	}
}
