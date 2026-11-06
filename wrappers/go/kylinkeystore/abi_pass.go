//go:build linux || darwin

package kylinkeystore

import (
	"bytes"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"unicode/utf8"
)

// `pass` (the standard Unix password-store) is the Linux fallback used when no
// Secret Service is reachable. Values travel only through stdin/stdout, never
// argv or the environment.
const passBinary = "pass"

// Backend identifiers for the Linux selection.
const (
	linuxBackendSecretService = iota
	linuxBackendPass
)

type passStore struct {
	bin   string
	store string
}

func newPassStore() *passStore {
	return &passStore{bin: passBinary, store: passStoreDir()}
}

// passStoreDir mirrors `pass`'s own lookup: PASSWORD_STORE_DIR, else
// ~/.password-store. These are paths, never secret values.
func passStoreDir() string {
	if dir := os.Getenv("PASSWORD_STORE_DIR"); dir != "" {
		return dir
	}
	if home, err := os.UserHomeDir(); err == nil {
		return filepath.Join(home, ".password-store")
	}
	return ""
}

// available reports whether the CLI runs and the store is initialised.
// `--help` is used instead of `pass ls` because the latter shells out to
// `tree`, which minimal servers often lack; `.gpg-id` marks an initialised
// store.
func (p *passStore) available() bool {
	if p.bin == "" || p.store == "" {
		return false
	}
	if _, err := exec.LookPath(p.bin); err != nil {
		return false
	}
	cmd := exec.Command(p.bin, "--help")
	cmd.Stdout = io.Discard
	cmd.Stderr = io.Discard
	if err := cmd.Run(); err != nil {
		return false
	}
	if _, err := os.Stat(filepath.Join(p.store, ".gpg-id")); err != nil {
		return false
	}
	return true
}

// availablePass is the probe used by the Linux backend selection.
func availablePass() bool { return newPassStore().available() }

// chooseLinuxBackend keeps the precedence explicit: Secret Service first,
// `pass` only when no Secret Service is reachable. Neither keeps the Secret
// Service path so calls still fail with backend_unavailable.
func chooseLinuxBackend(secretServiceOK, passOK bool) int {
	if secretServiceOK {
		return linuxBackendSecretService
	}
	if passOK {
		return linuxBackendPass
	}
	return linuxBackendSecretService
}

// selectLinuxBackend is the injectable form used by tests.
func selectLinuxBackend(secretServiceOK func() bool, passOK func() bool) int {
	if secretServiceOK() {
		return linuxBackendSecretService
	}
	return chooseLinuxBackend(false, passOK())
}

// run executes the CLI. It returns stdout, the exit code (0 on success) and a
// non-nil error only when the process could not be started at all.
func (p *passStore) run(stdin string, withStdin bool, args ...string) ([]byte, int, error) {
	cmd := exec.Command(p.bin, args...)
	if withStdin {
		cmd.Stdin = strings.NewReader(stdin)
	}
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	err := cmd.Run()
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			return stdout.Bytes(), exitErr.ExitCode(), nil
		}
		return nil, 0, fmt.Errorf("pass: %w", err)
	}
	return stdout.Bytes(), 0, nil
}

func (p *passStore) set(name, value string) int {
	_, code, err := p.run(value, true, "insert", "-m", "-f", name)
	if err != nil {
		return cErrBackendUnavailable
	}
	if code == 0 {
		return cOK
	}
	return passExitCode(code)
}

func (p *passStore) get(name string, buf []byte) (int, int) {
	out, code, err := p.run("", false, "show", name)
	if err != nil {
		return cErrBackendUnavailable, 0
	}
	switch code {
	case 0:
		if !utf8.Valid(out) {
			return cErrNotUTF8, 0
		}
		return writeValue(buf, string(out))
	case 1:
		return cErrNotFound, 0
	default:
		return passExitCode(code), 0
	}
}

func (p *passStore) delete(name string) int {
	_, code, err := p.run("", false, "rm", "-f", name)
	if err != nil {
		return cErrBackendUnavailable
	}
	if code == 0 || code == 1 { // a missing entry is not an error
		return cOK
	}
	return passExitCode(code)
}

// exists checks the entry file directly instead of decrypting it, matching the
// Rust backend and avoiding a GPG prompt on a headless host. `pass` stores
// every non-directory entry as `<store>/<name>.gpg`.
func (p *passStore) exists(name string) int {
	relative, ok := passEntryPath(name)
	if !ok || p.store == "" {
		return 0
	}
	if info, err := os.Stat(filepath.Join(p.store, relative)); err == nil && info.Mode().IsRegular() {
		return 1
	}
	return 0
}

// passEntryPath rejects absolute names and `..` components the same way
// `pass`'s check_sneaky_paths does, so a name can never probe outside the store.
func passEntryPath(name string) (string, bool) {
	if name == "" || filepath.IsAbs(name) {
		return "", false
	}
	// Split the raw name: cleaning it first would fold an embedded `..`
	// (`a/../b` -> `b`) and diverge from the Rust backend, which rejects any
	// parent component.
	for _, part := range strings.Split(name, string(filepath.Separator)) {
		if part == ".." {
			return "", false
		}
	}
	return name + ".gpg", true
}

// passExitCode maps the CLI's exit codes: 2 is a GPG/decryption failure, which
// is an access problem rather than a missing backend.
func passExitCode(code int) int {
	if code == 2 {
		return cErrAccessDenied
	}
	return cErrBackendUnavailable
}
