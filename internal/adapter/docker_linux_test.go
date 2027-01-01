// SPDX-FileCopyrightText: 2026 The Afterstate authors
// SPDX-License-Identifier: Apache-2.0

//go:build linux

package adapter

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/haawklabs/afterstate/audit"
)

func TestLocalEndpoint(t *testing.T) {
	for _, endpoint := range []string{"ssh://host", "tcp://127.0.0.1:2375", "unix://host/socket", "unix:///tmp/../socket", "unix:///socket?x=y", "unix:///socket#fragment", "/var/run/docker.sock"} {
		if localEndpoint(endpoint) {
			t.Fatal("nonlocal endpoint accepted")
		}
	}
	if !localEndpoint("unix:///var/run/docker.sock") {
		t.Fatal("local endpoint rejected")
	}
}

func TestGuestObservationsRejectAmbiguousJSON(t *testing.T) {
	for _, input := range []string{
		`[{"probe":"tmp_visible","state":"matching","state":"absent"}]`,
		`[{"probe":"tmp_visible","state":"absent","extra":true}]`,
		`[{"probe":"tmp_visible"}]`,
		`[{"probe":"tmp_visible","state":null}]`,
		`null`,
		`[] []`,
	} {
		if _, err := decodeGuestObservations([]byte(input)); err == nil {
			t.Fatal("ambiguous observation accepted")
		}
	}
	got, err := decodeGuestObservations([]byte(`[{"probe":"tmp_visible","state":"absent"}]`))
	if err != nil || len(got) != 1 || got[0].State != "absent" {
		t.Fatal("valid observation rejected")
	}
}

const syntheticDockerCLI = `#!/usr/bin/env python3
import json,os,pathlib,sys
p=pathlib.Path(__file__).parent/'state.json'
s=json.loads(p.read_text()) if p.exists() else {'owner':'','containers':[],'observations':0,'calls':[],'volume':'','volume_owner':''}
a=sys.argv[1:]
assert a[0]=='--host' and a[1]=='unix:///synthetic.sock'
a=a[2:]
output=''
scenario=os.environ.get('AFTERSTATE_DOCKER_TEST_SCENARIO','malformed')
s['calls'].append(a)
status=0
stage=a[-1] if a[0]=='exec' else a[0]
if a[:2]==['volume','create']: stage='volume-create'
if a[:2]==['container','rm']: stage='container-remove'
if scenario==stage:
 p.write_text(json.dumps(s))
 raise SystemExit(9)
if a[0]=='info': output='different-engine' if scenario=='new-engine' else 'synthetic-engine'
elif a[0]=='create':
 s['owner']=a[a.index('--label')+1].split('=',1)[1]
 output=('2' if 'io.afterstate.role=destination' in a else '1')*64
 s['containers'].append(output)
 if scenario=='lost-create': status=9
elif a[:2]==['container','inspect']: output='foreign' if scenario=='foreign' else s['owner']
elif a[:2]==['container','ls']:
 output='\n'.join(s['containers'])
 if scenario=='too-many': output='\n'.join(['1'*64]*17)
 if scenario=='short-id': output='1'*12
elif a[:2]==['container','rm']: s['containers'].remove(a[-1])
elif a[:2]==['volume','create']: s['volume']=a[-1];s['volume_owner']=a[a.index('--label')+1].split('=',1)[1];output=a[-1]
elif a[:2]==['volume','inspect']: output=s['volume_owner'] if a[-1]==s['volume'] else ''
elif a[:2]==['volume','ls']: output=s['volume']
elif a[:2]==['volume','rm']: s['volume']=''
elif a[0]=='stop':
 assert a[-1]=='1'*64 and '2'*64 in s['containers']
elif a[0] in ('start','cp','pause','unpause'): pass
elif a[0]=='exec':
 if a[-1]=='guest-prepare': output='{}'
 elif a[-1]=='guest-observe':
  s['observations']+=1
  output='[{"probe":"tmp_visible","state":"matching"}]' if s['observations']==1 else '[{"probe":"tmp_visible","state":"matching","state":"absent"}]'
  if scenario in ('resume','container-remove'): output='[{"probe":"tmp_visible","state":"matching"}]'
  if scenario in ('visible','files') and s['observations']==2: output='[{"probe":"tmp_visible","state":"absent"}]'
 elif a[-1]=='guest-observe-recreated':
  assert a[1]=='2'*64
  output='[{"probe":"tmp_visible","state":"absent"}]'
 elif a[-1] in ('guest-reset-visible','guest-reset-files'): pass
 elif 'mkdir' not in a: raise SystemExit(9)
else: raise SystemExit(9)
p.write_text(json.dumps(s))
print(output)
raise SystemExit(status)
`

func TestDockerRejectsAmbiguousObservationAndCleansUp(t *testing.T) {
	root := t.TempDir()
	if err := os.WriteFile(filepath.Join(root, "docker"), []byte(syntheticDockerCLI), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", root+":"+os.Getenv("PATH"))
	t.Setenv("AFTERSTATE_DOCKER_TEST_SCENARIO", "malformed")
	c := RunConfig{Endpoint: "unix:///synthetic.sock", Workdir: filepath.Join(root, "private"), Binary: "/synthetic-binary", Mode: "noop", Contract: audit.Contract{Version: audit.Version, Operation: audit.Reset, Rules: []audit.Rule{{Probe: "tmp_visible", Expectation: audit.Remove}}}}
	r, err := RunDocker(context.Background(), c)
	if err == nil || r.Counts.Pass != 0 {
		t.Fatal("ambiguous state produced a successful result")
	}
	raw, readErr := os.ReadFile(filepath.Join(root, "state.json"))
	var state struct {
		Containers []string
	}
	if readErr != nil || json.Unmarshal(raw, &state) != nil || len(state.Containers) != 0 {
		t.Fatal("owned allocation survived rejected observation")
	}
}

func TestDockerLifecycleAndRecovery(t *testing.T) {
	for _, tc := range []struct {
		scenario, mode string
		operation      audit.Operation
		expectation    audit.Expectation
		transition     []string
	}{
		{"visible", "visible", audit.Reset, audit.Remove, []string{"guest-reset-visible"}},
		{"files", "files", audit.Reset, audit.Remove, []string{"guest-reset-files"}},
		{"resume", "resume", audit.Resume, audit.Retain, []string{"pause", "unpause"}},
		{"recreate", "recreate", audit.Recreate, audit.Remove, []string{"stop", "guest-observe-recreated"}},
		{"lost-create", "noop", audit.Reset, audit.Remove, nil},
		{"foreign", "noop", audit.Reset, audit.Remove, nil},
	} {
		t.Run(tc.scenario, func(t *testing.T) {
			root := t.TempDir()
			if err := os.WriteFile(filepath.Join(root, "docker"), []byte(syntheticDockerCLI), 0700); err != nil {
				t.Fatal(err)
			}
			t.Setenv("PATH", root+":"+os.Getenv("PATH"))
			t.Setenv("AFTERSTATE_DOCKER_TEST_SCENARIO", tc.scenario)
			c := RunConfig{
				Endpoint: "unix:///synthetic.sock", Workdir: filepath.Join(root, "private"),
				Binary: "/synthetic-binary", Mode: tc.mode, Persistent: tc.scenario == "resume",
				Contract: audit.Contract{Version: audit.Version, Operation: tc.operation,
					Rules: []audit.Rule{{Probe: "tmp_visible", Expectation: tc.expectation}}},
			}
			report, err := RunDocker(t.Context(), c)
			if tc.transition != nil {
				if err != nil || report.ExitCode != 0 || report.Counts.Pass != 1 || report.Execution != "complete" {
					t.Fatalf("unexpected lifecycle result: %+v, %v", report, err)
				}
			} else if !errors.Is(err, ErrCommand) || report.Counts.Pass != 0 {
				t.Fatalf("allocation failure yielded %+v, %v", report, err)
			}

			raw, err := os.ReadFile(filepath.Join(root, "state.json"))
			if err != nil {
				t.Fatal(err)
			}
			var state struct {
				Containers []string
				Volume     string
				Calls      [][]string
			}
			if err := json.Unmarshal(raw, &state); err != nil {
				t.Fatal(err)
			}
			store, err := OpenStore(c.Workdir)
			if err != nil {
				t.Fatal(err)
			}
			defer func() { _ = store.Close() }()
			journal, err := store.Read()
			if err != nil {
				t.Fatal(err)
			}
			var transitions []string
			var removals []string
			for _, args := range state.Calls {
				switch {
				case args[0] == "pause" || args[0] == "unpause" || args[0] == "stop":
					transitions = append(transitions, args[0])
				case strings.HasPrefix(args[len(args)-1], "guest-reset-") || args[len(args)-1] == "guest-observe-recreated":
					transitions = append(transitions, args[len(args)-1])
				case len(args) >= 2 && args[1] == "rm":
					removals = append(removals, strings.Join(args, " "))
				}
			}
			if !slices.Equal(transitions, tc.transition) {
				t.Fatalf("transition calls = %v, want %v", transitions, tc.transition)
			}
			if tc.scenario == "foreign" {
				if len(state.Containers) == 0 || len(removals) != 0 || journal.Phase == "cleaned" {
					t.Fatal("recovery removed or marked a foreign allocation cleaned")
				}
				return
			}
			wantRemovals := []string{"container rm -f " + strings.Repeat("1", 64)}
			if tc.scenario == "recreate" {
				wantRemovals = append(wantRemovals, "container rm -f "+strings.Repeat("2", 64))
			}
			if c.Persistent {
				wantRemovals = append(wantRemovals, "volume rm afterstate-"+journal.Token)
			}
			if len(state.Containers) != 0 || state.Volume != "" || journal.Phase != "cleaned" || !slices.Equal(removals, wantRemovals) {
				t.Fatalf("cleanup incomplete: containers=%v volume=%q phase=%s removals=%v", state.Containers, state.Volume, journal.Phase, removals)
			}
			if tc.scenario == "lost-create" && len(journal.Containers) != 0 {
				t.Fatal("test did not exercise discovery without a recorded container ID")
			}
		})
	}
}

func TestDockerRejectsCorruptOwnershipTokenBeforeAllocation(t *testing.T) {
	root := t.TempDir()
	if err := os.WriteFile(filepath.Join(root, "docker"), []byte(syntheticDockerCLI), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", root+":"+os.Getenv("PATH"))
	workdir := filepath.Join(root, "private")
	store, err := OpenStore(workdir)
	if err != nil {
		t.Fatal(err)
	}
	const endpoint = "unix:///synthetic.sock"
	err = store.Write(Journal{
		Version: "afterstate/journal/v1", Endpoint: endpoint, Engine: "synthetic-engine",
		Token: strings.Repeat("z", 32), Phase: "intent", Containers: []string{}, Volumes: []string{},
	})
	closeErr := store.Close()
	if err != nil || closeErr != nil {
		t.Fatalf("could not seed corrupt journal: %v, %v", err, closeErr)
	}
	_, err = RunDocker(t.Context(), RunConfig{
		Endpoint: endpoint, Workdir: workdir, Mode: "noop", Binary: "/synthetic-binary",
		Contract: audit.Contract{Version: audit.Version, Operation: audit.Reset,
			Rules: []audit.Rule{{Probe: "tmp_visible", Expectation: audit.Remove}}},
	})
	if !errors.Is(err, ErrJournal) {
		t.Fatalf("corrupt ownership returned %v, want ErrJournal", err)
	}
	raw, err := os.ReadFile(filepath.Join(root, "state.json"))
	if err != nil {
		t.Fatal(err)
	}
	var state struct{ Calls [][]string }
	if err := json.Unmarshal(raw, &state); err != nil {
		t.Fatal(err)
	}
	if len(state.Calls) != 1 || state.Calls[0][0] != "info" {
		t.Fatalf("corrupt ownership triggered Docker operations: %v", state.Calls)
	}
}

func TestDockerFailureRetainsOnlyUnresolvedRecovery(t *testing.T) {
	for _, stage := range []string{"volume-create", "start", "/afterstate", "cp", "guest-prepare", "unpause", "container-remove"} {
		t.Run(stage, func(t *testing.T) {
			root := t.TempDir()
			if err := os.WriteFile(filepath.Join(root, "docker"), []byte(syntheticDockerCLI), 0700); err != nil {
				t.Fatal(err)
			}
			t.Setenv("PATH", root+":"+os.Getenv("PATH"))
			t.Setenv("AFTERSTATE_DOCKER_TEST_SCENARIO", stage)
			c := RunConfig{
				Endpoint: "unix:///synthetic.sock", Workdir: filepath.Join(root, "private"),
				Binary: "/synthetic-binary", Mode: "resume", Persistent: true,
				Contract: audit.Contract{Version: audit.Version, Operation: audit.Resume,
					Rules: []audit.Rule{{Probe: "tmp_visible", Expectation: audit.Retain}}},
			}
			report, err := RunDocker(t.Context(), c)
			if !errors.Is(err, ErrCommand) {
				t.Fatalf("failed %s yielded %+v, %v", stage, report, err)
			}
			if stage == "container-remove" {
				if report.ExitCode != 2 || report.Execution != "error" {
					t.Fatalf("removal failure did not invalidate completed observations: %+v", report)
				}
			} else if report.Counts.Pass != 0 {
				t.Fatalf("failed %s yielded %+v, %v", stage, report, err)
			}
			raw, err := os.ReadFile(filepath.Join(root, "state.json"))
			if err != nil {
				t.Fatal(err)
			}
			var state struct {
				Containers []string
				Volume     string
			}
			if err := json.Unmarshal(raw, &state); err != nil {
				t.Fatal(err)
			}
			if stage == "container-remove" {
				if len(state.Containers) != 1 || state.Volume == "" {
					t.Fatal("cleanup failure did not leave the owned resources for recovery")
				}
				t.Setenv("AFTERSTATE_DOCKER_TEST_SCENARIO", "resume")
			} else if len(state.Containers) != 0 || state.Volume != "" {
				t.Fatal("failed run left disposable resources")
			}
			d, err := NewDocker(t.Context(), c.Endpoint, c.Workdir)
			if err != nil {
				t.Fatal(err)
			}
			defer func() { _ = d.Close() }()
			if stage == "container-remove" {
				if d.journal.Phase == "cleaned" {
					t.Fatal("failed removal recorded as cleaned")
				}
				if err := d.Recover(t.Context()); err != nil {
					t.Fatal(err)
				}
			}
			want := "cleaned"
			if stage == "volume-create" {
				// The create never returned and no volume was sighted.
				want = "allocating-source"
				if err := d.Recover(t.Context()); err == nil {
					t.Fatal("unreturned create recorded as cleaned")
				}
			}
			journal, err := d.store.Read()
			if err != nil || journal.Phase != want {
				t.Fatalf("cleanup was not persisted: %s, %v", journal.Phase, err)
			}
		})
	}
}

func TestDockerRecoveryRejectsChangedEngineAndAmbiguousDiscovery(t *testing.T) {
	root := t.TempDir()
	if err := os.WriteFile(filepath.Join(root, "docker"), []byte(syntheticDockerCLI), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", root+":"+os.Getenv("PATH"))
	t.Setenv("AFTERSTATE_DOCKER_TEST_SCENARIO", "resume")
	work := filepath.Join(root, "private")
	ctx := t.Context()
	d, err := NewDocker(ctx, "unix:///synthetic.sock", work)
	if err != nil {
		t.Fatal(err)
	}
	if err := d.Close(); err != nil {
		t.Fatal(err)
	}
	t.Setenv("AFTERSTATE_DOCKER_TEST_SCENARIO", "new-engine")
	if changed, err := NewDocker(ctx, d.Endpoint, work); !errors.Is(err, ErrJournal) {
		if changed != nil {
			_ = changed.Close()
		}
		t.Fatalf("changed engine returned %v", err)
	}
	t.Setenv("AFTERSTATE_DOCKER_TEST_SCENARIO", "resume")
	d, err = NewDocker(ctx, d.Endpoint, work)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = d.Close() }()
	for _, scenario := range []string{"too-many", "short-id"} {
		t.Setenv("AFTERSTATE_DOCKER_TEST_SCENARIO", scenario)
		if err := d.Recover(ctx); !errors.Is(err, ErrCommand) {
			t.Fatalf("%s discovery returned %v", scenario, err)
		}
	}
	raw, err := os.ReadFile(filepath.Join(root, "state.json"))
	if err != nil {
		t.Fatal(err)
	}
	var state struct{ Calls [][]string }
	if err := json.Unmarshal(raw, &state); err != nil {
		t.Fatal(err)
	}
	want := [][]string{{"info", "--format", "{{.ID}}"}, {"info", "--format", "{{.ID}}"}, {"info", "--format", "{{.ID}}"}}
	discover := []string{"container", "ls", "-aq", "--no-trunc", "--filter", "label=io.afterstate.owner=" + d.journal.Token}
	want = append(want, discover, discover)
	if !slices.EqualFunc(state.Calls, want, slices.Equal[[]string]) {
		t.Fatalf("invalid recovery input triggered unexpected engine operations: %v", state.Calls)
	}
	journal, err := d.store.Read()
	if err != nil || journal.Phase != "intent" {
		t.Fatalf("invalid recovery changed the durable phase: %s, %v", journal.Phase, err)
	}
}
