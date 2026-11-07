# sampleWinNodeTest

Thin CLI client for the KylinKeystore Node.js wrapper on Windows.

Shared contract, exit codes and self-test cases: see `../README.md`.

**Status: source delivered, deferred verification.** This host is macOS x86_64;
there is no Windows runner and no Windows core slice (the addon must link the
Windows DLL). No result is claimed.

## Build the addon (on a Windows host)

```bat
cd wrappers\node
node "%APPDATA%\npm\node_modules\node-gyp\bin\node-gyp.js" rebuild
```

Or use the node-gyp bundled with npm (`npm exec node-gyp rebuild`).

## Environment

```bat
set KYLINKEYSTORE_LIB=%TEMP%\kylinkeystore\phase2\core\lib\kylinkeystore.dll
```

## Run (on a Windows host)

```bat
node examples\samples\sampleWinNodeTest\main.js --self-test
echo demo-value | node examples\samples\sampleWinNodeTest\main.js --set kylinkeystore.sample.demo
node examples\samples\sampleWinNodeTest\main.js --get kylinkeystore.sample.demo
node examples\samples\sampleWinNodeTest\main.js --exists kylinkeystore.sample.demo
node examples\samples\sampleWinNodeTest\main.js --delete kylinkeystore.sample.demo
node examples\samples\sampleWinNodeTest\main.js --backend
```

## Missing toolchain for verification

* A Windows host with Node.js, MSVC and the Windows SDK (node-gyp) — absent.
* `scripts/build.py package --platform windows-x64` output to load.

Expected once run: `--self-test` exit `0` (12 pass, 4 skip); a wrong
`KYLINKEYSTORE_LIB` exit `2`.
