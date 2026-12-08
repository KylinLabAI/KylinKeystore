#!/usr/bin/env python3
"""KylinKeystore desktop sample matrix runner (plan §3 / §6 Phase 2).

Every sample under `examples/samples/` is one folder with a `build.json`
descriptor and a thin entry file. This script is the single local/CI entry that
lists, builds, runs and accepts them against a *packaged* core slice
(`build/<host>/<config>/pkg/*-<host>.tar.gz` -> extracted vendor tree), never
against the repo's `core/src`.

Commands
    list                 list every sample and whether this host can run it
    build <sample>       build only (no run)
    run <sample> [-- a]  build (unless --no-build) then run the CLI
    accept <sample>      Phase-2 acceptance checks (see below)
    accept-all           every host-runnable sample, one exit code

Phase-2 acceptance per sample (plan §6):
  1. `--self-test` exits 0 and every E2E case is pass/skip (no fail);
  2. an explicit missing-library path fails closed with exit 2 through the
     Python wrapper's call-site hook (Rust is statically linked -> recorded as
     not applicable);
  3. `--set <name> <value-on-argv>` is rejected with exit 1;
  4. stdin round trip: `--set` (value on stdin) -> `--get` (size + SHA-256
     prefix only) -> `--exists true` -> `--delete` -> `--exists false`.

Runtime artifacts live under `build/samples/<host>/<config>/` (git-ignored with
`/build/`), so nothing this script writes can land in a commit.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import uuid
from pathlib import Path

from module_contract import clean_environment

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLES_ROOT = REPO_ROOT / "examples" / "samples"
BUILD_ROOT = REPO_ROOT / "build" / "samples"
DEFAULT_CONFIG = "release"

CORE_LIBS = {
    "windows-x64": "kylinkeystore.dll",
    "windows-arm64": "kylinkeystore.dll",
    "darwin-x64": "libkylinkeystore.dylib",
    "darwin-arm64": "libkylinkeystore.dylib",
    "linux-x64": "libkylinkeystore.so",
    "linux-arm64": "libkylinkeystore.so",
}

# The plan's catalog picks one platform per language. Where this host has no
# dedicated sample for a language, its single catalog entry is exercised as a
# stand-in (the binding itself is platform-independent glue over the core).
HOST_SAMPLES = {
    "windows-x64": (
        "sampleWinCppTest", "sampleWinPythonTest", "sampleWinNodeTest",
        "sampleWinGoTest", "sampleWinJavaTest",
        "sampleMacKotlinTest", "sampleMacDartTest", "sampleMacRustTest",
        "sampleMacJsLiteTest",
    ),
    "linux-x64": (
        "sampleLinuxCppTest", "sampleLinuxPythonTest", "sampleLinuxJavaTest",
        "sampleLinuxKotlinTest", "sampleLinuxGoTest",
        "sampleMacDartTest", "sampleMacRustTest", "sampleMacJsLiteTest",
    ),
    "darwin-arm64": (
        "sampleMacCppTest", "sampleMacRustTest", "sampleMacPythonTest",
        "sampleMacNodeTest", "sampleMacGoTest", "sampleMacJavaTest",
        "sampleMacKotlinTest", "sampleMacDartTest", "sampleMacSwiftTest",
        "sampleMacJsLiteTest",
    ),
}
HOST_SAMPLES["darwin-x64"] = HOST_SAMPLES["darwin-arm64"]

# Deferred on hosts without the toolchain (never silently treated as green).
TOOLCHAIN_BLOCKERS = {
    "swift": "Swift toolchain absent (macOS/Xcode)",
    "arkts": "OHOS device/emulator required — no hdc target is attached",
}


def host_slug() -> str:
    machine = os.uname().machine.lower() if hasattr(os, "uname") else os.environ.get(
        "PROCESSOR_ARCHITECTURE", "AMD64").lower()
    if machine in ("arm64", "aarch64"):
        arch = "arm64"
    else:
        arch = "x64"
    if sys.platform == "win32":
        return "windows-" + arch
    if sys.platform == "darwin":
        return "darwin-" + arch
    return "linux-" + arch


HOST = host_slug()


def log(text: str) -> None:
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def fail(text: str) -> "NoReturn":  # noqa: F821 - forward reference for readability
    raise SystemExit("sample-runner: " + text)


def run(cmd, cwd=None, env=None, stdin_value=None, check=True):
    """Run one command, echoing it (never echoing stdin content)."""
    shown = " ".join(str(part) for part in cmd)
    log("  $ " + shown)
    completed = subprocess.run(
        [str(part) for part in cmd],
        cwd=str(cwd) if cwd else None,
        env=env,
        input=stdin_value.encode("utf-8") if stdin_value is not None else None,
        capture_output=True,
        text=stdin_value is None,
    )
    if check and completed.returncode != 0:
        fail("command failed (%d): %s\n%s%s" % (
            completed.returncode, shown,
            completed.stdout or "", completed.stderr or ""))
    return completed


def sample_dirs():
    return sorted(path for path in SAMPLES_ROOT.iterdir()
                  if path.is_dir() and (path / "build.json").is_file())


def meta(sample: str):
    folder = SAMPLES_ROOT / sample
    descriptor = folder / "build.json"
    if not descriptor.is_file():
        fail("unknown sample '%s' (no %s)" % (sample, descriptor))
    return folder, json.loads(descriptor.read_text(encoding="utf-8"))


def out_dir(sample: str) -> Path:
    path = BUILD_ROOT / HOST / DEFAULT_CONFIG / sample
    path.mkdir(parents=True, exist_ok=True)
    return path


def vendor_root() -> Path:
    path = BUILD_ROOT / HOST / DEFAULT_CONFIG / "vendor"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _extract_first_tarball(pattern: str, target: Path) -> bool:
    candidates = sorted(REPO_ROOT.glob(pattern))
    if not candidates:
        return False
    if target.is_dir():
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(candidates[-1], "r:gz") as archive:
        archive.extractall(target)
    log("  extracted %s -> %s" % (candidates[-1].name, target))
    return True


def ensure_core_slice() -> Path:
    """The packaged core slice every sample loads (plan §3.2 build/consume).

    Order: extracted vendor tree -> packaged tarball -> repo-local staged slice
    (the plan's documented fallback) -> ask `build.py` to produce the slice.
    """
    target = vendor_root() / "core"
    library = target / "lib" / CORE_LIBS[HOST]
    if library.is_file():
        return target
    packaged = "build/%s/%s/pkg/kylinkeystore-v*-%s.tar.gz" % (HOST, DEFAULT_CONFIG, HOST)
    if _extract_first_tarball(packaged, target):
        return target
    staged = REPO_ROOT / "build" / HOST / DEFAULT_CONFIG / "stage" / "core"
    if (staged / "lib" / CORE_LIBS[HOST]).is_file():
        if target.is_dir():
            shutil.rmtree(target)
        shutil.copytree(staged, target)
        log("  using the repo-local staged slice (packaged tarball absent): %s" % staged)
        return target
    log("  core slice absent; running scripts/build.py build --lang rust")
    run([sys.executable, str(REPO_ROOT / "scripts" / "build.py"), "build",
         "--platform", HOST, "--lang", "rust", "--config", DEFAULT_CONFIG, "--strict"],
        cwd=REPO_ROOT)
    if _extract_first_tarball(packaged, target):
        return target
    if (staged / "lib" / CORE_LIBS[HOST]).is_file():
        shutil.copytree(staged, target)
        return target
    fail("no core slice for %s after build (looked under %s and %s)"
         % (HOST, packaged, staged))


def ensure_js_lite_module() -> Path:
    """The WASM module from the packaged `jslite-any` package (plan §3.2)."""
    target = vendor_root() / "jslite"
    module = target / "kylinkeystore.wasm"
    if module.is_file():
        return module
    packaged = "build/any/%s/pkg/kylinkeystore-v*-jslite-any.tar.gz" % DEFAULT_CONFIG
    if _extract_first_tarball(packaged, target):
        return module
    log("  jslite package absent; running scripts/build.py build --platform any --lang js-lite")
    run([sys.executable, str(REPO_ROOT / "scripts" / "build.py"), "build",
         "--platform", "any", "--lang", "js-lite", "--config", DEFAULT_CONFIG, "--strict"],
        cwd=REPO_ROOT)
    if not _extract_first_tarball(packaged, target):
        fail("no jslite package after build (looked for %s)" % packaged)
    return module


def base_env(core: Path) -> dict:
    """Samples resolve the module from their app-owned bundle, not from the shell."""
    return clean_environment(os.environ)


def probe_missing_library(out: Path) -> tuple[bool, str]:
    """Independent fail-closed probe using an explicit call-site path only."""
    missing = out / "missing" / CORE_LIBS[HOST]
    script = (
        "import sys\n"
        "import kylinkeystore as ks\n"
        "ks.set_library_path(%r)\n" % str(missing) +
        "try:\n"
        "    ks.backend_name()\n"
        "except ks.KylinKeystoreError as exc:\n"
        "    print('error %s %s' % (exc.code, exc.op))\n"
        "    sys.exit(2 if exc.code == 'backend_unavailable' and exc.op == 'load' else 3)\n"
        "print('unexpected success')\n"
        "sys.exit(1)\n"
    )
    env = base_env(out)
    env["PYTHONPATH"] = str(REPO_ROOT / "wrappers" / "python")
    completed = subprocess.run([sys.executable, "-c", script],
                               env=env, capture_output=True, text=True)
    if completed.returncode != 2:
        return False, "exit %d (want 2) for an explicit missing-library path" % completed.returncode
    if "error backend_unavailable load" not in completed.stdout:
        return False, "missing-library probe did not report backend_unavailable/load"
    return True, "explicit missing-library path -> backend_unavailable(op=load), exit 2"


# ── toolchain discovery ──────────────────────────────────────────────────────

def msvc_env() -> dict:
    """INCLUDE/LIB for `cl.exe` (Build Tools has no developer prompt here).

    Only installations that actually carry the C++ workload are used: vswhere's
    "latest" can point at an IDE-only install with no `VC/Tools/MSVC`.
    """
    roots = (
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
    )
    candidates = []
    for root in roots:
        for pattern in ("Microsoft Visual Studio/*/*/VC/Tools/MSVC",
                        "Microsoft Visual Studio/*/VC/Tools/MSVC"):
            candidates.extend(root.glob(pattern))
    directories = [path for path in candidates if path.is_dir()]
    if not directories:
        fail("no VS installation with the C++ workload (VC/Tools/MSVC) found")
    tools = sorted(directories, key=str)[-1]
    tools = sorted(tools.iterdir(), key=lambda p: p.name)[-1]
    kits_root = Path(r"C:\Program Files (x86)\Windows Kits\10")
    sdk = sorted((kits_root / "Include").iterdir(), key=lambda p: p.name)[-1]
    include = sdk
    lib = kits_root / "Lib" / sdk.name
    env = os.environ.copy()
    env["INCLUDE"] = ";".join(str(p) for p in (
        tools / "include", include / "ucrt", include / "shared",
        include / "um", include / "winrt"))
    env["LIB"] = ";".join(str(p) for p in (
        tools / "lib" / "x64", lib / "ucrt" / "x64", lib / "um" / "x64"))
    cl = tools / "bin" / "Hostx64" / "x64" / "cl.exe"
    if not cl.is_file():
        fail("cl.exe not found under %s" % tools)
    return env, cl


def _newest(*patterns) -> Path | None:
    found = []
    for pattern in patterns:
        for candidate in Path(os.path.expanduser("~")).glob(pattern):
            found.append(candidate)
    return sorted(found, key=lambda p: p.name)[-1] if found else None


def find_jna() -> Path:
    explicit = os.environ.get("JNA_JAR")
    if explicit and Path(explicit).is_file():
        return Path(explicit)
    found = _newest(
        ".m2/repository/net/java/dev/jna/jna/*/jna-*.jar",
        ".gradle/caches/modules-2/files-2.1/net.java.dev.jna/jna/*/*/jna-*.jar",
    )
    if found:
        return found
    vendored = sorted((REPO_ROOT / "wrappers" / "java").glob("**/jna-*.jar"))
    if vendored:
        return vendored[-1]
    fail("JNA jar not found; set JNA_JAR to the jna-<version>.jar path")


def kotlin_jars() -> dict:
    """The offline Kotlin compiler/runtime set (same artifacts build.py uses).

    `KOTLIN_LIBS` points at a directory of jars (a CI runner uses the downloaded
    compiler distribution's `lib/`), otherwise the local Maven/Gradle caches are
    searched.
    """
    libs = os.environ.get("KOTLIN_LIBS")
    if libs:
        root = Path(libs)
        names = {
            "compiler": "kotlin-compiler",
            "stdlib": "kotlin-stdlib",
            "reflect": "kotlin-reflect",
            "script_runtime": "kotlin-script-runtime",
            "daemon": "kotlin-daemon-embeddable",
            "coroutines": "kotlinx-coroutines-core-jvm",
            "trove4j": "trove4j",
            "annotations": "annotations",
        }
        found = {}
        for key, prefix in names.items():
            matches = sorted(root.glob(prefix + "*.jar"))
            if not matches:
                fail("KOTLIN_LIBS=%s has no %s*.jar" % (root, prefix))
            found[key] = matches[-1]
        return found

    def pick(name, *patterns):
        found = _newest(*patterns)
        if found is None:
            fail("Kotlin artifact '%s' not found in ~/.m2 or ~/.gradle; "
                 "install it or set KOTLIN_LIBS to the compiler's lib/ directory" % name)
        return found

    return {
        "compiler": pick("kotlin-compiler-embeddable",
                         ".m2/repository/org/jetbrains/kotlin/kotlin-compiler-embeddable/*/kotlin-compiler-embeddable-*.jar",
                         ".gradle/caches/modules-2/files-2.1/org.jetbrains.kotlin/kotlin-compiler-embeddable/*/*/kotlin-compiler-embeddable-*.jar"),
        "stdlib": pick("kotlin-stdlib",
                       ".m2/repository/org/jetbrains/kotlin/kotlin-stdlib/*/kotlin-stdlib-*.jar",
                       ".gradle/caches/modules-2/files-2.1/org.jetbrains.kotlin/kotlin-stdlib/*/*/kotlin-stdlib-*.jar"),
        "reflect": pick("kotlin-reflect",
                        ".m2/repository/org/jetbrains/kotlin/kotlin-reflect/*/kotlin-reflect-*.jar",
                        ".gradle/caches/modules-2/files-2.1/org.jetbrains.kotlin/kotlin-reflect/*/*/kotlin-reflect-*.jar"),
        "script_runtime": pick("kotlin-script-runtime",
                               ".m2/repository/org/jetbrains/kotlin/kotlin-script-runtime/*/kotlin-script-runtime-*.jar",
                               ".gradle/caches/modules-2/files-2.1/org.jetbrains.kotlin/kotlin-script-runtime/*/*/kotlin-script-runtime-*.jar"),
        "daemon": pick("kotlin-daemon-embeddable",
                       ".m2/repository/org/jetbrains/kotlin/kotlin-daemon-embeddable/*/kotlin-daemon-embeddable-*.jar",
                       ".gradle/caches/modules-2/files-2.1/org.jetbrains.kotlin/kotlin-daemon-embeddable/*/*/kotlin-daemon-embeddable-*.jar"),
        "coroutines": pick("kotlinx-coroutines-core-jvm",
                           ".m2/repository/org/jetbrains/kotlinx/kotlinx-coroutines-core-jvm/*/kotlinx-coroutines-core-jvm-*.jar",
                           ".gradle/caches/modules-2/files-2.1/org.jetbrains.kotlinx/kotlinx-coroutines-core-jvm/*/*/kotlinx-coroutines-core-jvm-*.jar"),
        "trove4j": pick("trove4j",
                        ".m2/repository/org/jetbrains/intellij/deps/trove4j/*/trove4j-*.jar",
                        ".gradle/caches/modules-2/files-2.1/org.jetbrains.intellij.deps/trove4j/*/*/trove4j-*.jar"),
        "annotations": pick("annotations",
                            ".m2/repository/org/jetbrains/annotations/*/annotations-*.jar",
                            ".gradle/caches/modules-2/files-2.1/org.jetbrains/annotations/*/*/annotations-*.jar"),
    }


def tool(name: str) -> list:
    """A runnable command prefix for `name` (Windows .bat/.cmd need cmd.exe)."""
    path = shutil.which(name)
    if not path:
        fail("required tool '%s' is not on PATH" % name)
    if os.name == "nt" and path.lower().endswith((".bat", ".cmd")):
        return [os.environ.get("COMSPEC", "cmd.exe"), "/c", path]
    return [path]


# ── per-language build recipes ───────────────────────────────────────────────

def ensure_node_addon() -> None:
    """The Node addon is also the js-lite sample's host adapter."""
    addon = REPO_ROOT / "wrappers" / "node" / "build" / "Release" / "kylinkeystore.node"
    if not addon.is_file():
        log("  node addon absent; building it with npm (zero npm deps)")
        run(tool("npm") + ["install", "--no-audit", "--no-fund"],
            cwd=REPO_ROOT / "wrappers" / "node")


def prepare(sample: str) -> dict:
    """Build (if needed) and return {cmd, cwd, env, shell} for one sample."""
    folder, descriptor = meta(sample)
    deferred = descriptor.get("deferred")
    if deferred:
        reason = deferred.get(HOST) or deferred.get("default")
        if reason:
            fail("%s cannot be built on %s: %s" % (sample, HOST, reason))
    language = descriptor["language"]
    out = out_dir(sample)
    core = ensure_core_slice()
    env = base_env(core)

    if language == "swift":
        swift = tool("swift")
        scratch = out / "swift-build"
        run(swift + ["build", "-c", "release", "--scratch-path", str(scratch)],
            cwd=folder)
        bin_path = subprocess.check_output(
            [str(part) for part in swift + ["build", "--show-bin-path", "-c", "release",
                                            "--scratch-path", str(scratch)]],
            cwd=str(folder), text=True).strip()
        exe = Path(bin_path) / "sampleMacSwiftTest"
        if not exe.is_file():
            fail("swift build did not produce %s" % exe)
        return {"cmd": [exe], "cwd": None, "env": env}

    entry = folder / descriptor["entry"]
    shared = (folder / descriptor["shared"]).resolve() if descriptor.get("shared") else None

    if language == "cpp":
        includes = [REPO_ROOT / "wrappers" / "cpp" / "include", core / "include"]
        sources = [entry] + ([shared] if shared else [])
        if sys.platform == "win32":
            compile_env, cl = msvc_env()
            exe = out / "sample.exe"
            cmd = [cl, "/nologo", "/std:c++17", "/EHsc", "/O2",
                   "/I" + str(includes[0]), "/I" + str(includes[1]),
                   "/Fo" + str(out) + "\\", "/Fe" + str(exe)] + [str(s) for s in sources]
            run(cmd, env=compile_env)
        else:
            compiler = shutil.which("c++") or shutil.which("clang++") or shutil.which("g++")
            if not compiler:
                fail("no C++ compiler on PATH")
            exe = out / "sample"
            run([compiler, "-std=c++17", "-O2",
                 "-I" + str(includes[0]), "-I" + str(includes[1]),
                 "-o", str(exe)] + [str(s) for s in sources])
        return {"cmd": [exe], "cwd": None, "env": env}

    if language == "python":
        env["PYTHONPATH"] = str(REPO_ROOT / "wrappers" / "python")
        return {"cmd": [sys.executable, entry], "cwd": None, "env": env}

    if language == "node":
        ensure_node_addon()
        return {"cmd": tool("node") + [entry], "cwd": None, "env": env}

    if language == "go":
        exe = out / ("sample.exe" if sys.platform == "win32" else "sample")
        run(tool("go") + ["build", "-o", str(exe), "."], cwd=folder)
        return {"cmd": [exe], "cwd": None, "env": env}

    if language == "java":
        jna = find_jna()
        classes = out / "classes"
        run(tool("javac") + ["-d", str(classes), "-cp", str(jna),
             REPO_ROOT / "wrappers" / "java" / "src" / "main" / "java" / "ai" / "kylinlab"
             / "kylinkeystore" / "KylinKeystore.java",
             shared, entry])
        classpath = str(classes) + os.pathsep + str(jna)
        return {"cmd": tool("java") + ["-cp", classpath, "ai.kylinlab.samples.Main"],
                "cwd": None, "env": env}

    if language == "kotlin":
        jars = kotlin_jars()
        jna = find_jna()
        classes = out / "classes"
        compiler_cp = os.pathsep.join(str(jars[key]) for key in (
            "compiler", "stdlib", "reflect", "script_runtime", "daemon",
            "coroutines", "trove4j", "annotations"))
        compile_cp = os.pathsep.join(str(jars[key]) for key in ("stdlib", "reflect"))
        compile_cp += os.pathsep + str(jna)
        run(tool("java") + ["-cp", compiler_cp,
             "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
             "-no-stdlib", "-no-reflect",
             "-classpath", compile_cp, "-d", str(classes),
             REPO_ROOT / "wrappers" / "kotlin" / "src" / "main" / "kotlin"
             / "ai" / "kylinlab" / "kylinkeystore" / "KylinKeystore.kt",
             shared, entry])
        runtime_cp = os.pathsep.join(
            [str(classes), str(jars["stdlib"]), str(jars["reflect"]),
             str(jars["annotations"]), str(jna)])
        return {"cmd": tool("java") + ["-cp", runtime_cp, "ai.kylinlab.samples.MainKt"],
                "cwd": None, "env": env}

    if language == "dart":
        try:
            run(tool("dart") + ["pub", "get", "--offline"], cwd=folder)
        except SystemExit:
            # A fresh CI runner has no prefetched pub cache: fetch normally.
            run(tool("dart") + ["pub", "get"], cwd=folder)
        exe = out / ("sample.exe" if sys.platform == "win32" else "sample")
        run(tool("dart") + ["compile", "exe", str(entry), "-o", str(exe)], cwd=folder)
        return {"cmd": [exe], "cwd": None, "env": env}

    if language == "rust":
        manifest = folder / "Cargo.toml"
        target_dir = out / "target"
        cargo_env = env.copy()
        cargo_env["CARGO_TARGET_DIR"] = str(target_dir)
        run(tool("cargo") + ["build", "--release", "--manifest-path", str(manifest)],
            env=cargo_env)
        package = re.search(r'^name\s*=\s*"([^"]+)"', manifest.read_text(encoding="utf-8"),
                            re.M).group(1)
        exe = target_dir / "release" / (package + (".exe" if sys.platform == "win32" else ""))
        if not exe.is_file():
            fail("cargo did not produce %s" % exe)
        return {"cmd": [exe], "cwd": None, "env": env, "statically_linked": True}

    if language == "js-lite":
        ensure_node_addon()
        module = ensure_js_lite_module()
        env["KYLINKEYSTORE_WASM"] = str(module)
        return {"cmd": tool("node") + [entry], "cwd": None, "env": env}

    fail("no build recipe for language '%s' (sample %s)" % (language, sample))


# ── acceptance ───────────────────────────────────────────────────────────────

def _run_ok(runner: dict, extra_args, env=None, stdin_value=None):
    return subprocess.run(
        [str(part) for part in runner["cmd"]] + list(extra_args),
        cwd=str(runner["cwd"]) if runner["cwd"] else None,
        env=env or runner["env"],
        input=stdin_value,
        capture_output=True, text=True)


def accept(sample: str) -> bool:
    folder, descriptor = meta(sample)
    language = descriptor["language"]
    log("\n== sample %s (%s, %s)" % (sample, language, descriptor["platform"]))
    runner = prepare(sample)
    core = ensure_core_slice()
    out = out_dir(sample)
    problems = []
    results = []

    def record(name, ok, detail=""):
        results.append((name, ok))
        log("  [%s] %s%s" % ("pass" if ok else "FAIL", name,
                              (" — " + detail) if detail else ""))
        if not ok:
            problems.append(name)

    # 1) self-test
    completed = _run_ok(runner, ["--self-test"])
    cases = re.findall(r"case=(E2E-\d+) result=(pass|fail|skip)", completed.stdout)
    expected = {"E2E-%02d" % number for number in range(1, 19)}
    observed = [case for case, _ in cases]
    allowed_skips = {"E2E-13", "E2E-16", "E2E-17", "E2E-18"}
    if language in ("rust", "swift"):
        allowed_skips.add("E2E-12")  # string type cannot carry invalid UTF-8
    bad = [case for case, result in cases
           if result == "fail" or (result == "skip" and case not in allowed_skips)]
    record("self-test exit 0", completed.returncode == 0,
           "exit=%d" % completed.returncode)
    record("self-test cases",
           set(observed) == expected and len(observed) == 18
           and not bad and not [c for c in observed if observed.count(c) > 1],
           "%d lines, missing=%s, unexpected=%s"
           % (len(cases), sorted(expected - set(observed)),
              sorted(bad)))

    # 2) an explicit missing-library path -> 2 (Rust links the core statically;
    #    the probe uses the Python wrapper's call-site hook and no environment).
    if runner.get("statically_linked"):
        record("missing-lib exit 2", True, "not applicable: statically linked")
    else:
        ok, detail = probe_missing_library(out)
        record("missing-lib exit 2", ok, detail)

    # 3) --set with a value on argv is rejected
    completed = _run_ok(runner, ["--set", "argv.name", "argv.value"])
    record("argv value rejected", completed.returncode == 1,
           "exit=%d" % completed.returncode)

    # 4) stdin round trip; --get prints only size + SHA-256 prefix
    entry = "kylinkeystore-sample-%s-%s" % (language, uuid.uuid4().hex[:8])
    value = "round-trip-%s" % uuid.uuid4().hex
    prefix = hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
    completed = _run_ok(runner, ["--set", entry], stdin_value=value)
    record("set from stdin", completed.returncode == 0, "exit=%d" % completed.returncode)
    completed = _run_ok(runner, ["--get", entry])
    expected = "size=%d sha256=%s" % (len(value.encode("utf-8")), prefix)
    record("get size+hash", completed.returncode == 0
           and completed.stdout.strip() == expected
           and value not in completed.stdout,
           "stdout=%r" % completed.stdout.strip())
    completed = _run_ok(runner, ["--exists", entry])
    record("exists true", completed.returncode == 0
           and completed.stdout.strip() == "exists=true")
    completed = _run_ok(runner, ["--delete", entry])
    record("delete", completed.returncode == 0)
    completed = _run_ok(runner, ["--exists", entry])
    record("exists false", completed.returncode == 0
           and completed.stdout.strip() == "exists=false")
    completed = _run_ok(runner, ["--get", entry])
    record("missing get fails", completed.returncode == 1,
           "exit=%d" % completed.returncode)

    log("  %s: %d/%d checks" % (sample,
                                sum(1 for _, ok in results if ok), len(results)))
    return not problems


def host_samples():
    return HOST_SAMPLES.get(HOST, ())


def cmd_list(_args) -> int:
    log("host: %s" % HOST)
    log("%-24s %-8s %-14s %-5s %s" % ("sample", "language", "platform", "form", "runnable"))
    for folder in sample_dirs():
        descriptor = json.loads((folder / "build.json").read_text(encoding="utf-8"))
        language = descriptor["language"]
        if folder.name in host_samples():
            state = "yes"
        elif language in TOOLCHAIN_BLOCKERS:
            state = "no: " + TOOLCHAIN_BLOCKERS[language]
        else:
            state = "no: other-platform sample"
        log("%-24s %-8s %-14s %-5s %s" % (folder.name, language,
                                          descriptor["platform"],
                                          descriptor["form"], state))
    return 0


def cmd_build(args) -> int:
    for sample in args.samples:
        log("build %s" % sample)
        runner = prepare(sample)
        log("  -> %s" % " ".join(str(part) for part in runner["cmd"]))
    return 0


def cmd_run(args) -> int:
    runner = prepare(args.sample)
    rest = args.rest[1:] if args.rest[:1] == ["--"] else args.rest
    command = [str(part) for part in runner["cmd"]] + rest
    log("  $ " + " ".join(command))
    return subprocess.call(command,
                           cwd=str(runner["cwd"]) if runner["cwd"] else None,
                           env=runner["env"])


def cmd_accept(args) -> int:
    ok = True
    for sample in args.samples:
        ok = accept(sample) and ok
    return 0 if ok else 1


def cmd_accept_all(args) -> int:
    selected = host_samples()
    skipped = [folder.name for folder in sample_dirs() if folder.name not in selected]
    log("accept-all on %s: %d samples; not in the host matrix: %s"
        % (HOST, len(selected), ", ".join(skipped) if skipped else "none"))
    ok = True
    deferred = []
    for sample in selected:
        try:
            ok = accept(sample) and ok
        except SystemExit as exc:
            message = str(exc)
            if any(marker in message for marker in
                   ("not on PATH", "not found", "Swift toolchain")):
                deferred.append((sample, message))
                log("  [defer] %s — %s" % (sample, message))
            else:
                raise
    if deferred:
        log("\nDeferred verification (toolchain absent on this host):")
        for sample, message in deferred:
            log("  - %s: %s" % (sample, message))
    if deferred and getattr(args, "strict", False):
        log("\naccept-all: FAIL (--strict: %d deferred item(s) are fatal, so the CI "
            "matrix is a real gate rather than a best-effort sweep)" % len(deferred))
        return 1
    log("\naccept-all: %s" % ("PASS" if ok and not deferred else
                              ("PASS (with deferred items)" if ok else "FAIL")))
    return 0 if ok else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="list samples and host runnability")
    build = sub.add_parser("build", help="build one or more samples")
    build.add_argument("samples", nargs="+")
    run_cmd = sub.add_parser("run", help="build and run a sample")
    run_cmd.add_argument("sample")
    run_cmd.add_argument("rest", nargs=argparse.REMAINDER)
    accept_cmd = sub.add_parser("accept", help="run Phase-2 acceptance checks")
    accept_cmd.add_argument("samples", nargs="+")
    accept_all = sub.add_parser("accept-all",
                                help="accept every host-runnable sample")
    accept_all.add_argument("--strict", action="store_true",
                            help="a missing toolchain is a failure, not a deferral")
    args = parser.parse_args(argv)
    return {
        "list": cmd_list,
        "build": cmd_build,
        "run": cmd_run,
        "accept": cmd_accept,
        "accept-all": cmd_accept_all,
    }[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
