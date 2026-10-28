// End-to-end tests for the C++ wrapper against the real OS keystore.
//
// Build (MSVC, run from wrappers/cpp):  vcvars64.bat &&
//   mkdir %TEMP%\kylinkeystore\cpp-test 2>nul &&
//   cl /nologo /std:c++17 /EHsc /utf-8 /Iinclude /I..\..\core\include
//      /Fe%TEMP%\kylinkeystore\cpp-test\test.exe
//      /Fo%TEMP%\kylinkeystore\cpp-test\test.obj test\test.cpp
// Run the exe with cwd = wrappers/cpp so the library walk-up finds
// target/{debug,release}. Build outputs go to temp, never the repo tree.
// Every test uses a unique secret name and deletes it afterwards.
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <string>

#include "kylinkeystore.hpp"

namespace {

int failures = 0;

#define CHECK(cond)                                                        \
  do {                                                                     \
    if (!(cond)) {                                                         \
      std::printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);          \
      ++failures;                                                          \
    }                                                                      \
  } while (0)

#define CHECK_THROWS_CODE(expr, expected_code)                             \
  do {                                                                     \
    bool threw = false;                                                    \
    try {                                                                  \
      expr;                                                                \
    } catch (const kylinkeystore::Error &error) {                          \
      threw = true;                                                        \
      if (error.code() != (expected_code)) {                               \
        std::printf("FAIL %s:%d: %s -> code '%s' != '%s'\n", __FILE__,     \
                    __LINE__, #expr, error.code().c_str(),                 \
                    (expected_code));                                      \
      }                                                                    \
    }                                                                      \
    if (!threw) {                                                          \
      std::printf("FAIL %s:%d: %s did not throw\n", __FILE__, __LINE__,    \
                  #expr);                                                  \
      ++failures;                                                          \
    }                                                                      \
  } while (0)

std::string unique_name(const char *label) {
  static long counter = 0;
  const auto now = std::chrono::steady_clock::now().time_since_epoch();
  const auto ticks =
      std::chrono::duration_cast<std::chrono::nanoseconds>(now).count();
  return "kylinkeystore.wrapper-cpp.test." + std::string(label) + "." +
         std::to_string(ticks) + "." + std::to_string(++counter);
}

void round_trip() {
  const std::string name = unique_name("round-trip");
  const std::string value = "correct horse battery staple";

  CHECK(!kylinkeystore::exists(name));
  kylinkeystore::set(name, value);
  CHECK(kylinkeystore::exists(name));

  auto secret = kylinkeystore::get(name);
  CHECK(secret.expose() == value);

  kylinkeystore::remove(name);
  CHECK(!kylinkeystore::exists(name));
  CHECK_THROWS_CODE(kylinkeystore::get(name), kylinkeystore::code_not_found());
}

void overwrite() {
  const std::string name = unique_name("overwrite");
  kylinkeystore::set(name, "first");
  kylinkeystore::set(name, "second");
  CHECK(kylinkeystore::get(name).expose() == "second");
  kylinkeystore::remove(name);
}

void missing_get() {
  const std::string name = unique_name("missing");
  CHECK_THROWS_CODE(kylinkeystore::get(name), kylinkeystore::code_not_found());
  CHECK(!kylinkeystore::exists(name));
}

void delete_missing_is_ok() {
  const std::string name = unique_name("delete-missing");
  kylinkeystore::remove(name);
  kylinkeystore::remove(name);
}

void empty_value() {
  const std::string name = unique_name("empty");
  kylinkeystore::set(name, "");
  auto secret = kylinkeystore::get(name);
  CHECK(secret.expose().empty());
  CHECK(secret.empty());
  kylinkeystore::remove(name);
}

void unicode_value() {
  const std::string name = unique_name("unicode");
  const std::string value = "\xE5\xAF\x86\xE9\x92\xA5-"  // 密钥
                            "\xF0\x9F\x94\x91-"          // 🔑
                            "caf\xC3\xA9-\xC3\x9F-"      // café ß
                            "\xE6\x97\xA5\xE6\x9C\xAC\xE8\xAA\x9E";  // 日本語
  kylinkeystore::set(name, value);
  CHECK(kylinkeystore::get(name).expose() == value);
  kylinkeystore::remove(name);
}

void long_value() {
  const std::string name = unique_name("long");
  // Windows Credential Manager rejects secrets around 1400+ bytes, so the
  // cross-language fixture (and this test) stay at 1200. This size forces the
  // get() buffer past its 1024-byte start.
  const std::string value(1200, 'k');
  kylinkeystore::set(name, value);
  CHECK(kylinkeystore::get(name).expose() == value);
  kylinkeystore::remove(name);
}

void embedded_nul_rejected() {
  // Explicit lengths: a std::string built from a plain literal stops at the
  // first NUL, and "\x00b" would greedily parse as U+00B — neither reaches
  // the guard.
  const std::string nul_value(std::string("a\0b", 3));
  const std::string nul_name(std::string("a\0b", 3));
  CHECK_THROWS_CODE(kylinkeystore::set("kylinkeystore.test.nul", nul_value),
                    kylinkeystore::code_invalid_arg());
  CHECK_THROWS_CODE(kylinkeystore::get(nul_name),
                    kylinkeystore::code_invalid_arg());
  CHECK_THROWS_CODE(kylinkeystore::remove(nul_name),
                    kylinkeystore::code_invalid_arg());
  CHECK_THROWS_CODE(kylinkeystore::exists(nul_name),
                    kylinkeystore::code_invalid_arg());
  // The failure message must not contain the attempted value.
  try {
    kylinkeystore::set("kylinkeystore.test.nul",
                       std::string("s3cr3t-value\0", 14));
    CHECK(false);
  } catch (const kylinkeystore::Error &error) {
    CHECK(std::string(error.what()).find("s3cr3t-value") == std::string::npos);
  }
}

void lone_surrogate_rejected() {
  // WTF-8 encoding of U+D800: well-formed bytes for a std::string, but not a
  // Unicode scalar value. Assert the WRAPPER guard fired -- its exact detail
  // text -- rather than just the code: the core rejects the same bytes with
  // the same code, so a code-only check would pass even if the wrapper's own
  // guard were removed.
  const std::string lone("\xED\xA0\x80");
  try {
    kylinkeystore::set("kylinkeystore.test.surrogate", lone);
    CHECK(false);
  } catch (const kylinkeystore::Error &error) {
    CHECK(error.code() == kylinkeystore::code_invalid_utf8());
    CHECK(error.detail().find("input is not valid UTF-8") != std::string::npos);
  }
  CHECK_THROWS_CODE(kylinkeystore::get(lone),
                    kylinkeystore::code_invalid_utf8());
}

void redaction() {
  const std::string name = unique_name("redaction");
  const std::string value = "hunter2-do-not-print";
  kylinkeystore::set(name, value);
  auto secret = kylinkeystore::get(name);
  // No rendering surface exists to check beyond expose(); the point of this
  // test is that Secret offers nothing else: no operator<<, no conversion.
  CHECK(secret.expose() == value);
  kylinkeystore::remove(name);
}

void backend_name() {
  CHECK(kylinkeystore::backend_name() == "os-keystore");
}

}  // namespace

int main() {
  round_trip();
  overwrite();
  missing_get();
  delete_missing_is_ok();
  empty_value();
  unicode_value();
  long_value();
  embedded_nul_rejected();
  lone_surrogate_rejected();
  redaction();
  backend_name();
  if (failures == 0) {
    std::printf("all tests passed\n");
    return 0;
  }
  std::printf("%d check(s) failed\n", failures);
  return 1;
}
