/**
 * Ambient declaration for the prebuilt NAPI module shipped under
 * `libs/arm64-v8a/libkylinkeystore_arkts.so`.
 *
 * The module forwards every call to `libkylinkeystore.so` (the ohos-arm64 core
 * slice); `remove` is the C ABI's `kylinkeystore_delete` because `delete` is a
 * reserved word in ArkTS.
 */
declare module 'libkylinkeystore_arkts.so' {
  export function set(name: string, value: string): void;
  export function get(name: string): string | null;
  export function remove(name: string): void;
  export function exists(name: string): boolean;
  export function backend(): string;
  export function lastError(): string;
}
