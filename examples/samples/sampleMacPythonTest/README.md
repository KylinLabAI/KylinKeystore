# sampleMacPythonTest

Thin CLI client for the KylinKeystore Python wrapper
(`wrappers/python/kylinkeystore`). The wrapper is pure Python over `ctypes`
and loads the packaged core library at run time.

Shared contract, exit codes and self-test cases: see `../README.md`.

## Environment

```sh
export KYLINKEYSTORE_LIB="$TMPDIR/kylinkeystore/phase2/core/lib/libkylinkeystore.dylib"
```

## Build

Nothing to compile — `main.py` imports the wrapper from
`../../../wrappers/python` relative to its own path. Syntax check:

```sh
python3 -m py_compile examples/samples/sampleMacPythonTest/main.py
```

## Run

```sh
python3 examples/samples/sampleMacPythonTest/main.py --self-test
printf 'demo-value' | python3 examples/samples/sampleMacPythonTest/main.py --set kylinkeystore.sample.demo
python3 examples/samples/sampleMacPythonTest/main.py --get kylinkeystore.sample.demo
python3 examples/samples/sampleMacPythonTest/main.py --exists kylinkeystore.sample.demo
python3 examples/samples/sampleMacPythonTest/main.py --delete kylinkeystore.sample.demo
python3 examples/samples/sampleMacPythonTest/main.py --backend
```

## Verification on this host

* import + run OK (CPython 3.14)
* `--self-test` exit `0` — 13 pass, 3 skip (`E2E-13`, `E2E-17`, `E2E-18`)
* `KYLINKEYSTORE_LIB=/nonexistent/libkylinkeystore.dylib --self-test` exit `2`
* `--set <name> value-on-argv` exit `1` without touching the keystore

## Notes

`Secret.__str__`/`__repr__` render `****`, and the object has no JSON
serialization surface (`json.dumps` raises `TypeError`) — both are asserted in
`E2E-14` next to `expose()`. `E2E-16` uses two OS threads; `ctypes` releases
the GIL for the call, so each thread observes its own `detail`.
