# sampleLinuxPythonTest

Thin CLI client for the KylinKeystore Python wrapper on Linux.

Shared contract, exit codes and self-test cases: see `../README.md`.

**Status: source delivered, deferred verification.** The source is identical to
the verified `sampleMacPythonTest` except for the namespace constant; but no
Linux host and no Linux core slice are available to this macOS x86_64 machine.
No result is claimed.

## Environment

```sh
export KYLINKEYSTORE_LIB=/tmp/kylinkeystore/phase2/core/lib/libkylinkeystore.so
```

## Build

Nothing to compile:

```sh
python3 -m py_compile examples/samples/sampleLinuxPythonTest/main.py
```

## Run (on a Linux host)

```sh
python3 examples/samples/sampleLinuxPythonTest/main.py --self-test
printf 'demo-value' | python3 examples/samples/sampleLinuxPythonTest/main.py --set kylinkeystore.sample.demo
python3 examples/samples/sampleLinuxPythonTest/main.py --get kylinkeystore.sample.demo
python3 examples/samples/sampleLinuxPythonTest/main.py --exists kylinkeystore.sample.demo
python3 examples/samples/sampleLinuxPythonTest/main.py --delete kylinkeystore.sample.demo
python3 examples/samples/sampleLinuxPythonTest/main.py --backend
```

## Missing toolchain for verification

* A Linux host with a Secret Service provider or the file backend.
* `scripts/build.py package --platform linux-x64` output to load.

Expected once run: `--self-test` exit `0` (13 pass, 3 skip); a wrong
`KYLINKEYSTORE_LIB` exit `2`.
