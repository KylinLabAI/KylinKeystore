# sampleWinPythonTest

Thin CLI client for the KylinKeystore Python wrapper on Windows.

Shared contract, exit codes and self-test cases: see `../README.md`.

**Status: source delivered, deferred verification.** The source is identical to
the verified `sampleMacPythonTest` except for the namespace constant, and the
wrapper is platform-neutral pure Python; but no Windows host or Windows core
slice is available to this macOS x86_64 machine. No result is claimed.

## Environment

```bat
set KYLINKEYSTORE_LIB=%TEMP%\kylinkeystore\phase2\core\lib\kylinkeystore.dll
```

## Build

Nothing to compile:

```bat
python -m py_compile examples\samples\sampleWinPythonTest\main.py
```

## Run (on a Windows host)

```bat
python examples\samples\sampleWinPythonTest\main.py --self-test
echo demo-value | python examples\samples\sampleWinPythonTest\main.py --set kylinkeystore.sample.demo
python examples\samples\sampleWinPythonTest\main.py --get kylinkeystore.sample.demo
python examples\samples\sampleWinPythonTest\main.py --exists kylinkeystore.sample.demo
python examples\samples\sampleWinPythonTest\main.py --delete kylinkeystore.sample.demo
python examples\samples\sampleWinPythonTest\main.py --backend
```

## Missing toolchain for verification

* CPython on Windows (the interpreter exists only for macOS here).
* `scripts/build.py package --platform windows-x64` output to load.

Expected once run: `--self-test` exit `0` (13 pass, 3 skip); a wrong
`KYLINKEYSTORE_LIB` exit `2`.
