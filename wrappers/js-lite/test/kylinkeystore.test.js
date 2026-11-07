'use strict';

/**
 * Unit tests for the WASM binding. They use an in-memory host, so they prove
 * the marshalling contract (guards, doubling, error codes, redaction) without a
 * keystore. The cross-language fixture run — which does reach the OS keystore
 * through the native host adapter — is `scripts/build.py test --lang js-lite`.
 *
 * Run: `KYLINKEYSTORE_WASM=<module> npm test` (build.py sets it).
 */

const assert = require('node:assert/strict');
const test = require('node:test');

const { createKylinKeystore, KylinKeystoreError, Secret } = require('../index.js');

/** A host that behaves like any platform store: plain strings in a Map. */
function memoryHost() {
  const store = new Map();
  return {
    store,
    set(name, value) {
      store.set(name, value);
    },
    get(name) {
      return store.has(name) ? store.get(name) : null;
    },
    delete(name) {
      store.delete(name);
    },
    exists(name) {
      return store.has(name);
    },
    backendName() {
      return 'memory-test-host';
    },
  };
}

const host = memoryHost();
const ks = createKylinKeystore({ host });

test('round trip returns a redacted secret', () => {
  ks.set('appid.secretid', 's3cr3t');
  const secret = ks.get('appid.secretid');
  assert.ok(secret instanceof Secret);
  assert.equal(secret.expose(), 's3cr3t');
  assert.equal(String(secret), '[REDACTED]');
  assert.equal(JSON.stringify({ secret }), '{"secret":"[REDACTED]"}');
});

test('overwrite replaces the value', () => {
  ks.set('rotate', 'first');
  ks.set('rotate', 'second');
  assert.equal(ks.get('rotate').expose(), 'second');
});

test('missing entry returns null instead of throwing', () => {
  assert.equal(ks.get('absent'), null);
});

test('delete missing is not an error, delete existing removes it', () => {
  ks.delete('absent');
  ks.set('doomed', 'x');
  ks.delete('doomed');
  assert.equal(ks.exists('doomed'), false);
  assert.equal(ks.get('doomed'), null);
});

test('exists reports presence', () => {
  ks.set('present', '1');
  assert.equal(ks.exists('present'), true);
  assert.equal(ks.exists('never'), false);
});

test('empty name and empty value are legal', () => {
  ks.set('', '');
  assert.equal(ks.get('').expose(), '');
  ks.delete('');
});

test('non-ASCII names and values survive the round trip', () => {
  const name = '应用.密钥/🔑';
  const value = '值 with emoji 🚀 and accents é';
  ks.set(name, value);
  assert.equal(ks.get(name).expose(), value);
});

test('a value larger than the first buffer is read through doubling', () => {
  const value = 'x'.repeat(64 * 1024);
  ks.set('large', value);
  assert.equal(ks.get('large').expose(), value);
});

test('embedded NUL is rejected before reaching the host', () => {
  assert.throws(() => ks.set('a\u0000b', 'v'), (error) => {
    assert.ok(error instanceof KylinKeystoreError);
    assert.equal(error.code, 'invalid_arg');
    return true;
  });
  assert.equal(host.store.has('a\u0000b'), false);
});

test('a lone surrogate is rejected before reaching the host', () => {
  assert.throws(() => ks.set('bad', '\ud800'), (error) => {
    assert.ok(error instanceof KylinKeystoreError);
    assert.equal(error.code, 'invalid_utf8');
    return true;
  });
});

test('the host backend name is surfaced unchanged', () => {
  assert.equal(ks.backendName(), 'memory-test-host');
});

test('a long backend label is read in one shot', () => {
  const long = memoryHost();
  const label = 'host-'.padEnd(200, 'x');
  long.backendName = () => label;
  const longKs = createKylinKeystore({ host: long });
  assert.equal(longKs.backendName(), label);
});

test('a non-string host value is rejected instead of coerced', () => {
  const wrapped = memoryHost();
  wrapped.set = (name, value) => {
    wrapped.store.set(name, { toString: () => '[REDACTED]' });
  };
  const wrappedKs = createKylinKeystore({ host: wrapped });
  wrappedKs.set('secret', 'v');
  assert.throws(() => wrappedKs.get('secret'), (error) => {
    assert.equal(error.code, 'other');
    return true;
  });
});

test('a host failure keeps its error code', () => {
  const failing = memoryHost();
  failing.set = () => {
    throw Object.assign(new Error('denied'), { code: 'access_denied' });
  };
  const failingKs = createKylinKeystore({ host: failing });
  assert.throws(() => failingKs.set('n', 'v'), (error) => {
    assert.equal(error.code, 'access_denied');
    return true;
  });
});

test('an unknown host failure is reported as other', () => {
  const failing = memoryHost();
  failing.exists = () => {
    throw new Error('boom');
  };
  const failingKs = createKylinKeystore({ host: failing });
  assert.throws(() => failingKs.exists('n'), (error) => {
    assert.equal(error.code, 'other');
    return true;
  });
});

test('a missing host method fails fast at construction', () => {
  assert.throws(() => createKylinKeystore({ host: { set() {} } }), TypeError);
});
