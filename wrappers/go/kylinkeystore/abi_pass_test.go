//go:build linux || darwin

package kylinkeystore

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// fakePass writes a `pass` stand-in backed by a temporary store. Every call
// appends its argv to argv.log so tests can prove the secret never becomes an
// argument.
func fakePass(t *testing.T) (*passStore, string) {
	t.Helper()
	dir := t.TempDir()
	store := filepath.Join(dir, "store")
	if err := os.MkdirAll(store, 0o755); err != nil {
		t.Fatalf("create store: %v", err)
	}
	if err := os.WriteFile(filepath.Join(store, ".gpg-id"), []byte("test@example.com"), 0o644); err != nil {
		t.Fatalf("write .gpg-id: %v", err)
	}
	logPath := filepath.Join(dir, "argv.log")
	script := `#!/bin/sh
store="` + store + `"
printf '%s\n' "$@" >> "` + logPath + `"
cmd="$1"
shift
case "$cmd" in
  help|--help|-h)
    exit 0
    ;;
  insert)
    name="$3"
    mkdir -p "$(dirname "$store/$name.gpg")"
    cat > "$store/$name.gpg"
    ;;
  show)
    name="$1"
    case "$name" in locked*) echo "gpg: decryption failed" >&2; exit 2;; esac
    [ -f "$store/$name.gpg" ] || { echo "Error: $name is not in the password store." >&2; exit 1; }
    cat "$store/$name.gpg"
    ;;
  rm)
    name="$2"
    [ -f "$store/$name.gpg" ] || { echo "Error: $name is not in the password store." >&2; exit 1; }
    rm -f "$store/$name.gpg"
    ;;
  *)
    exit 2
    ;;
esac
`
	bin := filepath.Join(dir, "pass")
	if err := os.WriteFile(bin, []byte(script), 0o755); err != nil {
		t.Fatalf("write fake pass: %v", err)
	}
	return &passStore{bin: bin, store: store}, logPath
}

func TestPassAvailableRequiresAWorkingStore(t *testing.T) {
	p, _ := fakePass(t)
	if !p.available() {
		t.Fatal("available = false, want true")
	}
	if (&passStore{bin: p.bin, store: filepath.Join(t.TempDir(), "missing")}).available() {
		t.Fatal("available = true without an initialised store")
	}
	if (&passStore{bin: "/nonexistent/pass", store: p.store}).available() {
		t.Fatal("available = true for a missing binary")
	}
}

func TestPassRoundTripsValues(t *testing.T) {
	p, _ := fakePass(t)
	cases := []struct{ name, value string }{
		{"app.token", "sk-1234567890"},
		{"app.unicode", "密钥-ñ-💡"},
		{"app.private_key", "line-1\nline-2\nline-3"},
		{"app.empty", ""},
	}
	for _, tc := range cases {
		if code := p.set(tc.name, tc.value); code != cOK {
			t.Fatalf("set(%s) = %d, want %d", tc.name, code, cOK)
		}
		buf := make([]byte, len(tc.value)+1)
		code, n := p.get(tc.name, buf)
		if code != cOK || string(buf[:n]) != tc.value {
			t.Fatalf("get(%s) = (%d, %q), want (%d, %q)", tc.name, code, buf[:n], cOK, tc.value)
		}
		if buf[n] != 0 {
			t.Fatalf("get(%s) did not NUL-terminate", tc.name)
		}
	}
}

func TestPassOverwritesAndDeletes(t *testing.T) {
	p, _ := fakePass(t)
	if code := p.set("app.token", "old"); code != cOK {
		t.Fatalf("first set = %d", code)
	}
	if code := p.set("app.token", "new"); code != cOK {
		t.Fatalf("second set = %d", code)
	}
	buf := make([]byte, len("new")+1)
	if code, _ := p.get("app.token", buf); code != cOK || string(buf[:len("new")]) != "new" {
		t.Fatalf("overwrite did not take effect: code=%d value=%q", code, buf[:len("new")])
	}
	if code := p.delete("app.token"); code != cOK {
		t.Fatalf("delete = %d", code)
	}
	if code := p.delete("app.token"); code != cOK {
		t.Fatalf("delete of a missing entry = %d, want %d", code, cOK)
	}
	if code, _ := p.get("app.token", buf); code != cErrNotFound {
		t.Fatalf("get after delete = %d, want %d", code, cErrNotFound)
	}
}

func TestPassMissingEntrySemantics(t *testing.T) {
	p, _ := fakePass(t)
	buf := make([]byte, 8)
	if code, _ := p.get("app.missing", buf); code != cErrNotFound {
		t.Fatalf("get = %d, want %d", code, cErrNotFound)
	}
	if code := p.exists("app.missing"); code != 0 {
		t.Fatalf("exists = %d, want 0", code)
	}
	if code := p.delete("app.missing"); code != cOK {
		t.Fatalf("delete = %d, want %d", code, cOK)
	}
}

func TestPassExistsDoesNotDecrypt(t *testing.T) {
	p, _ := fakePass(t)
	// An entry that `pass show` cannot decrypt still exists: existence is a
	// file check, never a GPG prompt.
	if err := os.WriteFile(filepath.Join(p.store, "locked.token.gpg"), []byte("cipher"), 0o600); err != nil {
		t.Fatalf("write store entry: %v", err)
	}
	if code := p.exists("locked.token"); code != 1 {
		t.Fatalf("exists = %d, want 1", code)
	}
	for _, name := range []string{"", "../escape", "/etc/passwd", "a/../../b", "a/../b"} {
		if code := p.exists(name); code != 0 {
			t.Fatalf("exists(%q) = %d, want 0", name, code)
		}
	}
}

func TestPassSecretNeverReachesArgv(t *testing.T) {
	p, logPath := fakePass(t)
	const value = "sk-super-secret-value"
	if code := p.set("app.token", value); code != cOK {
		t.Fatalf("set = %d", code)
	}
	log, err := os.ReadFile(logPath)
	if err != nil {
		t.Fatalf("read argv log: %v", err)
	}
	if strings.Contains(string(log), value) {
		t.Fatalf("argv log contains the secret: %s", log)
	}
}

func TestPassDecryptionFailureMapsToAccessDenied(t *testing.T) {
	p, _ := fakePass(t)
	buf := make([]byte, 16)
	if code, _ := p.get("locked.token", buf); code != cErrAccessDenied {
		t.Fatalf("get = %d, want %d", code, cErrAccessDenied)
	}
}

func TestPassBinaryOutputMapsToNotUTF8(t *testing.T) {
	p, _ := fakePass(t)
	if err := os.WriteFile(filepath.Join(p.store, "app.binary.gpg"), []byte{0xff, 0xfe}, 0o600); err != nil {
		t.Fatalf("write raw store entry: %v", err)
	}
	buf := make([]byte, 8)
	if code, _ := p.get("app.binary", buf); code != cErrNotUTF8 {
		t.Fatalf("get = %d, want %d", code, cErrNotUTF8)
	}
}

func TestLinuxBackendPrecedence(t *testing.T) {
	if got := chooseLinuxBackend(true, true); got != linuxBackendSecretService {
		t.Fatalf("both available = %d, want Secret Service", got)
	}
	if got := chooseLinuxBackend(false, true); got != linuxBackendPass {
		t.Fatalf("only pass available = %d, want pass", got)
	}
	if got := chooseLinuxBackend(false, false); got != linuxBackendSecretService {
		t.Fatalf("neither available = %d, want the Secret Service error path", got)
	}
	if got := selectLinuxBackend(func() bool { return false }, func() bool { return true }); got != linuxBackendPass {
		t.Fatalf("select = %d, want pass", got)
	}
}
