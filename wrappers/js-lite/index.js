'use strict';

/**
 * KylinKeystore — Web (WASM) binding.
 *
 * The Rust core is compiled to `wasm32-unknown-unknown` and exports the same
 * C ABI every native wrapper uses. The Web has no OS keystore, so the host
 * supplies the storage verbs through imports; the core keeps every rule
 * (validation guards, error codes, redaction, buffer doubling, "delete missing
 * is not an error"). This file is marshalling only — it stores nothing.
 *
 *     const ks = createKylinKeystore({ host });
 *     ks.set('appid.secretid', 'value');
 *     ks.get('appid.secretid').expose();
 *
 * `host` is a synchronous object with five methods:
 *     set(name, value) ; get(name) -> string | null ; delete(name) ;
 *     exists(name) -> boolean ; backendName() -> string
 *
 * A host may throw an error carrying `error.code` (one of the names in
 * `CODES`); anything else is reported as `other`. In Node the repo's host adapter
 * binds these calls to the native addon (`tool/conformance-runner.js`); an
 * Electron main process or a browser service supplies its own store. js-lite never
 * falls back to plaintext.
 */

const CODES = Object.freeze({
  ok: 0,
  // The C ABI calls code 1 "null arg"; every wrapper reports it as `invalid_arg`
  // (the shared stable code set has no separate null-pointer name).
  invalid_arg: 1,
  invalid_utf8: 2,
  not_found: 3,
  buffer_too_small: 4,
  backend_unavailable: 5,
  access_denied: 6,
  not_utf8: 7,
  other: 8,
});

const CODE_NAMES = Object.freeze(
  Object.fromEntries(Object.entries(CODES).map(([name, code]) => [code, name]),
));

/** The buffer doubling the native wrappers use: 1 KiB → 16 MiB. */
const FIRST_CAPACITY = 1024;
const MAX_CAPACITY = 16 * 1024 * 1024;
/** Mirror of `core/src/wasm_host.rs`'s backend-name ceiling. */
const MAX_BACKEND_NAME = 1024;

class KylinKeystoreError extends Error {
  constructor(code, message) {
    super(message);
    this.name = 'KylinKeystoreError';
    this.code = code;
  }
}

const OTHER = CODE_NAMES[CODES.other];

/** A secret that cannot accidentally leak through Debug/JSON/string conversion. */
class Secret {
  #value;

  constructor(value) {
    this.#value = value;
  }

  /** The only reader of the value. */
  expose() {
    return this.#value;
  }

  toJSON() {
    return '[REDACTED]';
  }

  toString() {
    return '[REDACTED]';
  }

  [Symbol.for('nodejs.util.inspect.custom')]() {
    return '[REDACTED]';
  }
}

function numericCode(error) {
  const code = error && typeof error.code === 'string' ? CODES[error.code] : undefined;
  return typeof code === 'number' ? code : CODES.other;
}

function errorFor(code, name) {
  const kind = CODE_NAMES[code] || OTHER;
  return new KylinKeystoreError(kind, `kylinkeystore: ${kind} for "${name}"`);
}

/**
 * Encode a JS string into UTF-8 bytes after the same guards the native wrappers
 * apply: no embedded NUL (the C ABI is NUL-terminated) and no lone surrogate
 * (which has no UTF-8 encoding).
 */
function encode(text, field) {
  if (typeof text !== 'string') {
    throw new KylinKeystoreError('invalid_arg', `${field} must be a string`);
  }
  if (text.includes('\u0000')) {
    throw new KylinKeystoreError('invalid_arg', `${field} contains a NUL byte`);
  }
  for (let index = 0; index < text.length; index += 1) {
    const unit = text.charCodeAt(index);
    if (unit >= 0xd800 && unit <= 0xdbff) {
      const next = text.charCodeAt(index + 1);
      if (!(next >= 0xdc00 && next <= 0xdfff)) {
        throw new KylinKeystoreError('invalid_utf8', `${field} contains a lone surrogate`);
      }
      index += 1;
    } else if (unit >= 0xdc00 && unit <= 0xdfff) {
      throw new KylinKeystoreError('invalid_utf8', `${field} contains a lone surrogate`);
    }
  }
  return Buffer.from(text, 'utf8');
}

function resolveWasmPath(explicit) {
  if (explicit) return explicit;
  if (process.env.KYLINKEYSTORE_WASM) return process.env.KYLINKEYSTORE_WASM;
  // eslint-disable-next-line global-require -- keeps browsers out of the fs path
  const path = require('node:path');
  return path.join(__dirname, 'kylinkeystore.wasm');
}

/**
 * Create a binding over the WASM module.
 *
 * @param {object} options
 * @param {object} options.host  the storage backend (see the file header)
 * @param {string} [options.wasmPath]  explicit module path (defaults to
 *   `$KYLINKEYSTORE_WASM`, then `./kylinkeystore.wasm`)
 * @param {Uint8Array|ArrayBuffer} [options.wasmBytes]  in-memory module, for hosts
 *   with no filesystem (a browser supplies its own bytes)
 * @returns {{set: Function, get: Function, delete: Function, exists: Function,
 *             backendName: Function, Secret: typeof Secret}}
 */
function createKylinKeystore(options = {}) {
  const { host, wasmPath, wasmBytes } = options;
  if (!host || typeof host !== 'object') {
    throw new TypeError('createKylinKeystore requires a host object');
  }
  for (const method of ['set', 'get', 'delete', 'exists', 'backendName']) {
    if (typeof host[method] !== 'function') {
      throw new TypeError(`host.${method} must be a function`);
    }
  }

  let moduleBytes = wasmBytes;
  if (!moduleBytes) {
    // eslint-disable-next-line global-require -- Node-only path
    const fs = require('node:fs');
    moduleBytes = fs.readFileSync(resolveWasmPath(wasmPath));
  }
  const module = new WebAssembly.Module(moduleBytes);

  let exports = null;
  const memory = () => new Uint8Array(exports.memory.buffer);
  const words = (ptr) => new Uint32Array(exports.memory.buffer, ptr, 1);
  const decoder = new TextDecoder();

  const read = (ptr, len) => decoder.decode(memory().subarray(ptr, ptr + len));
  const put = (ptr, buffer) => memory().set(buffer, ptr);

  const imports = {
    env: {
      kylinkeystore_host_set(namePtr, nameLen, valuePtr, valueLen) {
        try {
          host.set(read(namePtr, nameLen), read(valuePtr, valueLen));
          return CODES.ok;
        } catch (error) {
          return numericCode(error);
        }
      },
      kylinkeystore_host_get(namePtr, nameLen, outPtr, outCap, outLenPtr) {
        try {
          const value = host.get(read(namePtr, nameLen));
          if (value === null || value === undefined) {
            return CODES.not_found;
          }
          // Never coerce: a Secret (e.g. wrappers/node's get result) would become
          // "[REDACTED]", i.e. a silent data corruption on read.
          if (typeof value !== 'string') {
            throw new TypeError('host.get must return a string or null');
          }
          const buffer = encode(value, 'value');
          if (buffer.length > outCap) {
            return CODES.buffer_too_small;
          }
          put(outPtr, buffer);
          words(outLenPtr)[0] = buffer.length;
          return CODES.ok;
        } catch (error) {
          return numericCode(error);
        }
      },
      kylinkeystore_host_delete(namePtr, nameLen) {
        try {
          host.delete(read(namePtr, nameLen));
          return CODES.ok;
        } catch (error) {
          return numericCode(error);
        }
      },
      kylinkeystore_host_exists(namePtr, nameLen) {
        try {
          return host.exists(read(namePtr, nameLen)) ? 1 : 0;
        } catch (error) {
          return -numericCode(error);
        }
      },
      kylinkeystore_host_backend_name(outPtr, outCap, outLenPtr) {
        try {
          const buffer = encode(String(host.backendName()), 'backend name');
          if (buffer.length > outCap) {
            return CODES.buffer_too_small;
          }
          put(outPtr, buffer);
          words(outLenPtr)[0] = buffer.length;
          return CODES.ok;
        } catch (error) {
          return numericCode(error);
        }
      },
    },
  };

  const instance = new WebAssembly.Instance(module, imports);
  exports = instance.exports;

  function alloc(len) {
    const pointer = exports.kylinkeystore_wasm_alloc(len);
    if (!pointer) {
      throw new KylinKeystoreError('other', 'kylinkeystore: module out of memory');
    }
    return pointer;
  }

  function free(pointer, len) {
    exports.kylinkeystore_wasm_free(pointer, len);
  }

  /** Copy a JS string into linear memory as a NUL-terminated C string. */
  function marshal(text, field) {
    const buffer = encode(text, field);
    const pointer = alloc(buffer.length + 1);
    put(pointer, buffer);
    memory()[pointer + buffer.length] = 0;
    return { pointer, bytes: buffer.length };
  }

  function check(code, name) {
    if (code !== CODES.ok) {
      throw errorFor(code, name);
    }
  }

  function set(name, value) {
    const nameArg = marshal(name, 'name');
    const valueArg = marshal(value, 'value');
    try {
      check(exports.kylinkeystore_set(nameArg.pointer, valueArg.pointer), name);
    } finally {
      free(nameArg.pointer, nameArg.bytes + 1);
      free(valueArg.pointer, valueArg.bytes + 1);
    }
  }

  function get(name) {
    const nameArg = marshal(name, 'name');
    try {
      let capacity = FIRST_CAPACITY;
      for (;;) {
        // The size the block was allocated with must be the size it is freed
        // with, so the doubling writes a separate variable.
        const block = capacity;
        const out = alloc(block);
        const outLen = alloc(8);
        try {
          const code = exports.kylinkeystore_get(nameArg.pointer, out, block, outLen);
          if (code === CODES.ok) {
            const written = words(outLen)[0];
            return new Secret(read(out, written));
          }
          if (code === CODES.not_found) {
            return null;
          }
          if (code === CODES.buffer_too_small && block < MAX_CAPACITY) {
            capacity = block * 2;
            continue;
          }
          throw errorFor(code, name);
        } finally {
          free(out, block);
          free(outLen, 8);
        }
      }
    } finally {
      free(nameArg.pointer, nameArg.bytes + 1);
    }
  }

  function remove(name) {
    const nameArg = marshal(name, 'name');
    try {
      check(exports.kylinkeystore_delete(nameArg.pointer), name);
    } finally {
      free(nameArg.pointer, nameArg.bytes + 1);
    }
  }

  function exists(name) {
    const nameArg = marshal(name, 'name');
    try {
      const code = exports.kylinkeystore_exists(nameArg.pointer);
      if (code < 0) {
        throw errorFor(-code, name);
      }
      return code === 1;
    } finally {
      free(nameArg.pointer, nameArg.bytes + 1);
    }
  }

  function backendName() {
    // The core retries the host at 64, 256, 512 and 1024 bytes; 1024 + the NUL is
    // the longest label it can ever return, so one shot of this size is enough.
    const capacity = MAX_BACKEND_NAME + 1;
    const out = alloc(capacity);
    try {
      check(exports.kylinkeystore_backend_name(out, capacity), '<backend>');
      const view = memory();
      let end = out;
      while (end < out + capacity && view[end] !== 0) {
        end += 1;
      }
      return decoder.decode(view.subarray(out, end));
    } finally {
      free(out, capacity);
    }
  }

  return {
    set,
    get,
    delete: remove,
    exists,
    backendName,
    Secret,
  };
}

module.exports = {
  createKylinKeystore,
  KylinKeystoreError,
  Secret,
  CODES,
  OTHER,
};
