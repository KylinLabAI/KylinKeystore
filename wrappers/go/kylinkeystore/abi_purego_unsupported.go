//go:build freebsd || openbsd || netbsd || dragonfly || solaris || android

package kylinkeystore

import (
	"fmt"
	"runtime"
)

// loadPureGoABI reports the platform gap: only macOS and Linux have a pure-Go
// keystore backend, so those targets still require cgo and the shared library.
func loadPureGoABI() (abi, error) {
	return nil, fmt.Errorf("no pure-Go keystore backend for %s", runtime.GOOS)
}
