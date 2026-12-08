'use strict';

/**
 * KylinKeystore Node.js binding (raw N-API addon over the C-ABI core).
 *
 * This module is THIN: it resolves the prebuilt core library, hands the path
 * to the native addon (`native/kylinkeystore.c`, built by node-gyp with zero
 * npm dependencies), and copies the addon's output buffer into a JS value.
 * No storage logic, no rules — the Rust core is the only layer that talks to
 * the OS keystore.
 *
 * Library resolution:
 *
 *  1. An explicit call-site path passed to `setLibraryPath` (exclusive).
 *  2. App-owned bundle paths relative to this package, the executable and
 *     their ancestors: `build/<platform>/<config>/{lib,bin}`, `lib/`, `bin/`
 *     and `stage/core/lib`.
 *
 * No module-location environment variable, bare name or global system search
 * path is consulted.
 *
 * Secret values are returned as a redacted `Secret` whose `expose()` is the
 * only reader; `toString()` / `toJSON()` / `util.inspect` render `****`.
 */

const fs = require('node:fs');
const path = require('node:path');
const util = require('node:util');

// Stable error codes shared with every KylinKeystore wrapper.
const INVALID_ARG = 'invalid_arg';
const INVALID_UTF8 = 'invalid_utf8';
const NOT_FOUND = 'not_found';
const BUFFER_TOO_SMALL = 'buffer_too_small';
const BACKEND_UNAVAILABLE = 'backend_unavailable';
const ACCESS_DENIED = 'access_denied';
const NOT_UTF8 = 'not_utf8';
const OTHER = 'other';

// C-ABI return codes (core/include/kylinkeystore.h).
const C_OK = 0;
const C_ERR_NULL_ARG = 1;
const C_ERR_INVALID_UTF8 = 2;
const C_ERR_NOT_FOUND = 3;
const C_ERR_BUFFER_TOO_SMALL = 4;
const C_ERR_BACKEND_UNAVAILABLE = 5;
const C_ERR_ACCESS_DENIED = 6;
const C_ERR_NOT_UTF8 = 7;
const C_ERR_OTHER = 8;

const CODE_NAMES = new Map([
  [C_ERR_NULL_ARG, INVALID_ARG],
  [C_ERR_INVALID_UTF8, INVALID_UTF8],
  [C_ERR_NOT_FOUND, NOT_FOUND],
  [C_ERR_BUFFER_TOO_SMALL, BUFFER_TOO_SMALL],
  [C_ERR_BACKEND_UNAVAILABLE, BACKEND_UNAVAILABLE],
  [C_ERR_ACCESS_DENIED, ACCESS_DENIED],
  [C_ERR_NOT_UTF8, NOT_UTF8],
  [C_ERR_OTHER, OTHER],
]);

/**
 * A wrapper-level failure with a stable, language-neutral `code`.
 *
 * `detail` (when present) is the core's thread-local last-error text, which
 * names the secret and the failure kind — never a secret value.
 */
class KylinKeystoreError extends Error {
  constructor(code, op, detail = '') {
    let message = `kylinkeystore ${op}: ${code}`;
    if (detail) message += `: ${detail}`;
    super(message);
    this.name = 'KylinKeystoreError';
    this.code = code;
    this.op = op;
    this.detail = detail;
  }
}

/**
 * A secret value read from the OS keystore. The value lives in a private
 * field, every human/JSON/inspect rendering is `****`, and `expose()` is the
 * only reader. Never log, serialize, or print the value.
 */
class Secret {
  #value;

  constructor(value) {
    this.#value = value;
  }

  expose() {
    return this.#value;
  }

  isEmpty() {
    return this.#value === '';
  }

  toString() {
    return '****';
  }

  toJSON() {
    return '****';
  }

  [util.inspect.custom]() {
    return '****';
  }
}

function libraryFileName() {
  if (process.platform === 'win32') return 'kylinkeystore.dll';
  if (process.platform === 'darwin') return 'libkylinkeystore.dylib';
  return 'libkylinkeystore.so';
}

function isFile(candidate) {
  try {
    return fs.statSync(candidate).isFile();
  } catch {
    return false;
  }
}

let explicitLibraryPath = null;

function setLibraryPath(explicitPath) {
  explicitLibraryPath = path.resolve(explicitPath);
  libraryOpened = false;
  openFailure = null;
}

function bundleRoots() {
  const roots = [];
  const anchors = [__dirname, path.dirname(process.execPath)];
  for (const anchor of anchors) {
    let current = anchor;
    for (let level = 0; level < 8; level++) {
      if (!roots.includes(current)) roots.push(current);
      const parent = path.dirname(current);
      if (parent === current) break;
      current = parent;
    }
  }
  return roots;
}

function resolveLibraryPath() {
  const name = libraryFileName();
  if (explicitLibraryPath !== null) {
    if (!isFile(explicitLibraryPath)) {
      throw new KylinKeystoreError(
        BACKEND_UNAVAILABLE, 'load',
        `native module kylinkeystore-core (${name}) not found at explicit path ` +
        `${explicitLibraryPath}; no fallback is attempted`);
    }
    return explicitLibraryPath;
  }
  const searched = [];
  for (const root of bundleRoots()) {
    const build = path.join(root, 'build');
    if (fs.existsSync(build)) {
      for (const platformDir of fs.readdirSync(build)) {
        const platformPath = path.join(build, platformDir);
        if (!fs.statSync(platformPath).isDirectory()) continue;
        for (const configDir of fs.readdirSync(platformPath)) {
          const configPath = path.join(platformPath, configDir);
          if (!fs.statSync(configPath).isDirectory()) continue;
          for (const sub of ['lib', 'bin']) {
            searched.push(path.join(configPath, sub, name));
          }
        }
      }
    }
    for (const sub of ['lib', 'bin', 'stage/core/lib']) {
      searched.push(path.join(root, sub, name));
    }
  }
  for (const candidate of new Set(searched)) {
    if (isFile(candidate)) return candidate;
  }
  throw new KylinKeystoreError(
    BACKEND_UNAVAILABLE, 'load',
    `native module kylinkeystore-core (${name}) is missing from the app-owned bundle. ` +
    `Stage it with 'npm run build' through scripts/build.py or pass an explicit path ` +
    `to setLibraryPath; no environment or global system-library fallback is attempted. ` +
    `Searched: ${[...new Set(searched)].join(', ')}`);
}

let addon = null;
let addonFailure = null;
let libraryOpened = false;
let openFailure = null;

function loadAddon() {
  if (addon) return addon;
  if (addonFailure) {
    throw new KylinKeystoreError(BACKEND_UNAVAILABLE, 'load', addonFailure);
  }
  try {
    // Built by `node-gyp rebuild` (npm run build) into build/Release/ —
    // gitignored, never committed.
    addon = require('./build/Release/kylinkeystore.node');
  } catch (failure) {
    addonFailure =
      `native addon not built (${failure.message}); ` +
      'run `npm run build` in wrappers/node';
    throw new KylinKeystoreError(BACKEND_UNAVAILABLE, 'load', addonFailure);
  }
  return addon;
}

function native() {
  const loaded = loadAddon();
  if (!libraryOpened) {
    if (openFailure) {
      throw new KylinKeystoreError(BACKEND_UNAVAILABLE, 'load', openFailure);
    }
    try {
      const libPath = resolveLibraryPath();
      loaded.open(toCString(libPath));
    } catch (failure) {
      // A resolver failure is already a KylinKeystoreError; the addon reports
      // `load <path>: <reason>`. Both fail closed for the whole process.
      openFailure = failure.message || String(failure);
      throw new KylinKeystoreError(BACKEND_UNAVAILABLE, 'load', openFailure);
    }
    libraryOpened = true;
  }
  return loaded;
}

/** NUL-terminate a validated JS string for the C ABI. */
function toCString(text) {
  const bytes = Buffer.from(text, 'utf8');
  const buffer = Buffer.allocUnsafe(bytes.length + 1);
  bytes.copy(buffer, 0);
  buffer[bytes.length] = 0;
  return buffer;
}

/**
 * Encode an argument the C ABI can carry.
 *
 * The C ABI cannot represent an embedded NUL, and `Buffer.from(..., 'utf8')`
 * silently replaces a lone surrogate with U+FFFD (corrupting the stored
 * value) — both are rejected before the keystore is touched, with the same
 * codes every other wrapper uses.
 */
function encode(text, op) {
  if (typeof text !== 'string') {
    throw new KylinKeystoreError(INVALID_ARG, op, 'expected a string');
  }
  if (text.includes('\u0000')) {
    throw new KylinKeystoreError(INVALID_ARG, op, 'embedded NUL byte');
  }
  for (let i = 0; i < text.length; i++) {
    const unit = text.charCodeAt(i);
    if (unit >= 0xd800 && unit <= 0xdbff) {
      const next = i + 1 < text.length ? text.charCodeAt(i + 1) : -1;
      if (!(next >= 0xdc00 && next <= 0xdfff)) {
        throw new KylinKeystoreError(
          INVALID_UTF8, op, 'input is not valid UTF-8: lone surrogate'
        );
      }
      i++; // paired surrogate — skip the low unit
    } else if (unit >= 0xdc00 && unit <= 0xdfff) {
      throw new KylinKeystoreError(
        INVALID_UTF8, op, 'input is not valid UTF-8: lone surrogate'
      );
    }
  }
  return toCString(text, op);
}

function toError(op, code) {
  const name = CODE_NAMES.get(code) || OTHER;
  let detail = '';
  if (addon) {
    try {
      detail = addon.lastError() || '';
    } catch {
      detail = ''; // detail text is best-effort; the code carries the meaning
    }
  }
  return new KylinKeystoreError(name, op, detail);
}

/** Store (or overwrite) `value` under `name`. */
function set(name, value) {
  const encodedName = encode(name, 'set');
  const encodedValue = encode(value, 'set');
  const loaded = native();
  const code = loaded.set(encodedName, encodedValue);
  if (code !== C_OK) throw toError('set', code);
}

/**
 * Read the secret stored under `name`.
 *
 * @throws {KylinKeystoreError} with `code === 'not_found'` when the entry
 *   does not exist.
 */
function get(name) {
  const encodedName = encode(name, 'get');
  const loaded = native();
  // The addon doubles its buffer from 1 KiB up to 16 MiB on
  // KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL and wipes it before free.
  const result = loaded.get(encodedName);
  if (result.code !== C_OK) throw toError('get', result.code);
  const value = result.value.toString('utf8');
  result.value.fill(0); // the JS copy dies here; the Secret owns the text
  return new Secret(value);
}

/** Delete the secret stored under `name`. A missing entry is not an error. */
function del(name) {
  const encodedName = encode(name, 'delete');
  const loaded = native();
  const code = loaded.delete(encodedName);
  if (code !== C_OK) throw toError('delete', code);
}

/** Whether `name` is stored in the keystore. */
function exists(name) {
  const encodedName = encode(name, 'exists');
  const loaded = native();
  const result = loaded.exists(encodedName);
  if (result === 1) return true;
  if (result === 0) return false;
  // The core returns a NEGATED error code for keystore failures.
  throw toError('exists', -result);
}

/** The backend identifier, e.g. `"os-keystore"`. */
function backendName() {
  const loaded = native();
  const result = loaded.backendName();
  if (result.code !== C_OK) throw toError('backendName', result.code);
  return result.value;
}

module.exports = {
  set,
  get,
  delete: del,
  exists,
  backendName,
  setLibraryPath,
  KylinKeystoreError,
  Secret,
  INVALID_ARG,
  INVALID_UTF8,
  NOT_FOUND,
  BUFFER_TOO_SMALL,
  BACKEND_UNAVAILABLE,
  ACCESS_DENIED,
  NOT_UTF8,
  OTHER,
};
