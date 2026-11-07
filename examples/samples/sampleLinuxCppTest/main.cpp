// sampleLinuxCppTest — thin CLI client for the KylinKeystore C++ wrapper.
//
// This sample is glue only: it parses argv, reads a value from stdin, and calls
// the public API of wrappers/cpp/include/kylinkeystore.hpp. It contains no
// keystore logic, no retries, and no storage of its own.
//
// The secret value never appears on argv and never reaches stdout/stderr:
//   --set <name>      value from stdin
//   --get <name>      prints  len=<n> sha256=<first 16 hex chars>
//   --exists <name>   prints  1 or 0
//   --delete <name>   prints  ok
//   --backend         prints  the wrapper's backend name
//   --self-test       runs the shared in-process case subset
//
// Exit codes: 0 pass, 1 assertion/usage/error, 2 core library not loadable,
// 3 backend unavailable.

#include <kylinkeystore.hpp>

#include <array>
#include <cstdint>
#include <iostream>
#include <sstream>
#include <string>
#include <thread>
#include <type_traits>
#include <utility>
#include <vector>

#if defined(_WIN32)
#include <process.h>
#else
#include <unistd.h>
#endif

namespace ks = kylinkeystore;

namespace {

// ---------------------------------------------------------------------------
// SHA-256 — used only to prove two values are byte-identical without printing
// either of them. Standard FIPS 180-4 implementation, no external dependency.
// ---------------------------------------------------------------------------
class Sha256 {
 public:
  Sha256() {
    static const std::array<std::uint32_t, 8> kInit = {
        0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au,
        0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u};
    for (std::size_t i = 0; i < 8; ++i) h_[i] = kInit[i];
  }

  void update(const std::string &text) {
    for (char raw : text) {
      buf_[len_++] = static_cast<std::uint8_t>(raw);
      if (len_ == 64) {
        compress(buf_.data());
        total_ += 512;
        len_ = 0;
      }
    }
  }

  std::string hex() {
    total_ += static_cast<std::uint64_t>(len_) * 8;
    std::array<std::uint8_t, 64> tail{};
    tail.fill(0);
    for (std::size_t i = 0; i < len_; ++i) tail[i] = buf_[i];
    tail[len_] = 0x80;
    if (len_ >= 56) {
      compress(tail.data());
      tail.fill(0);
    }
    for (std::size_t i = 0; i < 8; ++i) {
      tail[63 - i] = static_cast<std::uint8_t>((total_ >> (8 * i)) & 0xff);
    }
    compress(tail.data());
    std::ostringstream out;
    for (std::size_t i = 0; i < 8; ++i) {
      out.width(8);
      out.fill('0');
      out << std::hex << h_[i];
    }
    return out.str();
  }

 private:
  static std::uint32_t rotr(std::uint32_t x, std::uint32_t n) {
    return (x >> n) | (x << (32 - n));
  }
  static std::uint32_t choose(std::uint32_t e, std::uint32_t f,
                              std::uint32_t g) {
    return (e & f) ^ (~e & g);
  }
  static std::uint32_t majority(std::uint32_t a, std::uint32_t b,
                                std::uint32_t c) {
    return (a & b) ^ (a & c) ^ (b & c);
  }

  void compress(const std::uint8_t *block) {
    static const std::array<std::uint32_t, 64> k = {
        0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u, 0x3956c25bu,
        0x59f111f1u, 0x923f82a4u, 0xab1c5ed5u, 0xd807aa98u, 0x12835b01u,
        0x243185beu, 0x550c7dc3u, 0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u,
        0xc19bf174u, 0xe49b69c1u, 0xefbe4786u, 0x0fc19dc6u, 0x240ca1ccu,
        0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau, 0x983e5152u,
        0xa831c66du, 0xb00327c8u, 0xbf597fc7u, 0xc6e00bf3u, 0xd5a79147u,
        0x06ca6351u, 0x14292967u, 0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu,
        0x53380d13u, 0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u,
        0xa2bfe8a1u, 0xa81a664bu, 0xc24b8b70u, 0xc76c51a3u, 0xd192e819u,
        0xd6990624u, 0xf40e3585u, 0x106aa070u, 0x19a4c116u, 0x1e376c08u,
        0x2748774cu, 0x34b0bcb5u, 0x391c0cb3u, 0x4ed8aa4au, 0x5b9cca4fu,
        0x682e6ff3u, 0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u,
        0x90befffau, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u};
    std::array<std::uint32_t, 64> w{};
    for (std::size_t i = 0; i < 16; ++i) {
      w[i] = (static_cast<std::uint32_t>(block[i * 4]) << 24) |
             (static_cast<std::uint32_t>(block[i * 4 + 1]) << 16) |
             (static_cast<std::uint32_t>(block[i * 4 + 2]) << 8) |
             static_cast<std::uint32_t>(block[i * 4 + 3]);
    }
    for (std::size_t i = 16; i < 64; ++i) {
      const std::uint32_t s0 =
          rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
      const std::uint32_t s1 =
          rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
      w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    std::uint32_t a = h_[0], b = h_[1], c = h_[2], d = h_[3];
    std::uint32_t e = h_[4], f = h_[5], g = h_[6], hh = h_[7];
    for (std::size_t i = 0; i < 64; ++i) {
      const std::uint32_t s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const std::uint32_t temp1 = hh + s1 + choose(e, f, g) + k[i] + w[i];
      const std::uint32_t s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const std::uint32_t temp2 = s0 + majority(a, b, c);
      hh = g;
      g = f;
      f = e;
      e = d + temp1;
      d = c;
      c = b;
      b = a;
      a = temp1 + temp2;
    }
    h_[0] += a, h_[1] += b, h_[2] += c, h_[3] += d;
    h_[4] += e, h_[5] += f, h_[6] += g, h_[7] += hh;
  }

  std::array<std::uint32_t, 8> h_{};
  std::array<std::uint8_t, 64> buf_{};
  std::size_t len_ = 0;
  std::uint64_t total_ = 0;
};

std::string sha256_prefix(const std::string &text) {
  Sha256 digest;
  digest.update(text);
  return digest.hex().substr(0, 16);
}

// Compile-time proof that Secret has no stream rendering: only expose() reads it.
template <typename T, typename = void>
struct is_streamable : std::false_type {};
template <typename T>
struct is_streamable<
    T, std::void_t<decltype(std::declval<std::ostream &>()
                            << std::declval<const T &>())>> : std::true_type {};
static_assert(!is_streamable<ks::Secret>::value,
              "ks::Secret must expose no stream operator");
static_assert(!std::is_convertible<ks::Secret, std::string>::value,
              "ks::Secret must not convert to std::string");

// ---------------------------------------------------------------------------
// CLI plumbing
// ---------------------------------------------------------------------------
const char *kUsage =
    "usage: sample --self-test | --backend | --set <name> | --get <name> | "
    "--delete <name> | --exists <name>\n"
    "  the value for --set is read from stdin (never from argv)";

int usage_error(const std::string &detail) {
  std::cerr << "usage error: " << detail << "\n" << kUsage << "\n";
  return 1;
}

// Read the whole of stdin, then drop one trailing newline (and one CR before
// it) so a line-oriented producer works.
std::string read_stdin_value() {
  std::string value;
  std::string line;
  bool first = true;
  while (std::getline(std::cin, line)) {
    if (!first) value += '\n';
    value += line;
    first = false;
  }
  if (!value.empty() && value.back() == '\r') value.pop_back();
  return value;
}

// A wrapper failure maps onto the shared exit contract: an unloadable core
// library is 2, any other backend_unavailable is 3, everything else is 1.
int exit_code_for(const ks::Error &error) {
  if (error.code() == ks::code_backend_unavailable()) {
    return error.op() == "load" ? 2 : 3;
  }
  return 1;
}

// ---------------------------------------------------------------------------
// Self-test
// ---------------------------------------------------------------------------
struct CaseOutcome {
  std::string result;  // pass | fail | skip
  std::string reason;
};

CaseOutcome pass(const std::string &reason = "ok") { return {"pass", reason}; }
CaseOutcome fail(const std::string &reason) { return {"fail", reason}; }
CaseOutcome skip(const std::string &reason) { return {"skip", reason}; }

struct Report {
  std::vector<std::string> lines;
  bool any_fail = false;
  bool load_failed = false;
  bool backend_unavailable = false;
};

class SelfTest {
 public:
  explicit SelfTest(std::string sample) : sample_(std::move(sample)) {
    namespace_ = "kylinkeystore.sample." + sample_ + "." + process_id();
  }

  int run() {
    run_case("E2E-01", [&] { return case_load(); });
    run_case("E2E-02", [&] { return case_backend_identity(); });
    run_case("E2E-03", [&] { return case_round_trip(); });
    run_case("E2E-04", [&] { return case_overwrite(); });
    run_case("E2E-05", [&] { return case_missing_get(); });
    run_case("E2E-06", [&] { return case_delete_idempotent(); });
    run_case("E2E-07", [&] { return case_exists_semantics(); });
    run_case("E2E-08", [&] { return case_empty_value(); });
    run_case("E2E-09", [&] { return case_unicode(); });
    run_case("E2E-10", [&] { return case_long_value(); });
    report_.lines.push_back("case=E2E-13 result=skip reason=cross_process");
    run_case("E2E-14", [&] { return case_masking(); });
    run_case("E2E-15", [&] { return case_error_text(); });
    run_case("E2E-16", [&] { return case_thread_isolation(); });
    report_.lines.push_back(
        "case=E2E-17 result=skip reason=requires_no_backend_host");
    report_.lines.push_back("case=E2E-18 result=skip reason=cross_process");

    cleanup();
    for (const std::string &line : report_.lines) std::cout << line << "\n";
    if (report_.load_failed) return 2;
    if (report_.backend_unavailable) return 3;
    return report_.any_fail ? 1 : 0;
  }

 private:
  static std::string process_id() {
#if defined(_WIN32)
    return std::to_string(static_cast<unsigned long long>(_getpid()));
#else
    return std::to_string(static_cast<unsigned long long>(getpid()));
#endif
  }

  std::string name(const std::string &suffix) {
    std::string full = namespace_ + "." + suffix;
    names_.push_back(full);
    return full;
  }

  template <typename Fn>
  void run_case(const std::string &id, Fn body) {
    try {
      CaseOutcome outcome = body();
      if (outcome.result == "fail") report_.any_fail = true;
      report_.lines.push_back("case=" + id + " result=" + outcome.result +
                              " reason=" + outcome.reason);
    } catch (const ks::Error &error) {
      if (error.code() == ks::code_backend_unavailable()) {
        if (error.op() == "load") {
          report_.load_failed = true;
        } else {
          report_.backend_unavailable = true;
        }
      }
      report_.any_fail = true;
      report_.lines.push_back("case=" + id + " result=fail reason=" +
                              error.code());
    } catch (const std::exception &) {
      report_.any_fail = true;
      report_.lines.push_back("case=" + id + " result=fail reason=exception");
    }
  }

  CaseOutcome case_load() {
    const std::string backend = ks::backend_name();
    if (backend == "os-keystore") return pass();
    return fail("unexpected_backend");
  }

  CaseOutcome case_backend_identity() {
    const std::string backend = ks::backend_name();
    if (backend == "os-keystore") return pass();
    return fail("unexpected_backend");
  }

  CaseOutcome case_round_trip() {
    const std::string n = name("e2e03");
    ks::remove(n);
    if (ks::exists(n)) return fail("exists_after_delete");
    const std::string value = "correct horse battery staple";
    ks::set(n, value);
    const ks::Secret stored = ks::get(n);
    if (stored.expose() != value) return fail("value_mismatch");
    if (!ks::exists(n)) return fail("exists_after_set");
    ks::remove(n);
    if (ks::exists(n)) return fail("exists_after_second_delete");
    return pass();
  }

  CaseOutcome case_overwrite() {
    const std::string n = name("e2e04");
    ks::remove(n);
    ks::set(n, "first-value");
    ks::set(n, "second-value");
    const ks::Secret stored = ks::get(n);
    if (stored.expose() != "second-value") return fail("not_overwritten");
    if (!ks::exists(n)) return fail("exists_after_overwrite");
    ks::remove(n);
    return pass();
  }

  CaseOutcome case_missing_get() {
    const std::string n = name("e2e05");
    ks::remove(n);
    bool not_found = false;
    try {
      ks::get(n);
    } catch (const ks::Error &error) {
      not_found = error.code() == ks::code_not_found();
    }
    if (!not_found) return fail("expected_not_found");
    // The process must stay usable: a following operation succeeds.
    if (ks::exists(name("e2e05.absent"))) return fail("unexpected_exists");
    return pass();
  }

  CaseOutcome case_delete_idempotent() {
    const std::string n = name("e2e06");
    ks::remove(n);
    ks::remove(n);
    if (ks::exists(n)) return fail("exists_after_delete");
    return pass();
  }

  CaseOutcome case_exists_semantics() {
    const std::string present = name("e2e07.present");
    const std::string absent = name("e2e07.absent");
    ks::remove(absent);
    ks::set(present, "present");
    if (!ks::exists(present)) return fail("expected_1");
    if (ks::exists(absent)) return fail("expected_0");
    ks::remove(present);
    return pass();
  }

  CaseOutcome case_empty_value() {
    const std::string n = name("e2e08");
    ks::remove(n);
    ks::set(n, "");
    const ks::Secret stored = ks::get(n);
    if (!stored.empty()) return fail("expected_empty");
    if (!ks::exists(n)) return fail("exists_after_empty_set");
    ks::remove(n);
    return pass();
  }

  CaseOutcome case_unicode() {
    const std::string n = name("e2e09");
    const std::string value = "密钥-🔑-café-ß-日本語";
    ks::remove(n);
    ks::set(n, value);
    const ks::Secret stored = ks::get(n);
    const bool same = stored.expose() == value;
    ks::remove(n);
    return same ? pass() : fail("value_mismatch");
  }

  CaseOutcome case_long_value() {
    const std::string n = name("e2e10");
    const std::string value(1200, 'k');
    ks::remove(n);
    ks::set(n, value);
    const ks::Secret stored = ks::get(n);
    const bool same = stored.expose() == value;
    ks::remove(n);
    return same ? pass() : fail("value_mismatch");
  }

  CaseOutcome case_masking() {
    const std::string n = name("e2e14");
    const std::string value = "masking-sentinel-value";
    try {
      ks::remove(n);
      ks::set(n, value);
    } catch (const ks::Error &) {
      return skip("requires_backend");
    }
    const ks::Secret stored = ks::get(n);
    const bool reader_ok = stored.expose() == value;
    // Secret has no operator<< (static_assert above) and no conversion
    // operator, so absence of a rendering surface is the mask.
    ks::remove(n);
    return reader_ok ? pass("no_render_surface") : fail("expose_mismatch");
  }

  CaseOutcome case_error_text() {
    const std::string sentinel = "SENTINEL-" + process_id() + "-DO-NOT-LEAK";
    // invalid_arg: rejected by the wrapper guard before the keystore is touched.
    try {
      ks::set(std::string("e2e15\0name", 9), sentinel);
      return fail("expected_invalid_arg");
    } catch (const ks::Error &error) {
      if (error.code() != ks::code_invalid_arg()) return fail("wrong_code");
      if (std::string(error.what()).find(sentinel) != std::string::npos) {
        return fail("sentinel_leaked");
      }
    }
    // not_found: the detail text names the secret, never its value.
    const std::string absent = name("e2e15.absent");
    ks::remove(absent);
    try {
      ks::get(absent);
      return fail("expected_not_found");
    } catch (const ks::Error &error) {
      if (error.code() != ks::code_not_found()) return fail("expected_not_found");
      if (std::string(error.what()).find(sentinel) != std::string::npos ||
          error.detail().find(sentinel) != std::string::npos) {
        return fail("sentinel_leaked");
      }
    }
    return pass();
  }

  CaseOutcome case_thread_isolation() {
    const std::string alpha = name("e2e16.alpha");
    const std::string beta = name("e2e16.beta");
    ks::remove(alpha);
    ks::remove(beta);
    std::string alpha_detail;
    std::string beta_detail;
    std::thread a([&] {
      try {
        ks::get(alpha);
      } catch (const ks::Error &error) {
        alpha_detail = error.detail();
      }
    });
    std::thread b([&] {
      try {
        ks::get(beta);
      } catch (const ks::Error &error) {
        beta_detail = error.detail();
      }
    });
    a.join();
    b.join();
    if (alpha_detail.empty() || beta_detail.empty()) return fail("no_detail");
    if (alpha_detail.find("alpha") == std::string::npos) {
      return fail("missing_alpha_detail");
    }
    if (beta_detail.find("beta") == std::string::npos) {
      return fail("missing_beta_detail");
    }
    if (alpha_detail.find("beta") != std::string::npos) {
      return fail("cross_thread_contamination");
    }
    if (beta_detail.find("alpha") != std::string::npos) {
      return fail("cross_thread_contamination");
    }
    return pass();
  }

  void cleanup() {
    for (const std::string &n : names_) {
      try {
        ks::remove(n);
      } catch (const ks::Error &) {
        // Best effort: a load failure makes cleanup impossible by design.
      }
    }
  }

  std::string sample_;
  std::string namespace_;
  std::vector<std::string> names_;
  Report report_;
};

}  // namespace

int main(int argc, char **argv) {
  if (argc < 2) return usage_error("missing command");

  const std::string command = argv[1];

  if (command == "--self-test") {
    if (argc != 2) return usage_error("--self-test takes no arguments");
    SelfTest test("sampleLinuxCppTest");
    return test.run();
  }

  if (command == "--backend") {
    if (argc != 2) return usage_error("--backend takes no arguments");
    try {
      std::cout << ks::backend_name() << "\n";
      return 0;
    } catch (const ks::Error &error) {
      std::cerr << "error: " << error.code() << " (op=" << error.op() << ")\n";
      return exit_code_for(error);
    }
  }

  if (command == "--set" || command == "--get" || command == "--delete" ||
      command == "--exists") {
    if (argc != 3) {
      return usage_error(command + " takes exactly one name argument");
    }
    const std::string name = argv[2];
    try {
      if (command == "--set") {
        const std::string value = read_stdin_value();
        ks::set(name, value);
        std::cout << "ok\n";
        return 0;
      }
      if (command == "--get") {
        const ks::Secret stored = ks::get(name);
        const std::string &value = stored.expose();
        std::cout << "len=" << value.size()
                  << " sha256=" << sha256_prefix(value) << "\n";
        return 0;
      }
      if (command == "--delete") {
        ks::remove(name);
        std::cout << "ok\n";
        return 0;
      }
      std::cout << (ks::exists(name) ? "1" : "0") << "\n";
      return 0;
    } catch (const ks::Error &error) {
      std::cerr << "error: " << error.code() << " (op=" << error.op() << ")\n";
      return exit_code_for(error);
    }
  }

  return usage_error("unknown command: " + command);
}
