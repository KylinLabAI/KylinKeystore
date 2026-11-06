//go:build linux && !android

package kylinkeystore

import "testing"

func TestLinuxPureGoRoundTrip(t *testing.T) {
	a, err := loadPureGoABI()
	if err != nil {
		t.Skipf("pure-Go backend unavailable: %v", err)
	}
	// A headless or containerised host has no Secret Service; nothing to test.
	ss, err := openSecretService()
	if err != nil {
		t.Skipf("no Secret Service on this host: %v", err)
	}
	ss.close()

	runPureGoRoundTrip(t, a, "pure-linux")
}
