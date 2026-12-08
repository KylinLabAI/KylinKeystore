package kylinkeystore

import (
	"fmt"
	"os"
	"path/filepath"
	"runtime"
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

// libraryPath resolves the core from app-owned bundle paths only. An explicit
// call-site path is exclusive; a wrong path never falls back to another file.
func libraryPath() (string, error) {
	name := libraryFileName()
	if path, ok := findLibrary(name); ok {
		return path, nil
	}
	return "", fmt.Errorf(
		"native module kylinkeystore-core (%s) is missing from the app-owned bundle; "+
			"stage it with 'python scripts/build.py build' or bundle it beside the app. "+
			"No module-location environment variable, bare name or global system-library "+
			"fallback is attempted. Searched app-owned paths: %s",
		name, searchedPaths(name))
}

func searchRoots() []string {
	roots := []string{}
	if cwd, err := os.Getwd(); err == nil {
		roots = append(roots, cwd)
	}
	if exe, err := os.Executable(); err == nil {
		roots = append(roots, filepath.Dir(exe))
	}
	if _, source, _, ok := runtime.Caller(0); ok {
		roots = append(roots, filepath.Dir(source))
	}
	seen := map[string]bool{}
	unique := []string{}
	for _, root := range roots {
		dir := root
		for depth := 0; depth < 8; depth++ {
			if !seen[dir] {
				seen[dir] = true
				unique = append(unique, dir)
			}
			parent := filepath.Dir(dir)
			if parent == dir {
				break
			}
			dir = parent
		}
	}
	return unique
}

func searchedPaths(name string) []string {
	paths := []string{}
	seen := map[string]bool{}
	add := func(candidate string) {
		if !seen[candidate] {
			seen[candidate] = true
			paths = append(paths, candidate)
		}
	}
	for _, root := range searchRoots() {
		for _, pattern := range []string{
			filepath.Join(root, "build", "*", "*", "lib", name),
			filepath.Join(root, "build", "*", "*", "bin", name),
		} {
			for _, matched := range globFiles(pattern) {
				add(matched)
			}
		}
		for _, sub := range []string{"lib", "bin", filepath.Join("stage", "core", "lib")} {
			add(filepath.Join(root, sub, name))
		}
	}
	return paths
}

func globFiles(pattern string) []string {
	matches, err := filepath.Glob(pattern)
	if err != nil {
		return nil
	}
	out := []string{}
	for _, candidate := range matches {
		if info, statErr := os.Stat(candidate); statErr == nil && !info.IsDir() {
			out = append(out, candidate)
		}
	}
	return out
}

func findLibrary(name string) (string, bool) {
	for _, candidate := range searchedPaths(name) {
		if info, err := os.Stat(candidate); err == nil && !info.IsDir() {
			return candidate, true
		}
	}
	return "", false
}
