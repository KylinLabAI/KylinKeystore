#ifndef KYLINKEYSTORE_H
#define KYLINKEYSTORE_H

/*
 * KylinKeystore — stable C ABI.
 *
 * Every non-Rust wrapper talks to the Rust core exclusively through these
 * symbols. This header is the single source of truth for the cross-language
 * contract: changing a signature is a breaking change for all wrappers.
 *
 * Secrets are written into caller-provided buffers. The SDK never prints,
 * logs, or serializes a secret value.
 */

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Return codes: 0 = success, non-zero = failure. */
#define KYLINKEYSTORE_OK 0

/* Store (or overwrite) the secret `value` under `name`. */
int kylinkeystore_set(const char *name, const char *value);

/*
 * Read the secret stored under `name` into `out_buf`.
 * `out_cap` is the buffer capacity in bytes; `out_len` receives the number of
 * bytes written (no terminator is counted). Returns non-zero when the buffer
 * is too small or the secret is absent. The caller owns the buffer and is
 * responsible for zeroing it after use.
 */
int kylinkeystore_get(const char *name, char *out_buf, size_t out_cap, size_t *out_len);

/* Delete the secret stored under `name`. A missing entry is not an error. */
int kylinkeystore_delete(const char *name);

/* Return 1 when `name` exists, 0 when it does not, negative on error. */
int kylinkeystore_exists(const char *name);

/* Write the backend identifier (e.g. "os-keystore") into `out_buf`. */
int kylinkeystore_backend_name(char *out_buf, size_t out_cap);

/* Write the detail text of the last failure into `out_buf`. */
int kylinkeystore_last_error(char *out_buf, size_t out_cap);

#ifdef __cplusplus
}
#endif

#endif /* KYLINKEYSTORE_H */
