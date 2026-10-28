/*
 * KylinKeystore Node.js native addon -- raw N-API (node_api.h), C only.
 *
 * Deliberately dependency-free: no node-addon-api, no npm install. The addon
 * exposes the C ABI verbatim (codes 0..8, negated for exists) and loads the
 * KylinKeystore core library at RUNTIME from the path JavaScript resolves with
 * the shared library-resolution contract. JS owns all value conversion; this
 * file owns only: load -> call -> copy the caller-buffer bytes out.
 *
 * Buffer contract (core/include/kylinkeystore.h): out_cap >= len + 1, the NUL
 * terminator is always written but not counted in out_len; the caller wipes
 * its buffer after use -- done here before every free.
 */
#include <node_api.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
typedef HMODULE ks_handle;
#else
#include <dlfcn.h>
typedef void *ks_handle;
#endif

/* C-ABI signatures (core/include/kylinkeystore.h). */
typedef int (*ks_set_fn)(const char *, const char *);
typedef int (*ks_get_fn)(const char *, char *, size_t, size_t *);
typedef int (*ks_delete_fn)(const char *);
typedef int (*ks_exists_fn)(const char *);
typedef int (*ks_backend_name_fn)(char *, size_t);
typedef int (*ks_last_error_fn)(char *, size_t);

#define KS_INITIAL_BUFFER 1024u
#define KS_MAX_BYTES (16u << 20)

static struct {
  ks_handle handle;
  ks_set_fn set;
  ks_get_fn get;
  ks_delete_fn del;
  ks_exists_fn exists;
  ks_backend_name_fn backend_name;
  ks_last_error_fn last_error;
} g_lib;

static char g_load_error[512];

/* Not elided: buffers here hold (or may have held) value bytes. */
static void wipe(void *ptr, size_t size) {
  volatile unsigned char *p = (volatile unsigned char *)ptr;
  for (size_t i = 0; i < size; i++) p[i] = 0;
}

static napi_value int_result(napi_env env, int code) {
  napi_value v;
  napi_create_int32(env, code, &v);
  return v;
}

/* Read a Buffer argument as char* (JS guarantees the NUL terminator). */
static const char *buffer_arg(napi_env env, napi_value arg, size_t *len) {
  bool is_buffer = false;
  if (napi_is_buffer(env, arg, &is_buffer) != napi_ok || !is_buffer) {
    napi_throw_type_error(env, NULL, "expected a Buffer argument");
    return NULL;
  }
  void *data = NULL;
  if (napi_get_buffer_info(env, arg, &data, len) != napi_ok) {
    napi_throw_error(env, NULL, "unreadable Buffer argument");
    return NULL;
  }
  if (*len == 0 || ((const char *)data)[*len - 1] != '\0') {
    napi_throw_type_error(env, NULL, "Buffer argument is not NUL-terminated");
    return NULL;
  }
  return (const char *)data;
}

/* open(path) -> undefined; throws on failure (JS maps it to backend_unavailable). */
static napi_value ks_open(napi_env env, napi_callback_info info) {
  size_t argc = 1;
  napi_value argv[1];
  napi_get_cb_info(env, info, &argc, argv, NULL, NULL);
  if (argc < 1) {
    napi_throw_error(env, NULL, "open(path) needs a path");
    return NULL;
  }
  size_t path_len = 0;
  const char *path = buffer_arg(env, argv[0], &path_len);
  if (path == NULL) return NULL;

  if (g_lib.handle) return NULL; /* already loaded: idempotent */

#ifdef _WIN32
  int wide_len = MultiByteToWideChar(CP_UTF8, 0, path, (int)path_len, NULL, 0);
  wchar_t *wide = (wchar_t *)malloc((size_t)wide_len * sizeof(wchar_t));
  if (wide == NULL) {
    napi_throw_error(env, NULL, "out of memory");
    return NULL;
  }
  MultiByteToWideChar(CP_UTF8, 0, path, (int)path_len, wide, wide_len);
  g_lib.handle = LoadLibraryW(wide);
  free(wide);
  if (g_lib.handle == NULL) {
    snprintf(g_load_error, sizeof(g_load_error),
             "load %s: LoadLibraryW failed (error %lu)", path,
             (unsigned long)GetLastError());
    napi_throw_error(env, NULL, g_load_error);
    return NULL;
  }
  g_lib.set = (ks_set_fn)(void *)GetProcAddress(g_lib.handle, "kylinkeystore_set");
  g_lib.get = (ks_get_fn)(void *)GetProcAddress(g_lib.handle, "kylinkeystore_get");
  g_lib.del = (ks_delete_fn)(void *)GetProcAddress(g_lib.handle, "kylinkeystore_delete");
  g_lib.exists = (ks_exists_fn)(void *)GetProcAddress(g_lib.handle, "kylinkeystore_exists");
  g_lib.backend_name =
      (ks_backend_name_fn)(void *)GetProcAddress(g_lib.handle, "kylinkeystore_backend_name");
  g_lib.last_error =
      (ks_last_error_fn)(void *)GetProcAddress(g_lib.handle, "kylinkeystore_last_error");
#else
  g_lib.handle = dlopen(path, RTLD_NOW | RTLD_LOCAL);
  if (g_lib.handle == NULL) {
    const char *dl = dlerror();
    snprintf(g_load_error, sizeof(g_load_error), "load %s: %s", path,
             dl ? dl : "dlopen failed");
    napi_throw_error(env, NULL, g_load_error);
    return NULL;
  }
  g_lib.set = (ks_set_fn)dlsym(g_lib.handle, "kylinkeystore_set");
  g_lib.get = (ks_get_fn)dlsym(g_lib.handle, "kylinkeystore_get");
  g_lib.del = (ks_delete_fn)dlsym(g_lib.handle, "kylinkeystore_delete");
  g_lib.exists = (ks_exists_fn)dlsym(g_lib.handle, "kylinkeystore_exists");
  g_lib.backend_name = (ks_backend_name_fn)dlsym(g_lib.handle, "kylinkeystore_backend_name");
  g_lib.last_error = (ks_last_error_fn)dlsym(g_lib.handle, "kylinkeystore_last_error");
#endif

  if (!g_lib.set || !g_lib.get || !g_lib.del || !g_lib.exists ||
      !g_lib.backend_name || !g_lib.last_error) {
    snprintf(g_load_error, sizeof(g_load_error),
             "load %s: required symbol missing", path);
#ifdef _WIN32
    FreeLibrary(g_lib.handle);
#else
    dlclose(g_lib.handle);
#endif
    memset(&g_lib, 0, sizeof(g_lib));
    napi_throw_error(env, NULL, g_load_error);
    return NULL;
  }
  return NULL;
}

/* set(nameBuf, valueBuf) -> code */
static napi_value ks_set(napi_env env, napi_callback_info info) {
  size_t argc = 2;
  napi_value argv[2];
  napi_get_cb_info(env, info, &argc, argv, NULL, NULL);
  if (argc < 2) {
    napi_throw_type_error(env, NULL, "set(name, value) needs two Buffers");
    return NULL;
  }
  size_t name_len = 0, value_len = 0;
  const char *name = buffer_arg(env, argv[0], &name_len);
  const char *value = buffer_arg(env, argv[1], &value_len);
  if (name == NULL || value == NULL) return NULL;
  if (!g_lib.set) {
    napi_throw_error(env, NULL, "keystore library not loaded");
    return NULL;
  }
  return int_result(env, g_lib.set(name, value));
}

/* get(nameBuf) -> { code:int, value:Buffer|null } (buffer doubling in C) */
static napi_value ks_get(napi_env env, napi_callback_info info) {
  size_t argc = 1;
  napi_value argv[1];
  napi_get_cb_info(env, info, &argc, argv, NULL, NULL);
  if (argc < 1) {
    napi_throw_type_error(env, NULL, "missing Buffer argument");
    return NULL;
  }
  size_t name_len = 0;
  const char *name = buffer_arg(env, argv[0], &name_len);
  if (name == NULL) return NULL;
  if (!g_lib.get) {
    napi_throw_error(env, NULL, "keystore library not loaded");
    return NULL;
  }

  size_t cap = KS_INITIAL_BUFFER;
  char *buf = (char *)malloc(cap);
  if (buf == NULL) {
    napi_throw_error(env, NULL, "out of memory");
    return NULL;
  }
  int code = -1;
  size_t out_len = 0;
  while (1) {
    memset(buf, 0, cap);
    code = g_lib.get(name, buf, cap, &out_len);
    if (code == 0) break;
    if (code != 4 /* KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL */ || cap >= KS_MAX_BYTES) {
      break;
    }
    wipe(buf, cap); /* old capacity -- zeroed before growing */
    cap = cap * 2 > KS_MAX_BYTES ? KS_MAX_BYTES : cap * 2;
    char *grown = (char *)realloc(buf, cap);
    if (grown == NULL) {
      /* buf still refers to the OLD allocation, already wiped above; wiping
       * `cap` bytes here would overrun it. */
      free(buf);
      napi_throw_error(env, NULL, "out of memory");
      return NULL;
    }
    buf = grown;
  }

  napi_value result, js_code, js_value;
  napi_create_object(env, &result);
  napi_create_int32(env, code, &js_code);
  napi_set_named_property(env, result, "code", js_code);
  if (code == 0) {
    napi_value buffer;
    /* Copy out, then wipe our buffer: values never outlive this call. */
    if (napi_create_buffer_copy(env, out_len, buf, NULL, &buffer) != napi_ok) {
      wipe(buf, cap);
      free(buf);
      napi_throw_error(env, NULL, "out of memory");
      return NULL;
    }
    napi_set_named_property(env, result, "value", buffer);
  } else {
    napi_get_null(env, &js_value);
    napi_set_named_property(env, result, "value", js_value);
  }
  wipe(buf, cap);
  free(buf);
  return result;
}

/* delete(nameBuf) -> code (a missing entry is not an error in the core) */
static napi_value ks_delete(napi_env env, napi_callback_info info) {
  size_t argc = 1;
  napi_value argv[1];
  napi_get_cb_info(env, info, &argc, argv, NULL, NULL);
  if (argc < 1) {
    napi_throw_type_error(env, NULL, "missing Buffer argument");
    return NULL;
  }
  size_t name_len = 0;
  const char *name = buffer_arg(env, argv[0], &name_len);
  if (name == NULL) return NULL;
  if (!g_lib.del) {
    napi_throw_error(env, NULL, "keystore library not loaded");
    return NULL;
  }
  return int_result(env, g_lib.del(name));
}

/* exists(nameBuf) -> 1 | 0 | NEGATED code */
static napi_value ks_exists(napi_env env, napi_callback_info info) {
  size_t argc = 1;
  napi_value argv[1];
  napi_get_cb_info(env, info, &argc, argv, NULL, NULL);
  if (argc < 1) {
    napi_throw_type_error(env, NULL, "missing Buffer argument");
    return NULL;
  }
  size_t name_len = 0;
  const char *name = buffer_arg(env, argv[0], &name_len);
  if (name == NULL) return NULL;
  if (!g_lib.exists) {
    napi_throw_error(env, NULL, "keystore library not loaded");
    return NULL;
  }
  return int_result(env, g_lib.exists(name));
}

/* backendName() -> { code:int, value:string|null } */
static napi_value ks_backend_name(napi_env env, napi_callback_info info) {
  (void)info;
  if (!g_lib.backend_name) {
    napi_throw_error(env, NULL, "keystore library not loaded");
    return NULL;
  }
  /* Same doubling contract as get(): start small, grow on code 4 up to
   * KS_MAX_BYTES, wipe before every free. */
  size_t cap = 64;
  char *buf = (char *)malloc(cap);
  if (buf == NULL) {
    napi_throw_error(env, NULL, "out of memory");
    return NULL;
  }
  int code = -1;
  while (1) {
    memset(buf, 0, cap);
    code = g_lib.backend_name(buf, cap);
    if (code == 0) break;
    if (code != 4 /* KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL */ || cap >= KS_MAX_BYTES) {
      break;
    }
    wipe(buf, cap); /* old capacity -- zeroed before growing */
    cap = cap * 2 > KS_MAX_BYTES ? KS_MAX_BYTES : cap * 2;
    char *grown = (char *)realloc(buf, cap);
    if (grown == NULL) {
      /* buf still refers to the OLD allocation, already wiped above. */
      free(buf);
      napi_throw_error(env, NULL, "out of memory");
      return NULL;
    }
    buf = grown;
  }
  napi_value result, js_code, js_value;
  napi_create_object(env, &result);
  napi_create_int32(env, code, &js_code);
  napi_set_named_property(env, result, "code", js_code);
  if (code == 0) {
    napi_create_string_utf8(env, buf, NAPI_AUTO_LENGTH, &js_value);
  } else {
    napi_get_null(env, &js_value);
  }
  napi_set_named_property(env, result, "value", js_value);
  wipe(buf, cap);
  free(buf);
  return result;
}

/* lastError() -> string (thread-local detail; never contains a value) */
static napi_value ks_last_error(napi_env env, napi_callback_info info) {
  (void)info;
  napi_value out;
  char buf[512];
  memset(buf, 0, sizeof(buf));
  if (g_lib.last_error && g_lib.last_error(buf, sizeof(buf)) == 0 &&
      buf[0] != '\0') {
    napi_create_string_utf8(env, buf, NAPI_AUTO_LENGTH, &out);
  } else {
    napi_create_string_utf8(env, "", NAPI_AUTO_LENGTH, &out);
  }
  wipe(buf, sizeof(buf));
  return out;
}

static napi_value init(napi_env env, napi_value exports) {
  const struct {
    const char *name;
    napi_callback fn;
  } kExports[] = {
      {"open", ks_open},         {"set", ks_set},
      {"get", ks_get},           {"delete", ks_delete},
      {"exists", ks_exists},     {"backendName", ks_backend_name},
      {"lastError", ks_last_error},
  };
  for (size_t i = 0; i < sizeof(kExports) / sizeof(kExports[0]); i++) {
    napi_value fn;
    napi_create_function(env, kExports[i].name, NAPI_AUTO_LENGTH,
                         kExports[i].fn, NULL, &fn);
    napi_set_named_property(env, exports, kExports[i].name, fn);
  }
  return exports;
}

NAPI_MODULE(NODE_GYP_MODULE_NAME, init)
