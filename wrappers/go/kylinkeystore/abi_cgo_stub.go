//go:build (linux || darwin || freebsd || openbsd || netbsd || dragonfly || solaris || android) && !cgo

package kylinkeystore

import "errors"

// loadCgoABI stands in for abi_unix.go's loader, which imports C and is thus
// excluded from a CGO_ENABLED=0 build. The wrapper has no pure-Go fallback
// (R5), so this build fails closed with backend_unavailable.
func loadCgoABI() (abi, error) {
	return nil, errors.New("built without cgo: the Go wrapper requires CGO_ENABLED=1 and libkylinkeystore (no pure-Go fallback, R5)")
}
