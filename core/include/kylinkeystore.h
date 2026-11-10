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
 *
 * Versioning: the major version below is part of the contract. Any signature
 * change, removal, or error-code renumbering requires a major bump. ABI major 1
 * is stateless: it has no opaque handle, no POD struct, and takes
 * NUL-terminated UTF-8 inputs with caller-owned output buffers. A handle
 * lifecycle (`create -> use -> destroy`), explicit byte lengths and a POD
 * struct are planned for ABI major 2, together with a new E2E case-set version.
 * See test/e2e/cases/README.md for the mapping.
 *
 * Threading: all six functions may be called concurrently from any thread;
 * there is no global mutable SDK state and no affinity to a creating thread.
 * `kylinkeystore_last_error` is deliberately thread-local — it reports the last
 * failure of the CALLING thread only. Because ABI major 1 exposes no handles,
 * there is no handle `Send`/`Sync` question yet; ABI major 2 must document it
 * explicitly when opaque handles are introduced.
 */

#include <stddef.h>

/* C ABI major version. Bump only for a breaking change (SDK architecture §2.2). */
#define KYLINKEYSTORE_ABI_MAJOR 1

#ifdef __cplusplus
extern "C" {
#endif

/*
 * Return codes. Every function returns 0 on success and one of these on
 * failure; `kylinkeystore_exists` returns them negated (see below) because its
 * non-negative range is used for its 1 / 0 answer.
 *
 * These values are part of the ABI: they are implemented in
 * `core/src/ffi.rs` and must stay in step with that file.
 */
#define KYLINKEYSTORE_OK 0
/* A required pointer argument was null. */
#define KYLINKEYSTORE_ERR_NULL_ARG 1
/* An input string was not valid UTF-8. */
#define KYLINKEYSTORE_ERR_INVALID_UTF8 2
/* No secret is stored under that name. */
#define KYLINKEYSTORE_ERR_NOT_FOUND 3
/* The caller's output buffer is too small for the value plus its terminator. */
#define KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL 4
/* The OS keystore could not be reached. */
#define KYLINKEYSTORE_ERR_BACKEND_UNAVAILABLE 5
/* The OS keystore refused the operation. */
#define KYLINKEYSTORE_ERR_ACCESS_DENIED 6
/* The stored value is not valid UTF-8. */
#define KYLINKEYSTORE_ERR_NOT_UTF8 7
/* Any other keystore failure. */
#define KYLINKEYSTORE_ERR_OTHER 8

/* Store (or overwrite) the secret `value` under `name`. */
int kylinkeystore_set(const char *name, const char *value);

/*
 * Read the secret stored under `name` into `out_buf`.
 * `out_cap` is the buffer capacity in bytes and MUST be at least `len + 1`:
 * `out_len` receives the number of bytes written (the NUL terminator is not
 * counted, but it is always written). Returns KYLINKEYSTORE_ERR_NOT_FOUND when
 * the secret is absent and KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL when `out_cap`
 * is too small. The caller owns the buffer and is responsible for zeroing it
 * after use.
 */
int kylinkeystore_get(const char *name, char *out_buf, size_t out_cap, size_t *out_len);

/* Delete the secret stored under `name`. A missing entry is not an error. */
int kylinkeystore_delete(const char *name);

/*
 * Return 1 when `name` exists, 0 when it does not, and a NEGATED error code
 * (`-KYLINKEYSTORE_ERR_*`) when the keystore call itself fails.
 */
int kylinkeystore_exists(const char *name);

/*
 * Write the backend identifier (e.g. "os-keystore") into `out_buf`,
 * NUL-terminated. `out_cap` must be at least `strlen(id) + 1`.
 */
int kylinkeystore_backend_name(char *out_buf, size_t out_cap);

/*
 * Write the detail text of the last failure on the CALLING THREAD into
 * `out_buf`, NUL-terminated, or "" when nothing has failed yet. Do not free.
 * The text names the secret and the failure kind only — it never contains a
 * secret value.
 */
int kylinkeystore_last_error(char *out_buf, size_t out_cap);

#ifdef __cplusplus
}
#endif

#endif /* KYLINKEYSTORE_H */
