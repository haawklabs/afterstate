//go:build linux

package adapter

import (
	"context"
	"os"
	"path/filepath"
	"testing"
)

// create fails as it does when the client is killed; the daemon finishes it only
// once the "late" file exists.
const lateCreateCLI = `#!/bin/sh
dir=$(dirname "$0")
id=0000000000000000000000000000000000000000000000000000000000000000
case "$3 $4" in
"info --format") echo engine ;;
"create --name") exit 1 ;;
"container ls") if [ -f "$dir/late" ] && [ ! -f "$dir/removed" ]; then echo $id; fi ;;
"container inspect") cat "$dir/token" ;;
"container rm") touch "$dir/removed" ;;
"volume ls") ;;
*) exit 1 ;;
esac
`

func TestRecoverWaitsForAnUnreturnedCreate(t *testing.T) {
	root := t.TempDir()
	if err := os.WriteFile(filepath.Join(root, "docker"), []byte(lateCreateCLI), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", root+":"+os.Getenv("PATH"))
	d, err := NewDocker(context.Background(), "unix:///synthetic.sock", filepath.Join(root, "private"))
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = d.Close() }()
	if err := os.WriteFile(filepath.Join(root, "token"), []byte(d.journal.Token), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := d.create(context.Background(), "source", false); err == nil {
		t.Fatal("create succeeded")
	}
	if err := d.Recover(context.Background()); err == nil || d.journal.Phase == "cleaned" {
		t.Fatal("empty inventory reported as cleaned")
	}
	if err := os.WriteFile(filepath.Join(root, "late"), nil, 0600); err != nil {
		t.Fatal(err)
	}
	if err := d.Recover(context.Background()); err != nil || d.journal.Phase != "cleaned" {
		t.Fatal("late allocation not recovered:", err)
	}
	if _, err := os.Stat(filepath.Join(root, "removed")); err != nil {
		t.Fatal("late allocation not removed")
	}
}

// The volume create is the one that never returned, and its first removal fails.
const lateVolumeCLI = `#!/bin/sh
dir=$(dirname "$0")
case "$3 $4" in
"info --format") echo engine ;;
"container ls") ;;
"volume ls") if [ ! -f "$dir/removed" ]; then echo "afterstate-$(cat "$dir/token")"; fi ;;
"volume inspect") cat "$dir/token" ;;
"volume rm") if [ -f "$dir/busy" ]; then rm "$dir/busy"; exit 1; fi; touch "$dir/removed" ;;
*) exit 1 ;;
esac
`

func TestRecoverRetriesALateVolume(t *testing.T) {
	root := t.TempDir()
	for name, data := range map[string]string{"docker": lateVolumeCLI, "busy": ""} {
		if err := os.WriteFile(filepath.Join(root, name), []byte(data), 0700); err != nil {
			t.Fatal(err)
		}
	}
	t.Setenv("PATH", root+":"+os.Getenv("PATH"))
	d, err := NewDocker(context.Background(), "unix:///synthetic.sock", filepath.Join(root, "private"))
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = d.Close() }()
	if err := os.WriteFile(filepath.Join(root, "token"), []byte(d.journal.Token), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := d.create(context.Background(), "source", true); err == nil {
		t.Fatal("create succeeded")
	}
	if err := d.Recover(context.Background()); err == nil {
		t.Fatal("failed removal reported as cleaned")
	}
	if err := d.Recover(context.Background()); err != nil || d.journal.Phase != "cleaned" {
		t.Fatal("late volume not removed on retry:", err)
	}
}
