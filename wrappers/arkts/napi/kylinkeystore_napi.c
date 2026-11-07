/*
 * KylinKeystore ArkTS binding — an OHOS NAPI module over the C ABI.
 *
 * This file contains NO storage logic: every call forwards to the six
 * `kylinkeystore_*` symbols exported by `libkylinkeystore.so` (the ohos-arm64
 * core slice). That keeps the ArkTS wrapper a thin binding (SDK architecture §2)
 * and leaves the single source of truth in `core/src/`.
 *
 * Secrets never leave the module except through `get`, and the .ets facade
 * wraps them in `Secret`. Nothing here logs, serializes, or echoes a value.
 */

#include <napi/native_api.h>
#include <stdlib.h>
#include <string.h>

#include "kylinkeystore.h"

#define KJ_MAX_READ (16u * 1024u * 1024u)
#define KJ_INITIAL_READ 1024u

static void zero_free(char *buf, size_t size) {
    if (buf != NULL) {
        if (size > 0) {
            memset(buf, 0, size);
        }
        free(buf);
    }
}

static char *copy_string_arg(napi_env env, napi_value value, size_t *len) {
    napi_valuetype type = napi_undefined;
    if (napi_typeof(env, value, &type) != napi_ok || type != napi_string) {
        napi_throw_type_error(env, NULL, "expected a string argument");
        return NULL;
    }
    size_t length = 0;
    if (napi_get_value_string_utf8(env, value, NULL, 0, &length) != napi_ok) {
        napi_throw_error(env, NULL, "could not read the string argument");
        return NULL;
    }
    char *text = (char *)malloc(length + 1);
    if (text == NULL) {
        napi_throw_error(env, NULL, "out of memory");
        return NULL;
    }
    if (napi_get_value_string_utf8(env, value, text, length + 1, &length) != napi_ok) {
        zero_free(text, length + 1);
        napi_throw_error(env, NULL, "could not read the string argument");
        return NULL;
    }
    text[length] = '\0';
    if (len != NULL) {
        *len = length;
    }
    return text;
}

/* Throw a JS error carrying the C ABI's last-error detail and symbolic code.
 * The detail names the secret and the failure kind — never its value. */
static void throw_last_error(napi_env env, int code) {
    char detail[256];
    detail[0] = '\0';
    if (kylinkeystore_last_error(detail, sizeof(detail)) != KYLINKEYSTORE_OK) {
        detail[0] = '\0';
    }
    const char *kind = "keystore error";
    switch (code) {
        case KYLINKEYSTORE_ERR_INVALID_UTF8: kind = "invalid_utf8"; break;
        case KYLINKEYSTORE_ERR_NOT_FOUND: kind = "not_found"; break;
        case KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL: kind = "buffer_too_small"; break;
        case KYLINKEYSTORE_ERR_BACKEND_UNAVAILABLE: kind = "backend_unavailable"; break;
        case KYLINKEYSTORE_ERR_ACCESS_DENIED: kind = "access_denied"; break;
        case KYLINKEYSTORE_ERR_NOT_UTF8: kind = "not_utf8"; break;
        case KYLINKEYSTORE_ERR_NULL_ARG: kind = "invalid_arg"; break;
        default: break;
    }
    napi_throw_error(env, kind, detail[0] != '\0' ? detail : kind);
}

static void require_args(napi_env env, size_t expected, size_t got, const char *usage) {
    if (got != expected) {
        napi_throw_type_error(env, NULL, usage);
    }
}

/* set(name, value) */
static napi_value js_set(napi_env env, napi_callback_info info) {
    size_t argc = 2;
    napi_value argv[2] = {NULL, NULL};
    if (napi_get_cb_info(env, info, &argc, argv, NULL, NULL) != napi_ok) {
        napi_throw_error(env, NULL, "could not read arguments");
        return NULL;
    }
    require_args(env, 2, argc, "set(name: string, value: string)");
    if (argc < 2) {
        return NULL;
    }
    char *name = copy_string_arg(env, argv[0], NULL);
    char *value = copy_string_arg(env, argv[1], NULL);
    if (name == NULL || value == NULL) {
        zero_free(name, name ? strlen(name) : 0);
        zero_free(value, value ? strlen(value) : 0);
        return NULL;
    }
    int code = kylinkeystore_set(name, value);
    zero_free(name, strlen(name));
    zero_free(value, strlen(value));
    if (code != KYLINKEYSTORE_OK) {
        throw_last_error(env, code);
        return NULL;
    }
    return NULL;
}

/* get(name) -> string | null */
static napi_value js_get(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {NULL};
    if (napi_get_cb_info(env, info, &argc, argv, NULL, NULL) != napi_ok) {
        napi_throw_error(env, NULL, "could not read arguments");
        return NULL;
    }
    require_args(env, 1, argc, "get(name: string)");
    if (argc < 1) {
        return NULL;
    }
    char *name = copy_string_arg(env, argv[0], NULL);
    if (name == NULL) {
        return NULL;
    }
    size_t cap = KJ_INITIAL_READ;
    char *buf = NULL;
    int code = KYLINKEYSTORE_ERR_OTHER;
    size_t length = 0;
    for (;;) {
        char *next = (char *)realloc(buf, cap);
        if (next == NULL) {
            zero_free(buf, cap);
            zero_free(name, strlen(name));
            napi_throw_error(env, NULL, "out of memory");
            return NULL;
        }
        buf = next;
        code = kylinkeystore_get(name, buf, cap, &length);
        if (code != KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL) {
            break;
        }
        if (cap >= KJ_MAX_READ) {
            break;
        }
        cap *= 2;
    }
    zero_free(name, strlen(name));
    if (code == KYLINKEYSTORE_ERR_NOT_FOUND) {
        zero_free(buf, cap);
        napi_value null_value = NULL;
        napi_get_null(env, &null_value);
        return null_value;
    }
    if (code != KYLINKEYSTORE_OK) {
        zero_free(buf, cap);
        throw_last_error(env, code);
        return NULL;
    }
    napi_value result = NULL;
    if (napi_create_string_utf8(env, buf, length, &result) != napi_ok) {
        zero_free(buf, cap);
        napi_throw_error(env, NULL, "could not create the result string");
        return NULL;
    }
    zero_free(buf, cap);
    return result;
}

/* remove(name) — the C ABI's kylinkeystore_delete. `delete` is a reserved
 * word in ArkTS, so the exported name differs while the semantics do not. */
static napi_value js_remove(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {NULL};
    if (napi_get_cb_info(env, info, &argc, argv, NULL, NULL) != napi_ok) {
        napi_throw_error(env, NULL, "could not read arguments");
        return NULL;
    }
    require_args(env, 1, argc, "remove(name: string)");
    if (argc < 1) {
        return NULL;
    }
    char *name = copy_string_arg(env, argv[0], NULL);
    if (name == NULL) {
        return NULL;
    }
    int code = kylinkeystore_delete(name);
    zero_free(name, strlen(name));
    if (code != KYLINKEYSTORE_OK) {
        throw_last_error(env, code);
        return NULL;
    }
    return NULL;
}

/* exists(name) -> boolean */
static napi_value js_exists(napi_env env, napi_callback_info info) {
    size_t argc = 1;
    napi_value argv[1] = {NULL};
    if (napi_get_cb_info(env, info, &argc, argv, NULL, NULL) != napi_ok) {
        napi_throw_error(env, NULL, "could not read arguments");
        return NULL;
    }
    require_args(env, 1, argc, "exists(name: string)");
    if (argc < 1) {
        return NULL;
    }
    char *name = copy_string_arg(env, argv[0], NULL);
    if (name == NULL) {
        return NULL;
    }
    int result = kylinkeystore_exists(name);
    zero_free(name, strlen(name));
    if (result < 0) {
        throw_last_error(env, -result);
        return NULL;
    }
    napi_value answer = NULL;
    napi_get_boolean(env, result == 1, &answer);
    return answer;
}

/* backend() -> string (the backend identifier, e.g. "os-keystore") */
static napi_value js_backend(napi_env env, napi_callback_info info) {
    size_t argc = 0;
    if (napi_get_cb_info(env, info, &argc, NULL, NULL, NULL) != napi_ok) {
        napi_throw_error(env, NULL, "could not read arguments");
        return NULL;
    }
    char buf[64];
    int code = kylinkeystore_backend_name(buf, sizeof(buf));
    if (code != KYLINKEYSTORE_OK) {
        throw_last_error(env, code);
        return NULL;
    }
    napi_value result = NULL;
    napi_create_string_utf8(env, buf, NAPI_AUTO_LENGTH, &result);
    return result;
}

/* lastError() -> string (empty when nothing failed on this thread) */
static napi_value js_last_error(napi_env env, napi_callback_info info) {
    size_t argc = 0;
    if (napi_get_cb_info(env, info, &argc, NULL, NULL, NULL) != napi_ok) {
        napi_throw_error(env, NULL, "could not read arguments");
        return NULL;
    }
    char buf[512];
    buf[0] = '\0';
    if (kylinkeystore_last_error(buf, sizeof(buf)) != KYLINKEYSTORE_OK) {
        buf[0] = '\0';
    }
    napi_value result = NULL;
    napi_create_string_utf8(env, buf, NAPI_AUTO_LENGTH, &result);
    return result;
}

static napi_value init(napi_env env, napi_value exports) {
    napi_property_descriptor desc[] = {
        {"set", NULL, js_set, NULL, NULL, NULL, napi_default, NULL},
        {"get", NULL, js_get, NULL, NULL, NULL, napi_default, NULL},
        {"remove", NULL, js_remove, NULL, NULL, NULL, napi_default, NULL},
        {"exists", NULL, js_exists, NULL, NULL, NULL, napi_default, NULL},
        {"backend", NULL, js_backend, NULL, NULL, NULL, napi_default, NULL},
        {"lastError", NULL, js_last_error, NULL, NULL, NULL, napi_default, NULL},
    };
    if (napi_define_properties(env, exports, sizeof(desc) / sizeof(desc[0]), desc) != napi_ok) {
        napi_throw_error(env, NULL, "could not define the KylinKeystore exports");
        return NULL;
    }
    return exports;
}

static napi_module kylinkeystore_module = {
    .nm_version = 1,
    .nm_flags = 0,
    .nm_filename = NULL,
    .nm_register_func = init,
    .nm_modname = "kylinkeystore_arkts",
    .nm_priv = NULL,
    .reserved = {0, 0, 0, 0},
};

__attribute__((constructor)) static void register_kylinkeystore_module(void) {
    napi_module_register(&kylinkeystore_module);
}
