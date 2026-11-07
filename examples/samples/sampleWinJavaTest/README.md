# sampleWinJavaTest

Thin CLI client for the KylinKeystore Java wrapper on Windows.

Shared contract, exit codes and self-test cases: see `../README.md`.

**Status: source delivered, deferred verification.** This host is macOS x86_64;
there is no Windows JVM/runner and no Windows core slice. No result is claimed.
The class files themselves are platform-independent, but execution needs the
Windows DLL.

## Environment

```bat
set KYLINKEYSTORE_LIB=%TEMP%\kylinkeystore\phase2\core\lib\kylinkeystore.dll
```

## Build (on a Windows host)

```bat
set JNA=%USERPROFILE%\.m2\repository\net\java\dev\jna\jna\5.14.0\jna-5.14.0.jar
set OUT=%TEMP%\kylinkeystore\phase2\sampleWinJavaTest\classes
mkdir "%OUT%"
javac -encoding UTF-8 -cp "%JNA%" -d "%OUT%" ^
  wrappers\java\src\main\java\ai\kylinlab\kylinkeystore\KylinKeystore.java ^
  examples\samples\sampleWinJavaTest\Sample.java
```

## Run (on a Windows host)

```bat
set CP=%OUT%;%JNA%
java -cp "%CP%" Sample --self-test
echo demo-value | java -cp "%CP%" Sample --set kylinkeystore.sample.demo
java -cp "%CP%" Sample --get kylinkeystore.sample.demo
java -cp "%CP%" Sample --exists kylinkeystore.sample.demo
java -cp "%CP%" Sample --delete kylinkeystore.sample.demo
java -cp "%CP%" Sample --backend
```

## Missing toolchain for verification

* A Windows JDK 17+ and a Windows runner.
* `scripts/build.py package --platform windows-x64` output to load.

Expected once run: `--self-test` exit `0` (13 pass, 3 skip); a wrong
`KYLINKEYSTORE_LIB` exit `2`.
