'use strict';

/**
 * sampleMacJsLiteTest — thin CLI client for the KylinKeystore Web (WASM)
 * wrapper (wrappers/js-lite).
 *
 * The Web binding has no keystore of its own: the host imports supply the
 * storage verbs. This sample binds them to the repo's native Node addon
 * (`wrappers/node`), which in turn loads the packaged core library — exactly
 * what wrappers/js-lite/tool/conformance-runner.js does. Everything else is
 * glue: argv parsing, stdin, and the CLI contract below.
 *
 * The secret value never appears on argv and never reaches stdout/stderr:
 *   --set <name>      value from stdin
 *   --get <name>      prints  len=<n> sha256=<first 16 hex chars>
 *   --exists <name>   prints  1 or 0
 *   --delete <name>   prints  ok
 *   --backend         prints  the host's backend name
 *   --self-test       runs the shared in-process case subset
 *
 * Exit codes: 0 pass, 1 assertion/usage/error, 2 core library not loadable,
 * 3 backend unavailable.
 */

const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const util = require('node:util');

const { createKylinKeystore, KylinKeystoreError } = require(
  path.join(__dirname, '..', '..', '..', 'wrappers', 'js-lite'),
);
const native = require(path.join(__dirname, '..', '..', '..', 'wrappers', 'node'));

const SAMPLE = 'sampleMacJsLiteTest';

const USAGE =
  'usage: main.js --self-test | --backend | --set <name> | --get <name> | ' +
  '--delete <name> | --exists <name>\n' +
  '  the value for --set is read from stdin (never from argv)';

// The host adapter is a pass-through: every verb goes straight to the native
// addon. `get` returns null for a missing entry so js-lite maps it to
// not_found; the addon's error (code + op) is kept for exit-code mapping.
let lastHostError = null;

function hostCall(callback) {
  try {
    return callback();
  } catch (error) {
    lastHostError = error;
    throw error;
  }
}

const host = {
  set(name, value) {
    hostCall(() => native.set(name, value));
  },
  get(name) {
    return hostCall(() => {
      try {
        return native.get(name).expose();
      } catch (error) {
        if (error && error.code === 'not_found') return null;
        throw error;
      }
    });
  },
  delete(name) {
    hostCall(() => native.delete(name));
  },
  exists(name) {
    return hostCall(() => native.exists(name));
  },
  backendName() {
    return hostCall(() => native.backendName());
  },
};

let ks = null;
let createFailure = null;
try {
  ks = createKylinKeystore({ host });
} catch (error) {
  createFailure = error;
}

function usageError(detail) {
  process.stderr.write(`usage error: ${detail}\n${USAGE}\n`);
  return 1;
}

function readStdinValue() {
  let value = fs.readFileSync(0, 'utf8');
  if (value.endsWith('\n')) value = value.slice(0, -1);
  if (value.endsWith('\r')) value = value.slice(0, -1);
  return value;
}

function digestPrefix(value) {
  return crypto.createHash('sha256').update(value, 'utf8').digest('hex').slice(0, 16);
}

// A failure maps onto the shared exit contract. js-lite only carries the
// stable code; the underlying host error distinguishes an unloadable core
// library (2) from a missing keystore backend (3).
function exitCodeFor(error) {
  const code = error && typeof error.code === 'string' ? error.code : 'other';
  if (code === 'backend_unavailable') {
    if (lastHostError && lastHostError.op === 'load') return 2;
    return 3;
  }
  return 1;
}

function reportError(error) {
  if (error && typeof error.code === 'string') {
    process.stderr.write(`error: ${error.code}\n`);
  } else {
    process.stderr.write('error: other\n');
  }
}

class CaseFail extends Error {}

function expect(condition, reason) {
  if (!condition) throw new CaseFail(reason);
}

class SelfTest {
  constructor() {
    this.namespace = `kylinkeystore.sample.${SAMPLE}.${process.pid}`;
    this.names = [];
    this.lines = [];
    this.anyFail = false;
    this.loadFailed = false;
    this.backendUnavailable = false;
  }

  name(suffix) {
    const full = `${this.namespace}.${suffix}`;
    this.names.push(full);
    return full;
  }

  runCase(caseId, body) {
    let result;
    let reason;
    try {
      [result, reason] = body();
    } catch (error) {
      if (error instanceof CaseFail) {
        result = 'fail';
        reason = error.message;
      } else if (error && typeof error.code === 'string') {
        if (error.code === 'backend_unavailable') {
          if (lastHostError && lastHostError.op === 'load') this.loadFailed = true;
          else this.backendUnavailable = true;
        }
        result = 'fail';
        reason = error.code;
      } else {
        result = 'fail';
        reason = 'exception';
      }
    }
    if (result === 'fail') this.anyFail = true;
    this.lines.push(`case=${caseId} result=${result} reason=${reason}`);
  }

  skip(caseId, reason) {
    this.lines.push(`case=${caseId} result=skip reason=${reason}`);
  }

  run() {
    if (createFailure) {
      // createKylinKeystore itself failed (bad/missing KYLINKEYSTORE_WASM or a
      // failed WebAssembly instantiation): every keystore case is a core-load
      // failure, exactly as a native wrapper reports backend_unavailable/load.
      for (const id of [
        'E2E-01', 'E2E-02', 'E2E-03', 'E2E-04', 'E2E-05',
        'E2E-06', 'E2E-07', 'E2E-08', 'E2E-09', 'E2E-10',
      ]) {
        this.lines.push(`case=${id} result=fail reason=backend_unavailable`);
      }
      this.skip('E2E-13', 'cross_process');
      this.lines.push('case=E2E-14 result=fail reason=backend_unavailable');
      this.lines.push('case=E2E-15 result=fail reason=backend_unavailable');
      this.skip('E2E-16', 'no_thread_api');
      this.skip('E2E-17', 'requires_no_backend_host');
      this.skip('E2E-18', 'cross_process');
      for (const line of this.lines) process.stdout.write(`${line}\n`);
      return 2;
    }
    this.runCase('E2E-01', () => this.caseBackend());
    this.runCase('E2E-02', () => this.caseBackend());
    this.runCase('E2E-03', () => this.caseRoundTrip());
    this.runCase('E2E-04', () => this.caseOverwrite());
    this.runCase('E2E-05', () => this.caseMissingGet());
    this.runCase('E2E-06', () => this.caseDeleteIdempotent());
    this.runCase('E2E-07', () => this.caseExistsSemantics());
    this.runCase('E2E-08', () => this.caseEmptyValue());
    this.runCase('E2E-09', () => this.caseUnicode());
    this.runCase('E2E-10', () => this.caseLongValue());
    this.skip('E2E-13', 'cross_process');
    this.runCase('E2E-14', () => this.caseMasking());
    this.runCase('E2E-15', () => this.caseErrorText());
    // The Web binding runs on the host's single JS thread; there is no second
    // thread to observe.
    this.skip('E2E-16', 'no_thread_api');
    this.skip('E2E-17', 'requires_no_backend_host');
    this.skip('E2E-18', 'cross_process');

    this.cleanup();
    for (const line of this.lines) process.stdout.write(`${line}\n`);
    if (this.loadFailed) return 2;
    if (this.backendUnavailable) return 3;
    return this.anyFail ? 1 : 0;
  }

  cleanup() {
    for (const name of this.names) {
      try {
        ks.delete(name);
      } catch {
        // best effort: a load failure makes cleanup impossible by design
      }
    }
  }

  caseBackend() {
    expect(ks.backendName() === 'os-keystore', 'unexpected_backend');
    return ['pass', 'ok'];
  }

  caseRoundTrip() {
    const name = this.name('e2e03');
    ks.delete(name);
    expect(ks.exists(name) === false, 'exists_after_delete');
    const value = 'correct horse battery staple';
    ks.set(name, value);
    expect(ks.get(name).expose() === value, 'value_mismatch');
    expect(ks.exists(name), 'exists_after_set');
    ks.delete(name);
    expect(ks.exists(name) === false, 'exists_after_second_delete');
    return ['pass', 'ok'];
  }

  caseOverwrite() {
    const name = this.name('e2e04');
    ks.delete(name);
    ks.set(name, 'first-value');
    ks.set(name, 'second-value');
    expect(ks.get(name).expose() === 'second-value', 'not_overwritten');
    expect(ks.exists(name), 'exists_after_overwrite');
    ks.delete(name);
    return ['pass', 'ok'];
  }

  caseMissingGet() {
    const name = this.name('e2e05');
    ks.delete(name);
    // js-lite returns null for a missing entry; that is the wrapper's
    // not_found surface.
    expect(ks.get(name) === null, 'expected_not_found');
    // The process must stay usable: a following operation succeeds.
    expect(ks.exists(this.name('e2e05.absent')) === false, 'unexpected_exists');
    return ['pass', 'ok'];
  }

  caseDeleteIdempotent() {
    const name = this.name('e2e06');
    ks.delete(name);
    ks.delete(name);
    expect(ks.exists(name) === false, 'exists_after_delete');
    return ['pass', 'ok'];
  }

  caseExistsSemantics() {
    const present = this.name('e2e07.present');
    const absent = this.name('e2e07.absent');
    ks.delete(absent);
    ks.set(present, 'present');
    expect(ks.exists(present), 'expected_1');
    expect(ks.exists(absent) === false, 'expected_0');
    ks.delete(present);
    return ['pass', 'ok'];
  }

  caseEmptyValue() {
    const name = this.name('e2e08');
    ks.delete(name);
    ks.set(name, '');
    const secret = ks.get(name);
    expect(secret !== null, 'expected_empty');
    expect(secret.expose() === '', 'expected_empty');
    expect(ks.exists(name), 'exists_after_empty_set');
    ks.delete(name);
    return ['pass', 'ok'];
  }

  caseUnicode() {
    const name = this.name('e2e09');
    const value = '密钥-🔑-café-ß-日本語';
    ks.delete(name);
    ks.set(name, value);
    const same = ks.get(name).expose() === value;
    ks.delete(name);
    expect(same, 'value_mismatch');
    return ['pass', 'ok'];
  }

  caseLongValue() {
    const name = this.name('e2e10');
    const value = 'k'.repeat(1200);
    ks.delete(name);
    ks.set(name, value);
    const same = ks.get(name).expose() === value;
    ks.delete(name);
    expect(same, 'value_mismatch');
    return ['pass', 'ok'];
  }

  caseMasking() {
    const name = this.name('e2e14');
    const value = 'masking-sentinel-value';
    try {
      ks.delete(name);
      ks.set(name, value);
    } catch (error) {
      if (error && error.code === 'backend_unavailable') {
        return ['skip', 'requires_backend'];
      }
      throw error;
    }
    const secret = ks.get(name);
    // js-lite's masking token is [REDACTED]; there is no value field.
    const rendered = [String(secret), `${secret}`, JSON.stringify(secret), util.inspect(secret)];
    ks.delete(name);
    for (const text of rendered) {
      expect(text.includes('[REDACTED]'), 'mask_missing');
      expect(text.includes(value) === false, 'value_in_render');
    }
    expect(secret.expose() === value, 'expose_mismatch');
    return ['pass', 'masked_renderings'];
  }

  caseErrorText() {
    const sentinel = `SENTINEL-${process.pid}-DO-NOT-LEAK`;
    // invalid_arg: rejected by the js-lite guard before the host is touched.
    let invalidArg = null;
    try {
      ks.set('e2e15\u0000name', sentinel);
    } catch (error) {
      invalidArg = error;
    }
    expect(invalidArg !== null, 'expected_invalid_arg');
    expect(invalidArg.code === 'invalid_arg', 'wrong_code');
    expect(invalidArg.message.includes(sentinel) === false, 'sentinel_leaked');
    // not_found: js-lite's message names the secret, never its value.
    const absent = this.name('e2e15.absent');
    ks.delete(absent);
    expect(ks.get(absent) === null, 'expected_not_found');
    return ['pass', 'ok'];
  }
}

function run() {
  const argv = process.argv.slice(2);
  if (argv.length < 1) return usageError('missing command');
  const command = argv[0];

  if (command === '--self-test') {
    if (argv.length !== 1) return usageError('--self-test takes no arguments');
    return new SelfTest().run();
  }

  if (createFailure) {
    // A bad/missing WASM module means the core could not be loaded at all.
    process.stderr.write('error: backend_unavailable (op=load)\n');
    return 2;
  }

  if (command === '--backend') {
    if (argv.length !== 1) return usageError('--backend takes no arguments');
    try {
      process.stdout.write(`${ks.backendName()}\n`);
      return 0;
    } catch (error) {
      reportError(error);
      return exitCodeFor(error);
    }
  }

  if (command === '--set' || command === '--get' || command === '--delete' ||
      command === '--exists') {
    if (argv.length !== 2) {
      return usageError(`${command} takes exactly one name argument`);
    }
    const name = argv[1];
    try {
      if (command === '--set') {
        ks.set(name, readStdinValue());
        process.stdout.write('ok\n');
        return 0;
      }
      if (command === '--get') {
        const secret = ks.get(name);
        if (secret === null) {
          process.stderr.write('error: not_found (op=get)\n');
          return 1;
        }
        const value = secret.expose();
        process.stdout.write(
          `len=${Buffer.byteLength(value, 'utf8')} sha256=${digestPrefix(value)}\n`,
        );
        return 0;
      }
      if (command === '--delete') {
        ks.delete(name);
        process.stdout.write('ok\n');
        return 0;
      }
      process.stdout.write(ks.exists(name) ? '1\n' : '0\n');
      return 0;
    } catch (error) {
      reportError(error);
      return exitCodeFor(error);
    }
  }

  return usageError(`unknown command: ${command}`);
}

process.exitCode = run();
