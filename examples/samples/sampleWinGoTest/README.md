# sampleWinGoTest

Thin CLI client for the KylinKeystore Go wrapper on Windows.

Shared contract, exit codes and self-test cases: see `../README.md`.

**Status: source delivered, deferred verification.** This host is macOS x86_64;
there is no Windows runner and no Windows core slice. No result is claimed.

## Environment

```bat
set KYLINKEYSTORE_LIB=%TEMP%\kylinkeystore\phase2\core\lib\kylinkeystore.dll
```

## Build (on a Windows host, offline)

```bat
set GOFLAGS=-mod=mod
set GOPROXY=off
cd examples\samples\sampleWinGoTest
go build -o "%TEMP%\kylinkeystore\phase2\sampleWinGoTest\sample.exe" .
```

The module `replace`s `../../../wrappers/go` and ships the wrapper's `go.sum`.

## Run (on a Windows host)

```bat
set SAMPLE=%TEMP%\kylinkeystore\phase2\sampleWinGoTest\sample.exe
%SAMPLE% --self-test
echo demo-value | %SAMPLE% --set kylinkeystore.sample.demo
%SAMPLE% --get kylinkeystore.sample.demo
%SAMPLE% --exists kylinkeystore.sample.demo
%SAMPLE% --delete kylinkeystore.sample.demo
%SAMPLE% --backend
```

## Missing toolchain for verification

* A Windows host with a Go toolchain — absent. No MSVC / cgo toolchain is
  required: the Go wrapper has a pure-Go path, so `CGO_ENABLED=0` builds.
* `scripts/build.py package --platform windows-x64` output to load.

Expected once run: `--self-test` exit `0` (12 pass, 4 skip). The Go wrapper's
pure-Go fallback applies on Windows too, so a wrong `KYLINKEYSTORE_LIB` would
not fail closed (see `../README.md` § Phase-2 acceptance exceptions).
