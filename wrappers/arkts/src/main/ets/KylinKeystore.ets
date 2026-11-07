/*
 * KylinKeystore — ArkTS facade over the NAPI module `libkylinkeystore_arkts.so`,
 * which is a thin binding over the C ABI in `libkylinkeystore.so`.
 *
 * Secrets are only obtainable through `Secret.expose()`; `Secret.toString()`
 * returns a mask, so an accidental log/`JSON.stringify` cannot leak the value.
 */

import { set as nativeSet, get as nativeGet, remove as nativeRemove,
  exists as nativeExists, backend as nativeBackend,
  lastError as nativeLastError } from 'libkylinkeystore_arkts.so';

/** A stored secret. Read it with `expose()`; stringification is masked. */
export class Secret {
  private readonly value: string;

  constructor(value: string) {
    this.value = value;
  }

  /** The only reader of the secret value. */
  expose(): string {
    return this.value;
  }

  toString(): string {
    return '****';
  }
}

/** Store API backed by the OHOS Asset Store. */
export class KylinKeystore {
  /** Create or overwrite the secret stored under `name`. */
  static set(name: string, value: string): void {
    nativeSet(name, value);
  }

  /** Read the secret stored under `name`; `null` when no entry exists. */
  static get(name: string): Secret | null {
    const value: string | null = nativeGet(name);
    return value === null ? null : new Secret(value);
  }

  /** Delete the secret stored under `name`; a missing entry is not an error. */
  static delete(name: string): void {
    nativeRemove(name);
  }

  /** Whether `name` exists (the value is never read). */
  static exists(name: string): boolean {
    return nativeExists(name);
  }

  /** The backend identifier, e.g. `os-keystore`. */
  static backendName(): string {
    return nativeBackend();
  }

  /** The detail text of the last failure on this thread (empty when none). */
  static lastError(): string {
    return nativeLastError();
  }
}
