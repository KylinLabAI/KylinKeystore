'use strict';

/**
 * KylinKeystore desktop sample — CLI + in-process self-test (JS-Lite / WASM).
 *
 * Used by `sampleMacJsLiteTest`; the sample folder carries a one-line `main.js`
 * that calls `main()` (see examples/samples/README.md).
 *
 * The Web binding has no native addon: it runs the Rust core as a WASM module
 * and receives storage through host imports. This sample supplies the host
 * with the repo's native Node addon, so the run reaches a real OS keystore
 * (`os-keystore`) instead of a mock. `KYLINKEYSTORE_WASM` must point at the
 * module built by `scripts/build.py` (the packaged `jslite-any` package).
 *
 * CLI contract (plan §3.1/§3.2):
 *   --self-test        E2E-01..E2E-10 + E2E-11/12/14/15 in process; 13/16/17/18
 *                      are skipped with the harness that owns them
 *   --backend          print the backend identifier
 *   --set <name>       store the value read from stdin (never argv)
 *   --get <name>       print `size=<bytes> sha256=<prefix>` only
 *   --delete <name>    delete (missing is not an error)
 *   --exists <name>    print `exists=true|false`
 *
 * Exit codes: 0 pass, 1 assertion/operation failure, 2 core library not
 * loadable, 3 backend unavailable. Values never reach argv or the output.
 */

const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const util = require('node:util');

// `_shared/js-lite` -> `_shared` -> `samples` -> `examples` -> repo root.
const REPO_ROOT = path.join(__dirname, '..', '..', '..', '..');
const { createKylinKeystore, KylinKeystoreError } = require(
  path.join(REPO_ROOT, 'wrappers', 'js-lite'),
);
// The host adapter: js-lite stores nothing itself, so the native addon supplies
// the keystore verbs (an Electron main process would supply its own).
const native = require(path.join(REPO_ROOT, 'wrappers', 'node'));

const MASK = '[REDACTED]';
const LONG_VALUE = 'k'.repeat(1200);
const UNICODE_VALUE = '\u5bc6\u94a5-\u{1F511}-caf\u00e9-\u00df-\u65e5\u672c\u8a9e';
const SENTINEL = 'sentinel-do-not-print-7f3a';

const USAGE =
  'usage: main.js --self-test | --backend | --set <name> (value on stdin) | ' +
  '--get <name> | --delete <name> | --exists <name>';

const host = {
  set(name, value) {
    native.set(name, value);
  },
  get(name) {
    try {
      return native.get(name).expose();
    } catch (error) {
      if (error && error.code === 'not_found') return null;
      throw error;
    }
  },
  delete(name) {
    native.delete(name);
  },
  exists(name) {
    return native.exists(name);
  },
  backendName() {
    return native.backendName();
  },
};

let binding = null;

/** Lazily instantiate the WASM binding so a load failure is an exit code, not a crash. */
function ks() {
  if (binding === null) {
    binding = createKylinKeystore({ host });
  }
  return binding;
}

class Skip extends Error {}

function emit(caseId, result, reason) {
  process.stdout.write(`case=${caseId} result=${result} reason=${reason}\n`);
}

function runCase(caseId, body) {
  try {
    body();
  } catch (error) {
    if (error instanceof Skip) {
      emit(caseId, 'skip', error.message || 'skipped');
      return true;
    }
    if (error instanceof Error && error.name === 'AssertionError') {
      emit(caseId, 'fail', 'assertion');
      return false;
    }
    if (error instanceof KylinKeystoreError) {
      emit(caseId, 'fail', error.code);
      return false;
    }
    emit(caseId, 'fail', 'unexpected_error');
    return false;
  }
  emit(caseId, 'pass', 'ok');
  return true;
}

function assert(condition, message) {
  if (!condition) {
    const error = new Error(message);
    error.name = 'AssertionError';
    throw error;
  }
}

function selfTest() {
  const namespace = `kylinkeystore-sample-jslite-${crypto.randomBytes(6).toString('hex')}`;
  const created = [];
  const name = (suffix) => {
    const full = `${namespace}.${suffix}`;
    created.push(full);
    return full;
  };

  function roundTrip(value, suffix) {
    const entry = name(suffix);
    ks().delete(entry);
    assert(ks().exists(entry) === false);
    ks().set(entry, value);
    assert(ks().exists(entry) === true);
    const secret = ks().get(entry);
    assert(secret !== null, 'get returned null for a stored value');
    assert(secret.expose() === value);
    ks().delete(entry);
    assert(ks().exists(entry) === false);
  }

  const outcomes = [
    runCase('E2E-01', () => {
      assert(ks().backendName().length > 0, 'backend name is empty');
    }),
    runCase('E2E-02', () => {
      // The core forwards the host's identifier; the native host reports the OS store.
      assert(ks().backendName() === 'os-keystore');
    }),
    runCase('E2E-03', () => roundTrip('correct horse battery staple', 'round-trip')),
    runCase('E2E-04', () => {
      const entry = name('overwrite');
      ks().set(entry, 'first');
      ks().set(entry, 'second');
      assert(ks().get(entry).expose() === 'second');
    }),
    runCase('E2E-05', () => {
      const entry = name('missing');
      ks().delete(entry);
      // js-lite models "absent" as `null`, exactly like a Web store's key miss.
      assert(ks().get(entry) === null);
      assert(ks().exists(entry) === false);
      ks().set(entry, 'usable');
      assert(ks().get(entry).expose() === 'usable');
    }),
    runCase('E2E-06', () => {
      const entry = name('delete-idempotent');
      ks().delete(entry);
      ks().delete(entry);
      assert(ks().exists(entry) === false);
    }),
    runCase('E2E-07', () => {
      const present = name('exists-present');
      const absent = name('exists-absent');
      ks().set(present, 'v');
      ks().delete(absent);
      assert(ks().exists(present) === true);
      assert(ks().exists(absent) === false);
    }),
    runCase('E2E-08', () => {
      const entry = name('empty');
      ks().set(entry, '');
      assert(ks().get(entry).expose() === '');
      assert(ks().exists(entry) === true);
    }),
    runCase('E2E-09', () => roundTrip(UNICODE_VALUE, 'unicode')),
    runCase('E2E-10', () => roundTrip(LONG_VALUE, 'long')),
    runCase('E2E-11', () => {
      const entry = name('embedded-nul');
      let code = null;
      try {
        ks().set(entry, 'a\u0000b');
      } catch (error) {
        code = error.code;
      }
      assert(code === 'invalid_arg', `embedded NUL returned ${code}`);
      assert(ks().exists(entry) === false);
    }),
    runCase('E2E-12', () => {
      const entry = name('invalid-utf8');
      let code = null;
      try {
        ks().set(entry, '\ud800');
      } catch (error) {
        code = error.code;
      }
      assert(code === 'invalid_utf8', `lone surrogate returned ${code}`);
      assert(ks().exists(entry) === false);
    }),
    runCase('E2E-13', () => {
      throw new Skip('cross_language_harness');
    }),
    runCase('E2E-14', () => {
      const entry = name('masking');
      ks().set(entry, SENTINEL);
      const secret = ks().get(entry);
      const rendered = [String(secret), JSON.stringify(secret), util.inspect(secret)];
      assert(rendered.every((text) => !text.includes(SENTINEL)));
      assert(rendered.every((text) => text.includes(MASK)));
    }),
    runCase('E2E-15', () => {
      const entry = name('error-text');
      ks().set(entry, SENTINEL);
      // An absent read is `null` (no message), so use the wrapper's own guard.
      let error = null;
      try {
        ks().set(entry, 'a\u0000b');
      } catch (failure) {
        error = failure;
      }
      assert(error !== null, 'embedded NUL must fail');
      assert(error.code === 'invalid_arg');
      assert(!String(error.message).includes(SENTINEL));
      assert(!util.inspect(error).includes(SENTINEL));
    }),
  ];
  emit('E2E-16', 'skip', 'thread_harness');
  emit('E2E-17', 'skip', 'requires_no_dbus_session');
  emit('E2E-18', 'skip', 'multi_process_harness');

  for (const entry of created) {
    try {
      ks().delete(entry);
    } catch (error) {
      // best-effort cleanup
    }
  }

  return outcomes.every(Boolean) ? 0 : 1;
}

function readStdinValue() {
  const data = fs.readFileSync(0);
  let text = data.toString('utf8');
  if (text.endsWith('\r\n')) return text.slice(0, -2);
  if (text.endsWith('\n')) return text.slice(0, -1);
  return text;
}

/** 2 when the native host cannot load its core library, 3 when the OS backend is unavailable. */
function loadFailureExit(error) {
  if (error.code === 'backend_unavailable' && error.op !== 'load') return 3;
  return 2;
}

function main(argv = process.argv.slice(2)) {
  const args = argv;
  if (args.length === 0 || args[0] === '-h' || args[0] === '--help') {
    process.stdout.write(`${USAGE}\n`);
    return 0;
  }
  const op = args[0];

  // Preflight 1: the host adapter (native addon + core library) must load.
  // Checked before the WASM module so a wrong KYLINKEYSTORE_LIB maps to exit 2.
  try {
    native.backendName();
  } catch (error) {
    process.stderr.write(`kylinkeystore: ${error.code}\n`);
    return loadFailureExit(error);
  }
  // Preflight 2: the WASM module must exist and instantiate.
  try {
    ks().backendName();
  } catch (error) {
    process.stderr.write(`kylinkeystore: ${error.code || 'other'}\n`);
    return 2;
  }

  try {
    switch (op) {
      case '--self-test':
        return selfTest();
      case '--backend':
        process.stdout.write(`${ks().backendName()}\n`);
        return 0;
      case '--set':
        if (args.length !== 2) {
          process.stderr.write(`${USAGE}\n`);
          return 1;
        }
        ks().set(args[1], readStdinValue());
        process.stdout.write('ok\n');
        return 0;
      case '--get': {
        if (args.length !== 2) {
          process.stderr.write(`${USAGE}\n`);
          return 1;
        }
        const secret = ks().get(args[1]);
        if (secret === null) {
          process.stderr.write(`kylinkeystore --get: not_found\n`);
          return 1;
        }
        const value = secret.expose();
        const digest = crypto.createHash('sha256').update(value, 'utf8').digest('hex');
        process.stdout.write(`size=${Buffer.byteLength(value, 'utf8')} sha256=${digest.slice(0, 16)}\n`);
        return 0;
      }
      case '--delete':
        if (args.length !== 2) {
          process.stderr.write(`${USAGE}\n`);
          return 1;
        }
        ks().delete(args[1]);
        process.stdout.write('ok\n');
        return 0;
      case '--exists':
        if (args.length !== 2) {
          process.stderr.write(`${USAGE}\n`);
          return 1;
        }
        process.stdout.write(ks().exists(args[1]) ? 'exists=true\n' : 'exists=false\n');
        return 0;
      default:
        process.stderr.write(`${USAGE}\n`);
        return 1;
    }
  } catch (error) {
    if (error instanceof KylinKeystoreError) {
      process.stderr.write(`kylinkeystore ${op}: ${error.code}\n`);
      return error.code === 'backend_unavailable' ? 3 : 1;
    }
    process.stderr.write(`kylinkeystore ${op}: unexpected_error\n`);
    return 1;
  }
}

module.exports = { main };

if (require.main === module) {
  process.exitCode = main();
}
