'use strict';

/**
 * sampleMacNodeTest — thin CLI client for the KylinKeystore Node.js wrapper.
 *
 * The sample is glue only: it parses argv, reads a value from stdin, and calls
 * the public functions of wrappers/node. It contains no keystore logic, no
 * retries, and no storage of its own.
 *
 * The secret value never appears on argv and never reaches stdout/stderr:
 *   --set <name>      value from stdin
 *   --get <name>      prints  len=<n> sha256=<first 16 hex chars>
 *   --exists <name>   prints  1 or 0
 *   --delete <name>   prints  ok
 *   --backend         prints  the wrapper's backend name
 *   --self-test       runs the shared in-process case subset
 *
 * Exit codes: 0 pass, 1 assertion/usage/error, 2 core library not loadable,
 * 3 backend unavailable.
 */

const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const util = require('node:util');

const ks = require(path.join(__dirname, '..', '..', '..', 'wrappers', 'node'));

const SAMPLE = 'sampleMacNodeTest';

const USAGE =
  'usage: main.js --self-test | --backend | --set <name> | --get <name> | ' +
  '--delete <name> | --exists <name>\n' +
  '  the value for --set is read from stdin (never from argv)';

function usageError(detail) {
  process.stderr.write(`usage error: ${detail}\n${USAGE}\n`);
  return 1;
}

// Read all of stdin, then drop one trailing newline so a line-oriented
// producer works.
function readStdinValue() {
  let value = fs.readFileSync(0, 'utf8');
  if (value.endsWith('\n')) value = value.slice(0, -1);
  if (value.endsWith('\r')) value = value.slice(0, -1);
  return value;
}

function digestPrefix(value) {
  return crypto.createHash('sha256').update(value, 'utf8').digest('hex').slice(0, 16);
}

// A wrapper failure maps onto the shared exit contract: an unloadable core
// library is 2, any other backend_unavailable is 3, everything else is 1.
function exitCodeFor(error) {
  if (error instanceof ks.KylinKeystoreError && error.code === ks.BACKEND_UNAVAILABLE) {
    return error.op === 'load' ? 2 : 3;
  }
  return 1;
}

function reportError(error) {
  if (error instanceof ks.KylinKeystoreError) {
    process.stderr.write(`error: ${error.code} (op=${error.op})\n`);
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
      } else if (error instanceof ks.KylinKeystoreError) {
        if (error.code === ks.BACKEND_UNAVAILABLE) {
          if (error.op === 'load') this.loadFailed = true;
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
    this.runCase('E2E-01', () => this.caseLoad());
    this.runCase('E2E-02', () => this.caseBackendIdentity());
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
    // A Node CLI is single-threaded and the addon is bound to this thread's
    // core state, so there is no second thread to observe.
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

  caseLoad() {
    expect(ks.backendName() === 'os-keystore', 'unexpected_backend');
    return ['pass', 'ok'];
  }

  caseBackendIdentity() {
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
    let code = null;
    try {
      ks.get(name);
    } catch (error) {
      if (!(error instanceof ks.KylinKeystoreError)) throw error;
      code = error.code;
    }
    expect(code === ks.NOT_FOUND, 'expected_not_found');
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
    expect(ks.get(name).isEmpty(), 'expected_empty');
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
      if (error instanceof ks.KylinKeystoreError) return ['skip', 'requires_backend'];
      throw error;
    }
    const secret = ks.get(name);
    const rendered = [String(secret), `${secret}`, JSON.stringify(secret), util.inspect(secret)];
    ks.delete(name);
    for (const text of rendered) {
      expect(text.includes('****'), 'mask_missing');
      expect(text.includes(value) === false, 'value_in_render');
    }
    expect(secret.expose() === value, 'expose_mismatch');
    return ['pass', 'masked_renderings'];
  }

  caseErrorText() {
    const sentinel = `SENTINEL-${process.pid}-DO-NOT-LEAK`;
    // invalid_arg: rejected by the wrapper guard before the keystore is
    // touched; the message must not echo the value.
    let invalidArg = null;
    try {
      ks.set('e2e15\u0000name', sentinel);
    } catch (error) {
      if (!(error instanceof ks.KylinKeystoreError)) throw error;
      invalidArg = error;
    }
    expect(invalidArg !== null, 'expected_invalid_arg');
    expect(invalidArg.code === ks.INVALID_ARG, 'wrong_code');
    expect(invalidArg.message.includes(sentinel) === false, 'sentinel_leaked');
    // not_found: the detail text names the secret, never its value.
    const absent = this.name('e2e15.absent');
    ks.delete(absent);
    let notFound = null;
    try {
      ks.get(absent);
    } catch (error) {
      if (!(error instanceof ks.KylinKeystoreError)) throw error;
      notFound = error;
    }
    expect(notFound !== null, 'expected_not_found');
    expect(notFound.message.includes(sentinel) === false, 'sentinel_leaked');
    expect(notFound.detail.includes(sentinel) === false, 'sentinel_leaked');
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
        const value = ks.get(name).expose();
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
