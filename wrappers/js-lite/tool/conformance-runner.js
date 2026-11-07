'use strict';

/**
 * JSON-lines conformance runner for the Web (WASM) wrapper.
 *
 * Same protocol as every other language runner (`test/runners/conformance.py`
 * sends one request per line, one response per line):
 *
 *     {"op":"set","name":"...","value":"..."} -> {"ok":true}
 *     {"op":"get","name":"..."}               -> {"ok":true,"value":"..."}
 *     {"op":"delete","name":"..."}            -> {"ok":true}
 *     {"op":"exists","name":"..."}            -> {"ok":true,"exists":true}
 *     {"op":"backend"}                        -> {"ok":true,"backend":"os-keystore"}
 *     failure                                 -> {"ok":false,"error":"<code>","message":"..."}
 *
 * The module under test is the WASM build of the core; its host imports are
 * bound to the repo's native Node addon, so this run proves the Web binding
 * reaches a real OS keystore — not a mock. Point `KYLINKEYSTORE_WASM` at the
 * built module; `scripts/build.py test --lang js-lite` builds it and does this.
 */

const readline = require('node:readline');

const { createKylinKeystore, KylinKeystoreError, OTHER } = require('../index.js');
// The in-repo host adapter: the Web binding has no store of its own, so the
// native addon supplies one (an Electron main process would supply its own).
const native = require('../../node');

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

const ks = createKylinKeystore({ host });

function fail(code, message) {
  return { ok: false, error: code, message };
}

function ok(fields) {
  return Object.assign({ ok: true }, fields);
}

function handle(request) {
  const op = typeof request.op === 'string' ? request.op : '';
  const name = typeof request.name === 'string' ? request.name : '';
  try {
    switch (op) {
      case 'set':
        ks.set(name, typeof request.value === 'string' ? request.value : '');
        return ok({});
      case 'get': {
        const secret = ks.get(name);
        if (secret === null) return fail('not_found', 'no such entry');
        return ok({ value: secret.expose() });
      }
      case 'delete':
        ks.delete(name);
        return ok({});
      case 'exists':
        return ok({ exists: ks.exists(name) });
      case 'backend':
        return ok({ backend: ks.backendName() });
      default:
        return fail('invalid_arg', `unknown op: ${op}`);
    }
  } catch (error) {
    if (error instanceof KylinKeystoreError) {
      return fail(error.code, error.message);
    }
    return fail(OTHER, `${error.name}: ${error.message}`);
  }
}

process.stdin.setEncoding('utf8');
const lines = readline.createInterface({
  input: process.stdin,
  terminal: false,
});

lines.on('line', (line) => {
  const text = line.trim();
  if (!text) return;
  let response;
  try {
    response = handle(JSON.parse(text));
  } catch (failure) {
    response = fail('invalid_arg', `invalid request: ${failure.message}`);
  }
  process.stdout.write(`${JSON.stringify(response)}\n`);
});
