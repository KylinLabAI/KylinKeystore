//go:build darwin

package kylinkeystore

import (
	"bytes"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"strings"
	"unicode/utf8"
)

const (
	// securityCLI is the macOS keychain tool. Driving it keeps this backend
	// free of cgo and of the libkylinkeystore.dylib, so a CGO_ENABLED=0 build
	// still reaches the login keychain.
	securityCLI = "/usr/bin/security"
	// securityItemNotFound is the exit status `security` reports for
	// errSecItemNotFound.
	securityItemNotFound = 44
)

// darwinPureABI stores secrets in the login keychain through the `security`
// CLI, using the same generic-password item shape as the Rust core: service
// `kylinkeystore`, account `name`.
type darwinPureABI struct{}

func loadPureGoABI() (abi, error) {
	if _, err := os.Stat(securityCLI); err != nil {
		return nil, fmt.Errorf("pure-Go keychain backend: %w", err)
	}
	return &darwinPureABI{}, nil
}

func (a *darwinPureABI) set(name, value string) int {
	return securityCode(a.run("add-generic-password", "-U", "-a", name, "-s", pureGoService, "-w", value))
}

func (a *darwinPureABI) get(name string, buf []byte) (int, int) {
	// `security -w` prints non-ASCII values as hex and appends a newline of its
	// own, so it cannot round-trip arbitrary text. `-g` writes the value as a
	// C-escaped string on stderr, which is lossless.
	stderr, err := a.query("find-generic-password", "-a", name, "-s", pureGoService, "-g")
	if err != nil {
		return securityCode(err), 0
	}
	value, ok := securityPassword(stderr)
	if !ok {
		return cErrOther, 0
	}
	if !utf8.ValidString(value) {
		return cErrNotUTF8, 0
	}
	return writeValue(buf, value)
}

func (a *darwinPureABI) delete(name string) int {
	code := securityCode(a.run("delete-generic-password", "-a", name, "-s", pureGoService))
	if code == cErrNotFound {
		return cOK // a missing entry is not an error
	}
	return code
}

func (a *darwinPureABI) exists(name string) int {
	// Without -w the value never leaves the keychain for this lookup.
	switch code := securityCode(a.run("find-generic-password", "-a", name, "-s", pureGoService)); code {
	case cOK:
		return 1
	case cErrNotFound:
		return 0
	default:
		return -code
	}
}

func (a *darwinPureABI) backendName(buf []byte) int { return writeBackendName(buf) }

func (a *darwinPureABI) run(args ...string) error {
	return exec.Command(securityCLI, args...).Run()
}

// query runs `security` and returns its stderr, where `-g` writes the value.
func (a *darwinPureABI) query(args ...string) ([]byte, error) {
	cmd := exec.Command(securityCLI, args...)
	var errBuf bytes.Buffer
	cmd.Stderr = &errBuf
	err := cmd.Run()
	return errBuf.Bytes(), err
}

// securityPassword returns the value from a `security -g` password line, which
// looks like `password: "abc"` for printable data and like
// `password: 0x414243  "abc"` for data it hex-dumps. The quoted C string is
// exact in both cases, so only it is decoded.
func securityPassword(stderr []byte) (string, bool) {
	for _, line := range strings.Split(string(stderr), "\n") {
		rest, ok := strings.CutPrefix(line, "password: ")
		if !ok {
			continue
		}
		if rest == "" {
			return "", true // stored value is empty
		}
		start := strings.IndexByte(rest, '"')
		if start < 0 {
			return "", false
		}
		return unescapeCString(rest[start:])
	}
	return "", false
}

// unescapeCString decodes the octal and backslash escapes `security` emits for
// the value it quotes.
func unescapeCString(quoted string) (string, bool) {
	var b strings.Builder
	for i := 1; i < len(quoted); i++ {
		c := quoted[i]
		switch {
		case c == '"':
			return b.String(), true
		case c != '\\':
			b.WriteByte(c)
			continue
		}
		if i+1 >= len(quoted) {
			return "", false
		}
		i++
		if n := quoted[i]; n >= '0' && n <= '7' {
			v := int(n - '0')
			for digits := 1; digits < 3 && i+1 < len(quoted) && quoted[i+1] >= '0' && quoted[i+1] <= '7'; digits++ {
				i++
				v = v<<3 | int(quoted[i]-'0')
			}
			b.WriteByte(byte(v))
			continue
		}
		b.WriteByte(quoted[i])
	}
	return "", false
}

// securityCode maps a `security` result onto the shared C ABI return codes.
func securityCode(err error) int {
	if err == nil {
		return cOK
	}
	var exitErr *exec.ExitError
	if errors.As(err, &exitErr) && exitErr.ExitCode() == securityItemNotFound {
		return cErrNotFound
	}
	return cErrOther
}
