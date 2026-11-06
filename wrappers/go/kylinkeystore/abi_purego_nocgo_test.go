//go:build (darwin || linux) && !cgo

package kylinkeystore

import "testing"

// A CGO_ENABLED=0 build cannot compile abi_unix.go at all, so the package must
// have resolved a pure-Go backend at init time.
func TestPureGoBackendSelectedWithoutCgo(t *testing.T) {
	if loadErr != nil {
		t.Fatalf("CGO_ENABLED=0 load: %v", loadErr)
	}
	if defaultABI == nil {
		t.Fatal("defaultABI is nil")
	}
	if _, err := BackendName(); err != nil {
		t.Fatalf("BackendName: %v", err)
	}
}
