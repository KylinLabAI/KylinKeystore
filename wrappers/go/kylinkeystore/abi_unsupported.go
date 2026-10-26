//go:build !windows && !linux && !darwin && !freebsd && !openbsd && !netbsd && !dragonfly && !solaris && !android

package kylinkeystore

import "fmt"

// loadABI keeps the package buildable on platforms without a supported dynamic
// loader. Every API call then fails with ErrBackendUnavailable.
func loadABI() (abi, error) {
	return nil, fmt.Errorf("unsupported platform: KylinKeystore supports Windows, macOS, Linux, and the BSDs")
}
