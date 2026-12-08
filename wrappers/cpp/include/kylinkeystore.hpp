/*
 * KylinKeystore C++ wrapper. Header-only RAII glue over the C-ABI core.
 * Do NOT put any storage logic here — the Rust core is the only layer that
 * talks to the OS keystore (see core/include/kylinkeystore.h).
 *
 * The library is loaded at RUNTIME (LoadLibraryW / dlopen) and every entry
 * point is resolved through GetProcAddress / dlsym, so linking this header
 * adds no link-time dependency on the shared library.
 *
 * Library resolution uses only app-owned bundle paths relative to this header,
 * the current directory and their ancestors: `build/<platform>/<config>/{lib,bin}`,
 * `lib/`, `bin/` and `stage/core/lib`. An explicit call-site path passed to
 * `set_library_path` is exclusive. No module-location environment variable,
 * bare name or global system-library search path is consulted.
 *
 * Secret values live in kylinkeystore::Secret, whose expose() is the only
 * reader; there is no implicit conversion and no operator<< for it.
 */
#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <system_error>
#include <utility>
#include <vector>

#include "kylinkeystore.h"

#if defined(_WIN32)
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#else
#include <dlfcn.h>
#endif

namespace kylinkeystore {

namespace detail {

// Signatures are taken from the C header itself so the wrapper cannot drift
// from the contract.
using SetFn = decltype(&::kylinkeystore_set);
using GetFn = decltype(&::kylinkeystore_get);
using DeleteFn = decltype(&::kylinkeystore_delete);
using ExistsFn = decltype(&::kylinkeystore_exists);
using BackendNameFn = decltype(&::kylinkeystore_backend_name);
using LastErrorFn = decltype(&::kylinkeystore_last_error);

// The get() output buffer starts here and doubles up to kMaxBytes when the
// core reports KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL. No real secret is 16 MiB.
constexpr std::size_t kInitialBuffer = 1024;
constexpr std::size_t kMaxBytes = 16u << 20;

}  // namespace detail

// Stable error codes shared with every KylinKeystore wrapper.
inline const char *code_invalid_arg() { return "invalid_arg"; }
inline const char *code_invalid_utf8() { return "invalid_utf8"; }
inline const char *code_not_found() { return "not_found"; }
inline const char *code_buffer_too_small() { return "buffer_too_small"; }
inline const char *code_backend_unavailable() { return "backend_unavailable"; }
inline const char *code_access_denied() { return "access_denied"; }
inline const char *code_not_utf8() { return "not_utf8"; }
inline const char *code_other() { return "other"; }

// C return code -> stable, language-neutral code name.
inline const char *code_name(int code) {
  switch (code) {
    case KYLINKEYSTORE_ERR_NULL_ARG: return code_invalid_arg();
    case KYLINKEYSTORE_ERR_INVALID_UTF8: return code_invalid_utf8();
    case KYLINKEYSTORE_ERR_NOT_FOUND: return code_not_found();
    case KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL: return code_buffer_too_small();
    case KYLINKEYSTORE_ERR_BACKEND_UNAVAILABLE: return code_backend_unavailable();
    case KYLINKEYSTORE_ERR_ACCESS_DENIED: return code_access_denied();
    case KYLINKEYSTORE_ERR_NOT_UTF8: return code_not_utf8();
    case KYLINKEYSTORE_ERR_OTHER: return code_other();
    default: return code_other();
  }
}

/*
 * A wrapper-level failure with a stable, language-neutral code().
 * detail() (when present) is the core's thread-local last-error text, which
 * names the secret and the failure kind — never a secret value.
 */
class Error : public std::runtime_error {
 public:
  Error(std::string code, std::string op, std::string detail)
      : std::runtime_error(build_message(code, op, detail)),
        code_(std::move(code)),
        op_(std::move(op)),
        detail_(std::move(detail)) {}

  const std::string &code() const { return code_; }
  const std::string &op() const { return op_; }
  const std::string &detail() const { return detail_; }

 private:
  static std::string build_message(const std::string &code,
                                   const std::string &op,
                                   const std::string &detail) {
    std::string message = "kylinkeystore " + op + ": " + code;
    if (!detail.empty()) message += ": " + detail;
    return message;
  }

  std::string code_;
  std::string op_;
  std::string detail_;
};

/*
 * A secret value read from the OS keystore.
 * The value has no implicit conversion, no operator<<, and no serializer —
 * expose() is the only reader. Never log, print, or serialize its output.
 */
class Secret {
 public:
  explicit Secret(std::string value) : value_(std::move(value)) {}

  const std::string &expose() const { return value_; }
  bool empty() const { return value_.empty(); }

  Secret(const Secret &) = default;
  Secret &operator=(const Secret &) = default;

 private:
  std::string value_;
};

namespace detail {

inline std::string library_name() {
#if defined(_WIN32)
  return "kylinkeystore.dll";
#elif defined(__APPLE__)
  return "libkylinkeystore.dylib";
#else
  return "libkylinkeystore.so";
#endif
}

inline std::filesystem::path explicit_library_path;
inline std::string resolve_error;

inline void reset_library_cache(const std::filesystem::path &path);

/// Set an exclusive call-site path. A wrong path never falls back.
inline void set_library_path(const std::string &path) {
  reset_library_cache(path);
}

inline std::vector<std::filesystem::path> bundle_roots() {
  namespace fs = std::filesystem;
  std::vector<fs::path> roots;
  auto add_ancestors = [&](const fs::path &start) {
    std::error_code ec;
    fs::path current = fs::absolute(start, ec);
    if (ec) return;
    for (int depth = 0; depth < 8; ++depth) {
      if (std::find(roots.begin(), roots.end(), current) == roots.end()) {
        roots.push_back(current);
      }
      fs::path parent = current.parent_path();
      if (parent == current || parent.empty()) break;
      current = std::move(parent);
    }
  };
  add_ancestors(fs::path(__FILE__).parent_path());
  add_ancestors(fs::path("."));
  return roots;
}

inline std::vector<std::filesystem::path> bundle_candidates(
    const std::string &name) {
  namespace fs = std::filesystem;
  std::vector<fs::path> candidates;
  for (const fs::path &root : bundle_roots()) {
    fs::path build = root / "build";
    std::error_code ec;
    if (fs::is_directory(build, ec)) {
      for (const auto &platform : fs::directory_iterator(build, ec)) {
        if (!platform.is_directory()) continue;
        std::error_code config_ec;
        for (const auto &config : fs::directory_iterator(platform.path(), config_ec)) {
          if (!config.is_directory()) continue;
          candidates.push_back(config.path() / "lib" / name);
          candidates.push_back(config.path() / "bin" / name);
        }
      }
    }
    candidates.push_back(root / "lib" / name);
    candidates.push_back(root / "bin" / name);
    candidates.push_back(root / "stage" / "core" / "lib" / name);
  }
  return candidates;
}

// The resolved path stays a filesystem::path end to end: on Windows that is
// the native wide string, so a non-ASCII checkout path reaches LoadLibraryW
// without a lossy narrow round-trip.
inline std::filesystem::path resolve_path() {
  namespace fs = std::filesystem;
  resolve_error.clear();
  const std::string name = library_name();
  if (!explicit_library_path.empty()) {
    std::error_code ec;
    if (fs::is_regular_file(explicit_library_path, ec)) {
      return explicit_library_path;
    }
    resolve_error = "native module kylinkeystore-core (" + name +
                    ") not found at explicit path " + explicit_library_path.string() +
                    "; no fallback is attempted";
    return {};
  }
  for (const fs::path &candidate : bundle_candidates(name)) {
    std::error_code ec;
    if (fs::is_regular_file(candidate, ec)) return candidate;
  }
  std::string searched;
  for (const fs::path &candidate : bundle_candidates(name)) {
    if (!searched.empty()) searched += ", ";
    searched += candidate.string();
  }
  resolve_error = "native module kylinkeystore-core (" + name +
                  ") is missing from the app-owned bundle. Stage it with a build "
                  "or pass an explicit path to set_library_path; no environment "
                  "or global system-library fallback is attempted. Searched: " + searched;
  return {};
}

// Wipe a buffer that held (or may have held) value bytes. Not elided.
inline void wipe(void *ptr, std::size_t size) {
  volatile unsigned char *p = static_cast<volatile unsigned char *>(ptr);
  for (std::size_t i = 0; i < size; ++i) p[i] = 0;
}

// Minimal UTF-8 validation so a bad argument is rejected with the same
// stable code every other wrapper uses, before the keystore is touched.
inline bool valid_utf8(const std::string &text) {
  const auto *bytes = reinterpret_cast<const unsigned char *>(text.data());
  std::size_t i = 0;
  while (i < text.size()) {
    unsigned char lead = bytes[i];
    std::size_t extra;
    unsigned int min;
    unsigned int cp;
    if (lead < 0x80) { i += 1; continue; }
    else if ((lead & 0xE0) == 0xC0) { extra = 1; min = 0x80; cp = lead & 0x1F; }
    else if ((lead & 0xF0) == 0xE0) { extra = 2; min = 0x800; cp = lead & 0x0F; }
    else if ((lead & 0xF8) == 0xF0) { extra = 3; min = 0x10000; cp = lead & 0x07; }
    else return false;
    if (i + extra >= text.size()) return false;  // truncated sequence
    for (std::size_t k = 1; k <= extra; ++k) {
      unsigned char cont = bytes[i + k];
      if ((cont & 0xC0) != 0x80) return false;
      cp = (cp << 6) | (cont & 0x3F);
    }
    if (cp < min) return false;                      // overlong encoding
    if (cp > 0x10FFFF) return false;                 // out of range
    if (cp >= 0xD800 && cp <= 0xDFFF) return false;  // surrogate half
    i += extra + 1;
  }
  return true;
}

// Reject an argument the C ABI cannot carry (NUL-terminated) or that is not
// valid UTF-8. Both raise the same codes as every other wrapper.
inline void guard(const std::string &text, const char *op) {
  if (text.find('\0') != std::string::npos) {
    throw Error(code_invalid_arg(), op, "embedded NUL byte");
  }
  if (!valid_utf8(text)) {
    throw Error(code_invalid_utf8(), op, "input is not valid UTF-8");
  }
}

struct Library {
#if defined(_WIN32)
  HMODULE handle = nullptr;
#else
  void *handle = nullptr;
#endif
  SetFn set = nullptr;
  GetFn get = nullptr;
  DeleteFn del = nullptr;
  ExistsFn exists = nullptr;
  BackendNameFn backend_name = nullptr;
  LastErrorFn last_error = nullptr;

  bool loaded() const { return handle != nullptr; }

  void unload() {
    if (!handle) return;
#if defined(_WIN32)
    FreeLibrary(handle);
#else
    dlclose(handle);
#endif
    handle = nullptr;
  }
};

// Loaded on first use; a failure is reported by every API call as
// backend_unavailable rather than at static-init time. The shared cache keeps
// an explicit call-site path effective after a failure and lets a reset drop
// the cache without invalidating a library another thread is still using.
inline std::mutex library_mutex;
inline std::shared_ptr<Library> cached_library;

inline void reset_library_cache(const std::filesystem::path &path) {
  std::lock_guard<std::mutex> guard(library_mutex);
  explicit_library_path = path;
  cached_library.reset();
  resolve_error.clear();
}

inline std::shared_ptr<Library> library(std::string *load_error = nullptr) {
  std::lock_guard<std::mutex> guard(library_mutex);
  if (!cached_library) {
    Library out;
    const std::filesystem::path path = resolve_path();
    if (!path.empty()) {
      const std::string failure = "load " + path.string() +
#if defined(_WIN32)
          ": LoadLibraryW failed";
#else
          ": dlopen failed";
#endif
#if defined(_WIN32)
      // Native wide string end to end — non-ASCII checkout paths load fine
      // (matches the Node addon's UTF-8 -> LoadLibraryW handling).
      out.handle = LoadLibraryW(path.c_str());
      if (out.handle) {
        auto symbol = [&](const char *name) {
          return reinterpret_cast<void *>(GetProcAddress(out.handle, name));
        };
#else
      out.handle = dlopen(path.c_str(), RTLD_NOW | RTLD_LOCAL);
      if (out.handle) {
        auto symbol = [&](const char *name) { return dlsym(out.handle, name); };
#endif
        out.set = reinterpret_cast<SetFn>(symbol("kylinkeystore_set"));
        out.get = reinterpret_cast<GetFn>(symbol("kylinkeystore_get"));
        out.del = reinterpret_cast<DeleteFn>(symbol("kylinkeystore_delete"));
        out.exists = reinterpret_cast<ExistsFn>(symbol("kylinkeystore_exists"));
        out.backend_name =
            reinterpret_cast<BackendNameFn>(symbol("kylinkeystore_backend_name"));
        out.last_error =
            reinterpret_cast<LastErrorFn>(symbol("kylinkeystore_last_error"));
        if (!out.set || !out.get || !out.del || !out.exists || !out.backend_name ||
            !out.last_error) {
          out.unload();
          resolve_error = failure;
        }
      } else {
        resolve_error = failure;
      }
    }
    cached_library = std::shared_ptr<Library>(
        new Library(std::move(out)), [](Library *entry) {
          entry->unload();
          delete entry;
        });
  }
  if (load_error) *load_error = resolve_error;
  return cached_library;
}

inline std::shared_ptr<Library> require() {
  std::string error;
  std::shared_ptr<Library> lib = library(&error);
  if (!lib->loaded()) {
    throw Error(code_backend_unavailable(), "load", error);
  }
  return lib;
}

// Fetch the thread-local detail text after a failed call on this thread.
// The text never contains a secret value (core contract).
inline std::string last_error(const Library &lib) {
  if (!lib.last_error) return "";
  char buf[512] = {0};
  if (lib.last_error(buf, sizeof(buf)) != KYLINKEYSTORE_OK) return "";
  return std::string(buf);
}

inline Error make_error(const Library &lib, const char *op, int code) {
  return Error(code_name(code), op, last_error(lib));
}

}  // namespace detail

// Store (or overwrite) `value` under `name`.
inline void set(const std::string &name, const std::string &value) {
  detail::guard(name, "set");
  detail::guard(value, "set");
  auto lib = detail::require();
  int code = lib->set(name.c_str(), value.c_str());
  if (code != KYLINKEYSTORE_OK) throw detail::make_error(*lib, "set", code);
}

/*
 * Read the secret stored under `name`.
 * Throws Error with code()==not_found when the entry does not exist.
 */
inline Secret get(const std::string &name) {
  detail::guard(name, "get");
  auto lib = detail::require();
  std::size_t cap = detail::kInitialBuffer;
  std::vector<char> buffer(cap);
  while (true) {
    std::size_t out_len = 0;
    int code = lib->get(name.c_str(), buffer.data(), buffer.size(), &out_len);
    if (code == KYLINKEYSTORE_OK) {
      std::string value(buffer.data(), out_len);
      detail::wipe(buffer.data(), buffer.size());
      return Secret(std::move(value));
    }
    if (code != KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL ||
        buffer.size() >= detail::kMaxBytes) {
      detail::wipe(buffer.data(), buffer.size());
      throw detail::make_error(*lib, "get", code);
    }
    detail::wipe(buffer.data(), buffer.size());
    cap = buffer.size() * 2 > detail::kMaxBytes ? detail::kMaxBytes
                                                : buffer.size() * 2;
    buffer.assign(cap, '\0');
  }
}

// Delete the secret stored under `name`. A missing entry is not an error.
inline void remove(const std::string &name) {
  detail::guard(name, "delete");
  auto lib = detail::require();
  int code = lib->del(name.c_str());
  if (code != KYLINKEYSTORE_OK) throw detail::make_error(*lib, "delete", code);
}

// Whether `name` is stored in the keystore.
inline bool exists(const std::string &name) {
  detail::guard(name, "exists");
  auto lib = detail::require();
  int result = lib->exists(name.c_str());
  if (result == 1) return true;
  if (result == 0) return false;
  // The core returns a NEGATED error code for keystore failures.
  throw detail::make_error(*lib, "exists", -result);
}

// The backend identifier, e.g. "os-keystore".
inline std::string backend_name() {
  auto lib = detail::require();
  std::size_t cap = 64;
  std::vector<char> buffer(cap);
  while (true) {
    int code = lib->backend_name(buffer.data(), buffer.size());
    if (code == KYLINKEYSTORE_OK) {
      std::string value(buffer.data());
      detail::wipe(buffer.data(), buffer.size());
      return value;
    }
    if (code != KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL ||
        buffer.size() >= detail::kMaxBytes) {
      detail::wipe(buffer.data(), buffer.size());
      throw detail::make_error(*lib, "backend_name", code);
    }
    detail::wipe(buffer.data(), buffer.size());
    cap = buffer.size() * 2;
    buffer.assign(cap, '\0');
  }
}

}  // namespace kylinkeystore
