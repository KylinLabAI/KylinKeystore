//go:build darwin || linux

package kylinkeystore

import (
	"fmt"
	"os"
	"strings"
	"testing"
	"time"
)

// pureGoName returns a unique secret name and removes it through the pure-Go
// backend when the test ends.
func pureGoName(a abi, t *testing.T, label string) string {
	t.Helper()
	name := fmt.Sprintf(
		"kylinkeystore.wrapper-go.test.%s.%d.%d",
		label, os.Getpid(), time.Now().UnixNano(),
	)
	_ = a.delete(name)
	t.Cleanup(func() { _ = a.delete(name) })
	return name
}

// runPureGoRoundTrip drives the abi contract the way the exported API does,
// against the pure-Go backend directly: with cgo enabled the default ABI is
// the C library, which would hide this code entirely.
func runPureGoRoundTrip(t *testing.T, a abi, label string) {
	t.Helper()
	name := pureGoName(a, t, label)
	value := "pure-go-" + strings.Repeat("k", 64)

	if code := a.exists(name); code != 0 {
		t.Fatalf("exists before set = %d, want 0", code)
	}
	if code := a.set(name, value); code != cOK {
		t.Fatalf("set = %d, want %d", code, cOK)
	}
	if code := a.exists(name); code != 1 {
		t.Fatalf("exists after set = %d, want 1", code)
	}

	buf := make([]byte, 1024)
	code, n := a.get(name, buf)
	if code != cOK {
		t.Fatalf("get = %d, want %d", code, cOK)
	}
	if got := string(buf[:n]); got != value {
		t.Fatalf("get = %q, want %q", got, value)
	}
	if code, n := a.get(name, make([]byte, 4)); code != cErrBufferTooSmall || n != 0 {
		t.Fatalf("get with a short buffer = (%d, %d), want (%d, 0)",
			code, n, cErrBufferTooSmall)
	}

	overwritten := "overwritten-" + strings.Repeat("z", 32)
	if code := a.set(name, overwritten); code != cOK {
		t.Fatalf("overwrite = %d, want %d", code, cOK)
	}
	if code, n := a.get(name, buf); code != cOK || string(buf[:n]) != overwritten {
		t.Fatalf("get after overwrite = (%d, %q), want (%d, %q)",
			code, string(buf[:n]), cOK, overwritten)
	}

	if code := a.delete(name); code != cOK {
		t.Fatalf("delete = %d, want %d", code, cOK)
	}
	if code := a.delete(name); code != cOK {
		t.Fatalf("delete of a missing entry = %d, want %d", code, cOK)
	}
	if code := a.exists(name); code != 0 {
		t.Fatalf("exists after delete = %d, want 0", code)
	}
	if code, _ := a.get(name, buf); code != cErrNotFound {
		t.Fatalf("get after delete = %d, want %d", code, cErrNotFound)
	}

	empty := pureGoName(a, t, label+"-empty")
	if code := a.set(empty, ""); code != cOK {
		t.Fatalf("set empty = %d, want %d", code, cOK)
	}
	if code, n := a.get(empty, buf); code != cOK || n != 0 {
		t.Fatalf("get empty = (%d, %d), want (%d, 0)", code, n, cOK)
	}

	unicode := pureGoName(a, t, label+"-unicode")
	unicodeValue := "密钥-🔑-ключ"
	if code := a.set(unicode, unicodeValue); code != cOK {
		t.Fatalf("set unicode = %d, want %d", code, cOK)
	}
	if code, n := a.get(unicode, buf); code != cOK || string(buf[:n]) != unicodeValue {
		t.Fatalf("get unicode = (%d, %q), want (%d, %q)",
			code, string(buf[:n]), cOK, unicodeValue)
	}
}

func TestPureGoBackendName(t *testing.T) {
	a, err := loadPureGoABI()
	if err != nil {
		t.Skipf("pure-Go backend unavailable: %v", err)
	}

	buf := make([]byte, len(pureGoBackendName)+1)
	if code := a.backendName(buf); code != cOK {
		t.Fatalf("backendName = %d, want %d", code, cOK)
	}
	if got := string(buf[:len(pureGoBackendName)]); got != pureGoBackendName {
		t.Fatalf("backendName = %q, want %q", got, pureGoBackendName)
	}
	if code := a.backendName(make([]byte, len(pureGoBackendName))); code != cErrBufferTooSmall {
		t.Fatalf("backendName with a short buffer = %d, want %d", code, cErrBufferTooSmall)
	}
}
