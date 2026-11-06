// Package kylinkeystore is a thin Go binding over the KylinKeystore C ABI.
//
// All storage logic lives in the Rust core. This package only loads the shared
// library, calls the C ABI, and copies the caller-owned output buffer into a Go
// string. Secret values are returned as a redacted *Secret whose Expose method
// is the only reader.
//
// Library resolution (first match wins):
//
//  1. KYLINKEYSTORE_LIB — path to the shared library file.
//  2. KYLINKEYSTORE_DIR — directory containing the shared library.
//  3. target/{release,debug}[/deps]/<lib> found by walking up from the current
//     working directory or the executable's directory (in-repo development).
//  4. The bare library name, left to the OS loader search path.
//
// When the C ABI cannot be loaded — a CGO_ENABLED=0 build, whose cgo loader is
// not compiled at all, or a cgo build without the shared library — macOS and
// Linux fall back to a pure-Go backend over the same OS keystore: the login
// keychain through /usr/bin/security, and the Secret Service over D-Bus (a
// provider such as gnome-keyring is required; without one calls report
// backend_unavailable). Both use the core's service name and the caller's
// name, so the two paths share entries. Other platforms need the library and
// report backend_unavailable.
package kylinkeystore

import (
	"bytes"
	"fmt"
	"strings"
	"unicode/utf8"
)

// Stable error codes shared with every KylinKeystore wrapper.
const (
	CodeInvalidArgument    = "invalid_arg"
	CodeInvalidUTF8        = "invalid_utf8"
	CodeNotFound           = "not_found"
	CodeBufferTooSmall     = "buffer_too_small"
	CodeBackendUnavailable = "backend_unavailable"
	CodeAccessDenied       = "access_denied"
	CodeNotUTF8            = "not_utf8"
	CodeOther              = "other"
)

// C-ABI return codes (core/include/kylinkeystore.h).
const (
	cOK                    = 0
	cErrNullArg            = 1
	cErrInvalidUTF8        = 2
	cErrNotFound           = 3
	cErrBufferTooSmall     = 4
	cErrBackendUnavailable = 5
	cErrAccessDenied       = 6
	cErrNotUTF8            = 7
	cErrOther              = 8
)

const (
	// initialBuffer matches the starting size of the output buffer. A long
	// value returns cErrBufferTooSmall and the buffer doubles.
	initialBuffer = 1024
	// maxBuffer bounds the doubling loop. No real secret is 16 MiB.
	maxBuffer = 16 << 20
)

// Error is a wrapper-level failure with a stable, language-neutral Code.
//
// Detail never contains a secret value. The core's thread-local last-error text
// is intentionally not surfaced: a Go goroutine may move between OS threads, so
// reading it after the call would not be reliable. Handle failures by Code.
type Error struct {
	Code   string
	Op     string
	Detail string
}

func (e *Error) Error() string {
	msg := "kylinkeystore " + e.Op + ": " + e.Code
	if e.Detail != "" {
		msg += ": " + e.Detail
	}
	return msg
}

// Is compares the stable code, so errors.Is(err, ErrNotFound) works.
func (e *Error) Is(target error) bool {
	t, ok := target.(*Error)
	return ok && t.Code == e.Code
}

// Sentinel errors for errors.Is.
var (
	ErrInvalidArgument    = &Error{Code: CodeInvalidArgument}
	ErrInvalidUTF8        = &Error{Code: CodeInvalidUTF8}
	ErrNotFound           = &Error{Code: CodeNotFound}
	ErrBufferTooSmall     = &Error{Code: CodeBufferTooSmall}
	ErrBackendUnavailable = &Error{Code: CodeBackendUnavailable}
	ErrAccessDenied       = &Error{Code: CodeAccessDenied}
	ErrNotUTF8            = &Error{Code: CodeNotUTF8}
	ErrOther              = &Error{Code: CodeOther}
)

// Secret is a secret value read from the OS keystore.
//
// The value is unexported, String and GoString are masked, and the type
// implements no serialization interface. Expose is the only reader.
type Secret struct {
	value string
}

// Expose returns the secret value. Callers must not log, serialize, or pass it
// as a command-line argument.
func (s *Secret) Expose() string { return s.value }

// String masks the value for %v / %s.
func (s *Secret) String() string { return "****" }

// GoString masks the value for %#v.
func (s *Secret) GoString() string { return "kylinkeystore.Secret(****)" }

// IsEmpty reports whether the stored secret is the empty string.
func (s *Secret) IsEmpty() bool { return s.value == "" }

// Set stores (or overwrites) value under name.
func Set(name, value string) error {
	if err := validate("set", name, value); err != nil {
		return err
	}
	a, err := abiFor("set")
	if err != nil {
		return err
	}
	return codeError("set", a.set(name, value))
}

// Get reads the secret stored under name. A missing entry returns ErrNotFound.
func Get(name string) (*Secret, error) {
	if err := validate("get", name, ""); err != nil {
		return nil, err
	}
	a, err := abiFor("get")
	if err != nil {
		return nil, err
	}

	buf := make([]byte, initialBuffer)
	for {
		code, n := a.get(name, buf)
		if code == cOK {
			value := string(buf[:n])
			clear(buf)
			return &Secret{value: value}, nil
		}
		if code != cErrBufferTooSmall {
			clear(buf)
			return nil, codeError("get", code)
		}
		if len(buf) >= maxBuffer {
			clear(buf)
			return nil, &Error{Code: CodeBufferTooSmall, Op: "get", Detail: fmt.Sprintf("value exceeds %d bytes", maxBuffer)}
		}
		clear(buf)
		next := len(buf) * 2
		if next > maxBuffer {
			next = maxBuffer
		}
		buf = make([]byte, next)
	}
}

// Delete removes the secret stored under name. A missing entry is not an error.
func Delete(name string) error {
	if err := validate("delete", name, ""); err != nil {
		return err
	}
	a, err := abiFor("delete")
	if err != nil {
		return err
	}
	return codeError("delete", a.delete(name))
}

// Exists reports whether name is stored in the keystore.
func Exists(name string) (bool, error) {
	if err := validate("exists", name, ""); err != nil {
		return false, err
	}
	a, err := abiFor("exists")
	if err != nil {
		return false, err
	}
	switch r := a.exists(name); r {
	case 1:
		return true, nil
	case 0:
		return false, nil
	default:
		return false, codeError("exists", -r)
	}
}

// BackendName returns the backend identifier, e.g. "os-keystore".
func BackendName() (string, error) {
	a, err := abiFor("backend_name")
	if err != nil {
		return "", err
	}

	buf := make([]byte, 64)
	for {
		code := a.backendName(buf)
		if code == cOK {
			n := bytes.IndexByte(buf, 0)
			if n < 0 {
				n = len(buf)
			}
			value := string(buf[:n])
			clear(buf)
			return value, nil
		}
		if code != cErrBufferTooSmall || len(buf) >= maxBuffer {
			clear(buf)
			return "", codeError("backend_name", code)
		}
		clear(buf)
		buf = make([]byte, len(buf)*2)
	}
}

func validate(op, name, value string) error {
	if strings.IndexByte(name, 0) >= 0 || strings.IndexByte(value, 0) >= 0 {
		return &Error{Code: CodeInvalidArgument, Op: op, Detail: "embedded NUL byte"}
	}
	if !utf8.ValidString(name) || !utf8.ValidString(value) {
		return &Error{Code: CodeInvalidUTF8, Op: op, Detail: "argument is not valid UTF-8"}
	}
	return nil
}

func codeError(op string, code int) error {
	if code == cOK {
		return nil
	}
	return &Error{Code: codeName(code), Op: op}
}

func codeName(code int) string {
	switch code {
	case cErrNullArg:
		return CodeInvalidArgument
	case cErrInvalidUTF8:
		return CodeInvalidUTF8
	case cErrNotFound:
		return CodeNotFound
	case cErrBufferTooSmall:
		return CodeBufferTooSmall
	case cErrBackendUnavailable:
		return CodeBackendUnavailable
	case cErrAccessDenied:
		return CodeAccessDenied
	case cErrNotUTF8:
		return CodeNotUTF8
	default:
		return CodeOther
	}
}
