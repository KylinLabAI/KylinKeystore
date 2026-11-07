package kylinkeystore

import (
	"os"
	"path/filepath"
	"runtime"
	"strings"
)

// abi is the platform-specific binding to the C ABI.
type abi interface {
	set(name, value string) int
	get(name string, buf []byte) (code, n int)
	delete(name string) int
	exists(name string) int
	backendName(buf []byte) int
}

// The library is loaded once per process. A load failure is reported by every
// API call as ErrBackendUnavailable rather than panicking at init.
var defaultABI, loadErr = loadABI()

func abiFor(op string) (abi, error) {
	if loadErr != nil {
		// `Op: "load"` marks a library-resolution failure, matching the other
		// wrappers: callers (samples, harnesses) distinguish "core library not
		// loadable" from "backend unavailable" by op, not by detail text.
		return nil, &Error{Code: CodeBackendUnavailable, Op: "load", Detail: loadErr.Error()}
	}
	return defaultABI, nil
}

func libraryFileName() string {
	switch runtime.GOOS {
	case "windows":
		return "kylinkeystore.dll"
	case "darwin":
		return "libkylinkeystore.dylib"
	default:
		return "libkylinkeystore.so"
	}
}

// libraryPath implements the documented resolution order:
// KYLINKEYSTORE_LIB -> KYLINKEYSTORE_DIR -> in-repo target/ -> bare name.
func libraryPath() string {
	if p := strings.TrimSpace(os.Getenv("KYLINKEYSTORE_LIB")); p != "" {
		return p
	}
	name := libraryFileName()
	if dir := strings.TrimSpace(os.Getenv("KYLINKEYSTORE_DIR")); dir != "" {
		return filepath.Join(dir, name)
	}
	if p, ok := findLibrary(name); ok {
		return p
	}
	return name
}

// findLibrary walks up from the working directory and the executable directory
// looking for an in-repo cargo build (target/{release,debug}[/deps]).
func findLibrary(name string) (string, bool) {
	var roots []string
	if cwd, err := os.Getwd(); err == nil {
		roots = append(roots, cwd)
	}
	if exe, err := os.Executable(); err == nil {
		roots = append(roots, filepath.Dir(exe))
	}
	for _, root := range roots {
		dir := root
		for depth := 0; depth < 8; depth++ {
			for _, profile := range []string{"release", "debug"} {
				for _, sub := range []string{"", "deps"} {
					p := filepath.Join(dir, "target", profile, sub, name)
					if info, err := os.Stat(p); err == nil && !info.IsDir() {
						return p, true
					}
				}
			}
			parent := filepath.Dir(dir)
			if parent == dir {
				break
			}
			dir = parent
		}
	}
	return "", false
}
