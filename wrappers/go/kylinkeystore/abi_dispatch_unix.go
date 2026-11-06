//go:build linux || darwin || freebsd || openbsd || netbsd || dragonfly || solaris || android

package kylinkeystore

import "fmt"

// loadABI prefers the cgo/dlopen loader and falls back to the pure-Go keystore
// backend, so a CGO_ENABLED=0 build — and a cgo build without the shared
// library — both work without any extra configuration.
func loadABI() (abi, error) {
	cgoABI, cgoErr := loadCgoABI()
	if cgoErr == nil {
		return cgoABI, nil
	}
	pureABI, pureErr := loadPureGoABI()
	if pureErr == nil {
		return pureABI, nil
	}
	return nil, fmt.Errorf("cgo loader: %v; pure-Go loader: %v", cgoErr, pureErr)
}
