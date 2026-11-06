//go:build linux || darwin || freebsd || openbsd || netbsd || dragonfly || solaris || android

package kylinkeystore

/*
#cgo linux LDFLAGS: -ldl
#include <dlfcn.h>
#include <stddef.h>
#include <stdlib.h>

typedef int (*ks_set_fn)(const char *, const char *);
typedef int (*ks_get_fn)(const char *, char *, size_t, size_t *);
typedef int (*ks_delete_fn)(const char *);
typedef int (*ks_exists_fn)(const char *);
typedef int (*ks_backend_name_fn)(char *, size_t);

static void *ks_handle = NULL;
static ks_set_fn ks_set_ptr = NULL;
static ks_get_fn ks_get_ptr = NULL;
static ks_delete_fn ks_delete_ptr = NULL;
static ks_exists_fn ks_exists_ptr = NULL;
static ks_backend_name_fn ks_backend_name_ptr = NULL;

static int ks_open(const char *path) {
	ks_handle = dlopen(path, RTLD_NOW | RTLD_LOCAL);
	if (ks_handle == NULL) {
		return 0;
	}
	ks_set_ptr = (ks_set_fn)dlsym(ks_handle, "kylinkeystore_set");
	ks_get_ptr = (ks_get_fn)dlsym(ks_handle, "kylinkeystore_get");
	ks_delete_ptr = (ks_delete_fn)dlsym(ks_handle, "kylinkeystore_delete");
	ks_exists_ptr = (ks_exists_fn)dlsym(ks_handle, "kylinkeystore_exists");
	ks_backend_name_ptr = (ks_backend_name_fn)dlsym(ks_handle, "kylinkeystore_backend_name");
	return ks_set_ptr != NULL && ks_get_ptr != NULL && ks_delete_ptr != NULL &&
	       ks_exists_ptr != NULL && ks_backend_name_ptr != NULL;
}

static const char *ks_error(void) {
	const char *e = dlerror();
	return e != NULL ? e : "unknown loader error";
}

static int ks_call_set(const char *name, const char *value) {
	return ks_set_ptr(name, value);
}

static int ks_call_get(const char *name, char *buf, size_t cap, size_t *len) {
	return ks_get_ptr(name, buf, cap, len);
}

static int ks_call_delete(const char *name) {
	return ks_delete_ptr(name);
}

static int ks_call_exists(const char *name) {
	return ks_exists_ptr(name);
}

static int ks_call_backend_name(char *buf, size_t cap) {
	return ks_backend_name_ptr(buf, cap);
}
*/
import "C"

import (
	"fmt"
	"unsafe"
)

// unixABI resolves the C ABI at runtime with dlopen/dlsym, so the library is
// not a link-time dependency and KYLINKEYSTORE_LIB / KYLINKEYSTORE_DIR work on
// Unix exactly as they do on Windows.
type unixABI struct{}

// loadCgoABI is the cgo/dlopen loader. abi_dispatch_unix.go calls it first and
// falls back to loadPureGoABI, because a CGO_ENABLED=0 build cannot compile
// this file at all and a cgo build may be missing the shared library.
func loadCgoABI() (abi, error) {
	path := libraryPath()
	cpath := C.CString(path)
	defer C.free(unsafe.Pointer(cpath))
	if C.ks_open(cpath) == 0 {
		return nil, fmt.Errorf("load %s: %s", path, C.GoString(C.ks_error()))
	}
	return &unixABI{}, nil
}

func (a *unixABI) set(name, value string) int {
	cn := C.CString(name)
	cv := C.CString(value)
	defer C.free(unsafe.Pointer(cn))
	defer C.free(unsafe.Pointer(cv))
	return int(C.ks_call_set(cn, cv))
}

func (a *unixABI) get(name string, buf []byte) (int, int) {
	cn := C.CString(name)
	defer C.free(unsafe.Pointer(cn))
	var n C.size_t
	code := C.ks_call_get(cn, (*C.char)(unsafe.Pointer(&buf[0])), C.size_t(len(buf)), &n)
	return int(code), int(n)
}

func (a *unixABI) delete(name string) int {
	cn := C.CString(name)
	defer C.free(unsafe.Pointer(cn))
	return int(C.ks_call_delete(cn))
}

func (a *unixABI) exists(name string) int {
	cn := C.CString(name)
	defer C.free(unsafe.Pointer(cn))
	return int(C.ks_call_exists(cn))
}

func (a *unixABI) backendName(buf []byte) int {
	return int(C.ks_call_backend_name((*C.char)(unsafe.Pointer(&buf[0])), C.size_t(len(buf))))
}
