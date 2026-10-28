'use strict';

/**
 * JSON-lines conformance runner for the Node wrapper.
 *
 * `test/runners/conformance.py` starts this process once and sends one JSON
 * request per line; each request is answered with exactly one JSON response
 * line (same protocol as every other language runner):
 *
 *     {"op":"set","name":"...","value":"..."} -> {"ok":true}
 *     {"op":"get","name":"..."}               -> {"ok":true,"value":"..."}
 *     {"op":"delete","name":"..."}            -> {"ok":true}
 *     {"op":"exists","name":"..."}            -> {"ok":true,"exists":true}
 *     {"op":"backend"}                        -> {"ok":true,"backend":"os-keystore"}
 *     failure                                 -> {"ok":false,"error":"<code>","message":"..."}
 *
 * Values travel only over this pipe; the orchestrator compares them by bytes
 * and never prints them. Node decodes piped stdin as UTF-8 and encodes stdout
 * as UTF-8 (pipes bypass the Windows console codepage), so the RPC is UTF-8
 * by contract without further configuration.
 */

const readline = require('node:readline');

const ks = require('../index.js');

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
      case 'get':
        return ok({ value: ks.get(name).expose() });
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
    if (error instanceof ks.KylinKeystoreError) {
      return fail(error.code, error.message);
    }
    return fail(ks.OTHER, `${error.name}: ${error.message}`);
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
