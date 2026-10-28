'use strict';

/**
 * End-to-end tests for the Node wrapper against the real OS keystore.
 *
 * Run with `npm test` (`node --test test/kylinkeystore.test.js`). No test
 * framework beyond node:test (stdlib) — the wrapper must build with zero npm
 * dependencies. Every test uses a unique secret name and deletes it
 * afterwards, even when an assertion fails.
 */

const test = require('node:test');
const assert = require('node:assert');
const util = require('node:util');

const ks = require('../index.js');

let counter = 0;

function uniqueName(label) {
  counter += 1;
  return `kylinkeystore.wrapper-node.test.${label}.${process.pid}.${counter}`;
}

/**
 * Run `body(name)` with a unique name and delete it afterwards — also when
 * the body throws, so a failing assertion cannot leave a credential behind.
 */
async function withSecret(label, body) {
  const name = uniqueName(label);
  try {
    await body(name);
  } finally {
    try {
      ks.delete(name);
    } catch {
      // Guard tests never create an entry; a missing one is not an error.
    }
  }
}

function isKsErrorWith(code) {
  return (error) =>
    error instanceof ks.KylinKeystoreError && error.code === code;
}

test('round trip', () =>
  withSecret('round-trip', (name) => {
    const value = 'correct horse battery staple';

    assert.strictEqual(ks.exists(name), false, 'exists before set is false');
    ks.set(name, value);
    assert.strictEqual(ks.exists(name), true, 'exists after set is true');
    assert.strictEqual(ks.get(name).expose(), value, 'get returns the value');

    ks.delete(name);
    assert.strictEqual(ks.exists(name), false, 'exists after delete is false');
    assert.throws(() => ks.get(name), isKsErrorWith('not_found'));
  }));

test('overwrite replaces the previous value', () =>
  withSecret('overwrite', (name) => {
    ks.set(name, 'first');
    ks.set(name, 'second');
    assert.strictEqual(ks.get(name).expose(), 'second');
  }));

test('missing get reports not_found', () =>
  withSecret('missing', (name) => {
    assert.throws(() => ks.get(name), isKsErrorWith('not_found'));
    assert.strictEqual(ks.exists(name), false);
  }));

test('deleting a missing entry is not an error', () =>
  withSecret('delete-missing', (name) => {
    ks.delete(name);
    ks.delete(name);
    assert.strictEqual(ks.exists(name), false);
  }));

test('empty value round trips', () =>
  withSecret('empty', (name) => {
    ks.set(name, '');
    const secret = ks.get(name);
    assert.strictEqual(secret.expose(), '');
    assert.strictEqual(secret.isEmpty(), true);
  }));

test('unicode value round trips', () =>
  withSecret('unicode', (name) => {
    const value = '密钥-🔑-café-ß-日本語';
    ks.set(name, value);
    assert.strictEqual(ks.get(name).expose(), value);
  }));

test('long value round trips', () =>
  withSecret('long', (name) => {
    // Windows Credential Manager rejects secrets around 1400+ bytes, so the
    // cross-language fixture (and this test) stay at 1200. This size forces
    // the addon's get() buffer past its 1024-byte start.
    const value = 'k'.repeat(1200);
    ks.set(name, value);
    assert.strictEqual(ks.get(name).expose(), value);
  }));

test('embedded NUL is rejected before the keystore is touched', () =>
  withSecret('nul', (name) => {
    assert.throws(
      () => ks.set(name, 's3cr3t-value\u0000'),
      (error) =>
        isKsErrorWith('invalid_arg')(error) &&
        !error.message.includes('s3cr3t-value')
    );
    assert.throws(() => ks.get('a\u0000b'), isKsErrorWith('invalid_arg'));
    assert.throws(() => ks.delete('a\u0000b'), isKsErrorWith('invalid_arg'));
    assert.throws(() => ks.exists('a\u0000b'), isKsErrorWith('invalid_arg'));
  }));

test('lone surrogate is rejected instead of silently replaced', () =>
  withSecret('surrogate', (name) => {
    // Buffer.from(..., 'utf8') would replace a lone surrogate with U+FFFD and
    // corrupt the stored value; the wrapper must reject it.
    assert.throws(
      () => ks.set(name, 'bad\uD800tail'),
      isKsErrorWith('invalid_utf8')
    );
    assert.throws(() => ks.get('bad\uD800'), isKsErrorWith('invalid_utf8'));
  }));

test('Secret exposes only expose() and renders redacted', () =>
  withSecret('redaction', (name) => {
    const value = 'hunter2-do-not-print';
    ks.set(name, value);
    const secret = ks.get(name);

    assert.strictEqual(secret.toString(), '****');
    assert.strictEqual(secret.toJSON(), '****');
    assert.strictEqual(JSON.stringify({ secret }), '{"secret":"****"}');
    assert.strictEqual(util.inspect(secret), '****');
    assert.strictEqual(String(secret), '****');
    assert.strictEqual(secret.expose(), value);
  }));

test('backend name is os-keystore', () => {
  assert.strictEqual(ks.backendName(), 'os-keystore');
});
