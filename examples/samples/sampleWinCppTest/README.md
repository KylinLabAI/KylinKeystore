# sampleWinCppTest

Thin CLI client for the KylinKeystore C++ wrapper on Windows. Same source and
contract as `sampleMacCppTest`; only the namespace constant and this README
differ.

Shared contract, exit codes and self-test cases: see `../README.md`.

**Status: source delivered, deferred verification.** This host is macOS x86_64
and has no MSVC / Windows SDK, so the sample cannot be compiled or run here.
No result is claimed.

## Environment

```bat
set KYLINKEYSTORE_LIB=%TEMP%\kylinkeystore\phase2\core\lib\kylinkeystore.dll
```

`KYLINKEYSTORE_DIR` may be used instead.

## Build (on a Windows host)

```bat
if not exist "%TEMP%\kylinkeystore\phase2\sampleWinCppTest" ^
   mkdir "%TEMP%\kylinkeystore\phase2\sampleWinCppTest"
cl /std:c++17 /EHsc /O2 /I"%TEMP%\kylinkeystore\phase2\core\include" ^
   /I wrappers\cpp\include ^
   /Fo:"%TEMP%\kylinkeystore\phase2\sampleWinCppTest\main.obj" ^
   /Fd:"%TEMP%\kylinkeystore\phase2\sampleWinCppTest\sample.pdb" ^
   examples\samples\sampleWinCppTest\main.cpp ^
   /Fe:"%TEMP%\kylinkeystore\phase2\sampleWinCppTest\sample.exe"
```

Every object/PDB output goes to `%TEMP%`; nothing is written to the repo root.

## Run (on a Windows host)

```bat
set SAMPLE=%TEMP%\kylinkeystore\phase2\sampleWinCppTest\sample.exe
%SAMPLE% --self-test
echo demo-value | %SAMPLE% --set kylinkeystore.sample.demo
%SAMPLE% --get kylinkeystore.sample.demo
%SAMPLE% --exists kylinkeystore.sample.demo
%SAMPLE% --delete kylinkeystore.sample.demo
%SAMPLE% --backend
```

## Missing toolchain for verification

* MSVC 2022 (`cl.exe`) and the Windows SDK — absent from the macOS host.
* A Windows runner (VM or CI job) to execute the binary.

Expected once built: `--self-test` exit `0` (13 pass, 3 skip); a wrong
`KYLINKEYSTORE_LIB` exit `2`.
