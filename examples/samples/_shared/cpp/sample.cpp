/*
 * KylinKeystore desktop sample — CLI + in-process self-test (C++).
 *
 * Shared by `sampleMacCppTest`, `sampleWinCppTest` and `sampleLinuxCppTest`; each
 * sample folder carries a thin `main.cpp` that includes this file (see
 * examples/samples/README.md).
 *
 * CLI contract (plan §3.1/§3.2):
 *   --self-test        E2E-01..E2E-10 + E2E-14/15 in process; 13/16/17/18 are
 *                      skipped with the harness that owns them
 *   --backend          print the backend identifier
 *   --set <name>       store the value read from stdin (never argv)
 *   --get <name>       print `size=<bytes> sha256=<prefix>` only
 *   --delete <name>    delete (missing is not an error)
 *   --exists <name>    print `exists=true|false`
 *
 * Exit codes: 0 pass, 1 assertion/operation failure, 2 core library not
 * loadable, 3 backend unavailable. Values never reach argv or the output.
 *
 * Build input: the packaged core slice (`include/kylinkeystore.h`) + the
 * header-only C++ wrapper (`wrappers/cpp/include/kylinkeystore.hpp`), never
 * the repo's `core/src`.
 */

// The C++ wrapper includes <windows.h> on Windows, which defines `min`/`max`
// macros that break `std::min`. Keep the standard algorithms usable.
#ifndef NOMINMAX
#define NOMINMAX
#endif

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <functional>
#include <iostream>
#include <random>
#include <string>
#include <type_traits>
#include <vector>

#include "kylinkeystore.hpp"

namespace {

const char *kMask = "****";
const char *kSentinel = "sentinel-do-not-print-7f3a";
const std::string kLongValue(1200, 'k');
// 密钥-🔑-café-ß-日本語 (UTF-8 bytes spelled out so the sample needs no UTF-8
// source-file support from the compiler).
const std::string kUnicodeValue =
    "\xe5\xaf\x86\xe9\x92\xa5-\xf0\x9f\x94\x91-caf\xc3\xa9-\xc3\x9f-"
    "\xe6\x97\xa5\xe6\x9c\xac\xe8\xaa\x9e";

const char *kUsage =
    "usage: sample --self-test | --backend | --set <name> (value on stdin) | "
    "--get <name> | --delete <name> | --exists <name>";

// A case this single-process CLI cannot run; `reason` names its owner.
struct Skip {
  std::string reason;
};

// A failed sample assertion.
struct Failure {
  std::string reason;
};

// Streaming a Secret is a compile-time error in the wrapper (E2E-14), so the
// trait must be false.
template <typename T, typename = void>
struct is_streamable : std::false_type {};

template <typename T>
struct is_streamable<
    T, std::void_t<decltype(std::declval<std::ostream &>()
                            << std::declval<const T &>())>> : std::true_type {};

// ---------------------------------------------------------------------------
// SHA-256 (the `--get` contract prints size + digest, never the value).
// ---------------------------------------------------------------------------

class Sha256 {
 public:
  Sha256() { reset(); }

  void update(const void *data, std::size_t length) {
    const unsigned char *bytes = static_cast<const unsigned char *>(data);
    total_ += static_cast<std::uint64_t>(length);
    while (length > 0) {
      std::size_t take = std::min(length, sizeof(buffer_) - used_);
      std::memcpy(buffer_ + used_, bytes, take);
      used_ += take;
      bytes += take;
      length -= take;
      if (used_ == sizeof(buffer_)) {
        transform(buffer_);
        used_ = 0;
      }
    }
  }

  std::string hex() {
    unsigned char digest[32];
    finish(digest);
    static const char *digits = "0123456789abcdef";
    std::string out(64, '0');
    for (std::size_t i = 0; i < 32; ++i) {
      out[2 * i] = digits[digest[i] >> 4];
      out[2 * i + 1] = digits[digest[i] & 0x0f];
    }
    return out;
  }

 private:
  static std::uint32_t rotr(std::uint32_t value, std::uint32_t count) {
    return (value >> count) | (value << (32 - count));
  }

  void reset() {
    h_[0] = 0x6a09e667;
    h_[1] = 0xbb67ae85;
    h_[2] = 0x3c6ef372;
    h_[3] = 0xa54ff53a;
    h_[4] = 0x510e527f;
    h_[5] = 0x9b05688c;
    h_[6] = 0x1f83d9ab;
    h_[7] = 0x5be0cd19;
    total_ = 0;
    used_ = 0;
  }

  void transform(const unsigned char *chunk) {
    std::uint32_t w[64];
    for (int i = 0; i < 16; ++i) {
      w[i] = (static_cast<std::uint32_t>(chunk[i * 4]) << 24) |
             (static_cast<std::uint32_t>(chunk[i * 4 + 1]) << 16) |
             (static_cast<std::uint32_t>(chunk[i * 4 + 2]) << 8) |
             static_cast<std::uint32_t>(chunk[i * 4 + 3]);
    }
    for (int i = 16; i < 64; ++i) {
      std::uint32_t s0 =
          rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
      std::uint32_t s1 =
          rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
      w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    std::uint32_t a = h_[0], b = h_[1], c = h_[2], d = h_[3];
    std::uint32_t e = h_[4], f = h_[5], g = h_[6], h = h_[7];
    for (int i = 0; i < 64; ++i) {
      std::uint32_t s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      std::uint32_t ch = (e & f) ^ (~e & g);
      std::uint32_t t1 = h + s1 + ch + kRound[i] + w[i];
      std::uint32_t s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      std::uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
      std::uint32_t t2 = s0 + maj;
      h = g;
      g = f;
      f = e;
      e = d + t1;
      d = c;
      c = b;
      b = a;
      a = t1 + t2;
    }
    h_[0] += a;
    h_[1] += b;
    h_[2] += c;
    h_[3] += d;
    h_[4] += e;
    h_[5] += f;
    h_[6] += g;
    h_[7] += h;
  }

  void finish(unsigned char out[32]) {
    std::uint64_t bits = total_ * 8;
    unsigned char one = 0x80;
    update(&one, 1);
    unsigned char zero = 0;
    while (used_ != 56) update(&zero, 1);
    unsigned char length[8];
    for (int i = 0; i < 8; ++i) {
      length[i] = static_cast<unsigned char>(bits >> (56 - 8 * i));
    }
    update(length, 8);
    for (int i = 0; i < 8; ++i) {
      out[i * 4] = static_cast<unsigned char>(h_[i] >> 24);
      out[i * 4 + 1] = static_cast<unsigned char>(h_[i] >> 16);
      out[i * 4 + 2] = static_cast<unsigned char>(h_[i] >> 8);
      out[i * 4 + 3] = static_cast<unsigned char>(h_[i]);
    }
  }

  std::uint32_t h_[8];
  std::uint64_t total_;
  unsigned char buffer_[64];
  std::size_t used_;

  static const std::uint32_t kRound[64];
};

const std::uint32_t Sha256::kRound[64] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
    0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
    0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
    0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
    0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
    0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
    0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
    0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};

// ---------------------------------------------------------------------------
// Sample plumbing
// ---------------------------------------------------------------------------

void emit(const char *case_id, const char *result, const std::string &reason) {
  std::printf("case=%s result=%s reason=%s\n", case_id, result, reason.c_str());
  std::fflush(stdout);
}

void require(bool condition, const std::string &why = "assertion") {
  if (!condition) throw Failure{why};
}

bool run_case(const char *case_id, const std::function<void()> &body) {
  try {
    body();
  } catch (const Skip &skip) {
    emit(case_id, "skip", skip.reason.empty() ? "skipped" : skip.reason);
    return true;
  } catch (const Failure &failure) {
    emit(case_id, "fail", failure.reason);
    return false;
  } catch (const kylinkeystore::Error &error) {
    emit(case_id, "fail", error.code());
    return false;
  } catch (...) {
    emit(case_id, "fail", "unexpected_error");
    return false;
  }
  emit(case_id, "pass", "ok");
  return true;
}

std::string random_suffix() {
  std::random_device device;
  std::mt19937_64 generator(device());
  std::uint64_t value = generator();
  char buffer[32];
  std::snprintf(buffer, sizeof(buffer), "%016llx",
                static_cast<unsigned long long>(value));
  return std::string(buffer);
}

std::string read_stdin_value() {
  std::string text;
  char buffer[4096];
  std::size_t read;
  while ((read = std::fread(buffer, 1, sizeof(buffer), stdin)) > 0) {
    text.append(buffer, read);
  }
  if (text.size() >= 2 && text.compare(text.size() - 2, 2, "\r\n") == 0) {
    text.resize(text.size() - 2);
  } else if (text.size() == 1 && text[0] == '\n') {
    text.clear();
  } else if (!text.empty() && text[text.size() - 1] == '\n') {
    text.resize(text.size() - 1);
  }
  return text;
}

int self_test() {
  const std::string namespace_name =
      "kylinkeystore-sample-cpp-" + random_suffix();
  std::vector<std::string> created;

  auto name = [&](const std::string &suffix) {
    std::string full = namespace_name + "." + suffix;
    created.push_back(full);
    return full;
  };

  auto round_trip = [&](const std::string &value, const std::string &suffix) {
    std::string entry = name(suffix);
    kylinkeystore::remove(entry);
    require(!kylinkeystore::exists(entry));
    kylinkeystore::set(entry, value);
    require(kylinkeystore::exists(entry));
    require(kylinkeystore::get(entry).expose() == value);
    kylinkeystore::remove(entry);
    require(!kylinkeystore::exists(entry));
  };

  std::vector<bool> outcomes;

  outcomes.push_back(run_case("E2E-01", [] {
    require(!kylinkeystore::backend_name().empty(), "backend name is empty");
  }));
  outcomes.push_back(run_case("E2E-02", [] {
    require(kylinkeystore::backend_name() == "os-keystore");
  }));
  outcomes.push_back(run_case("E2E-03", [&] {
    round_trip("correct horse battery staple", "round-trip");
  }));
  outcomes.push_back(run_case("E2E-04", [&] {
    std::string entry = name("overwrite");
    kylinkeystore::set(entry, "first");
    kylinkeystore::set(entry, "second");
    require(kylinkeystore::get(entry).expose() == "second");
  }));
  outcomes.push_back(run_case("E2E-05", [&] {
    std::string entry = name("missing");
    kylinkeystore::remove(entry);
    bool failed = false;
    try {
      kylinkeystore::get(entry);
    } catch (const kylinkeystore::Error &error) {
      require(error.code() == "not_found", error.code());
      failed = true;
    }
    require(failed, "get of a missing entry must fail");
    require(!kylinkeystore::exists(entry));
    kylinkeystore::set(entry, "usable");
    require(kylinkeystore::get(entry).expose() == "usable");
  }));
  outcomes.push_back(run_case("E2E-06", [&] {
    std::string entry = name("delete-idempotent");
    kylinkeystore::remove(entry);
    kylinkeystore::remove(entry);
    require(!kylinkeystore::exists(entry));
  }));
  outcomes.push_back(run_case("E2E-07", [&] {
    std::string present = name("exists-present");
    std::string absent = name("exists-absent");
    kylinkeystore::set(present, "v");
    kylinkeystore::remove(absent);
    require(kylinkeystore::exists(present));
    require(!kylinkeystore::exists(absent));
  }));
  outcomes.push_back(run_case("E2E-08", [&] {
    std::string entry = name("empty");
    kylinkeystore::set(entry, "");
    kylinkeystore::Secret secret = kylinkeystore::get(entry);
    require(secret.expose() == "");
    require(secret.empty());
    require(kylinkeystore::exists(entry));
  }));
  outcomes.push_back(run_case("E2E-09", [&] {
    round_trip(kUnicodeValue, "unicode");
  }));
  outcomes.push_back(run_case("E2E-10", [&] {
    round_trip(kLongValue, "long");
  }));
  outcomes.push_back(run_case("E2E-11", [&] {
    std::string entry = name("embedded-nul");
    bool failed = false;
    try {
      kylinkeystore::set(entry, std::string("a\0b", 3));
    } catch (const kylinkeystore::Error &error) {
      require(error.code() == "invalid_arg", error.code());
      failed = true;
    }
    require(failed, "an embedded NUL must be rejected");
    require(!kylinkeystore::exists(entry));
  }));
  outcomes.push_back(run_case("E2E-12", [&] {
    std::string entry = name("invalid-utf8");
    bool failed = false;
    try {
      kylinkeystore::set(entry, std::string("\xff\xfe", 2));
    } catch (const kylinkeystore::Error &error) {
      require(error.code() == "invalid_utf8", error.code());
      failed = true;
    }
    require(failed, "invalid UTF-8 must be rejected");
    require(!kylinkeystore::exists(entry));
  }));
  outcomes.push_back(run_case("E2E-13", [] {
    throw Skip{"cross_language_harness"};
  }));
  outcomes.push_back(run_case("E2E-14", [&] {
    static_assert(!is_streamable<kylinkeystore::Secret>::value,
                  "Secret must not be streamable");
    static_assert(!std::is_convertible<kylinkeystore::Secret,
                                       std::string>::value,
                  "Secret must not convert to a string");
    std::string entry = name("masking");
    kylinkeystore::set(entry, kSentinel);
    kylinkeystore::Secret secret = kylinkeystore::get(entry);
    // The value is reachable only through expose(); the type has no rendering.
    require(secret.expose() == kSentinel);
  }));
  outcomes.push_back(run_case("E2E-15", [&] {
    std::string entry = name("error-text");
    kylinkeystore::set(entry, kSentinel);
    std::string missing = name("error-text-missing");
    kylinkeystore::remove(missing);
    bool failed = false;
    try {
      kylinkeystore::get(missing);
    } catch (const kylinkeystore::Error &error) {
      require(error.code() == "not_found", error.code());
      require(error.what() != nullptr &&
                  std::string(error.what()).find(kSentinel) ==
                      std::string::npos);
      require(error.detail().find(kSentinel) == std::string::npos);
      failed = true;
    }
    require(failed, "a missing entry must report an error");
    failed = false;
    try {
      kylinkeystore::set(missing, std::string(kSentinel) + std::string(1, '\0'));
    } catch (const kylinkeystore::Error &error) {
      require(error.code() == "invalid_arg", error.code());
      require(error.detail().find(kSentinel) == std::string::npos);
      failed = true;
    }
    require(failed, "an embedded NUL must report an error");
  }));

  emit("E2E-16", "skip", "thread_harness");
  emit("E2E-17", "skip", "requires_no_dbus_session");
  emit("E2E-18", "skip", "multi_process_harness");

  for (const std::string &entry : created) {
    try {
      kylinkeystore::remove(entry);
    } catch (const kylinkeystore::Error &) {
      // best-effort cleanup
    }
  }

  for (bool outcome : outcomes) {
    if (!outcome) return 1;
  }
  return 0;
}

int load_failure_exit(const kylinkeystore::Error &error) {
  // `op == "load"` is the wrapper's library-resolution failure; anything else
  // that reports backend_unavailable is a reachable core with no store.
  if (error.code() == "backend_unavailable" && error.op() != "load") return 3;
  return 2;
}

}  // namespace

// Thin entries include this file as their only translation unit.
int sample_main(int argc, char **argv) {
  std::vector<std::string> args;
  for (int i = 1; i < argc; ++i) args.push_back(argv[i]);

  if (args.empty() || args[0] == "-h" || args[0] == "--help") {
    std::printf("%s\n", kUsage);
    return 0;
  }
  const std::string op = args[0];

  try {
    kylinkeystore::backend_name();  // preflight: proves the core library loaded
  } catch (const kylinkeystore::Error &error) {
    std::fprintf(stderr, "kylinkeystore: %s\n", error.code().c_str());
    return load_failure_exit(error);
  }

  try {
    if (op == "--self-test") return self_test();
    if (op == "--backend") {
      std::printf("%s\n", kylinkeystore::backend_name().c_str());
      return 0;
    }
    if (op == "--set") {
      if (args.size() != 2) {
        std::fprintf(stderr, "%s\n", kUsage);
        return 1;
      }
      kylinkeystore::set(args[1], read_stdin_value());
      std::printf("ok\n");
      return 0;
    }
    if (op == "--get") {
      if (args.size() != 2) {
        std::fprintf(stderr, "%s\n", kUsage);
        return 1;
      }
      const std::string value = kylinkeystore::get(args[1]).expose();
      Sha256 digest;
      digest.update(value.data(), value.size());
      const std::string hex = digest.hex();
      std::printf("size=%llu sha256=%s\n",
                  static_cast<unsigned long long>(value.size()),
                  hex.substr(0, 16).c_str());
      return 0;
    }
    if (op == "--delete") {
      if (args.size() != 2) {
        std::fprintf(stderr, "%s\n", kUsage);
        return 1;
      }
      kylinkeystore::remove(args[1]);
      std::printf("ok\n");
      return 0;
    }
    if (op == "--exists") {
      if (args.size() != 2) {
        std::fprintf(stderr, "%s\n", kUsage);
        return 1;
      }
      std::printf("exists=%s\n",
                  kylinkeystore::exists(args[1]) ? "true" : "false");
      return 0;
    }
    std::fprintf(stderr, "%s\n", kUsage);
    return 1;
  } catch (const kylinkeystore::Error &error) {
    std::fprintf(stderr, "kylinkeystore %s: %s\n", op.c_str(),
                 error.code().c_str());
    return error.code() == "backend_unavailable" ? 3 : 1;
  } catch (...) {
    std::fprintf(stderr, "kylinkeystore %s: unexpected_error\n", op.c_str());
    return 1;
  }
}
