//go:build linux || darwin || freebsd || openbsd || netbsd || dragonfly || solaris || android

package kylinkeystore

// loadABI resolves the C ABI with the cgo/dlopen loader only. There is
// deliberately no pure-Go fallback (R5 decision, wrappers/README.md): a
// CGO_ENABLED=0 build, or a cgo build whose shared library cannot be loaded,
// fails closed with backend_unavailable — the wrapper never opens a second,
// differently-behaving storage path.
func loadABI() (abi, error) {
	return loadCgoABI()
}
