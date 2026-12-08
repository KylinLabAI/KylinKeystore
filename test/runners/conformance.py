#!/usr/bin/env python3
"""Cross-language conformance orchestrator for KylinKeystore wrappers.

Loads ``test/fixtures/cases.json`` and drives every requested language wrapper
through the same stateful steps (delete / exists / set / get / backend). A case
passes only when every step's response matches the fixture exactly.

Each language runner is a long-lived JSON-lines RPC process:

    request:  {"op": "set", "name": "...", "value": "..."}
    response: {"ok": true}
              {"ok": false, "error": "not_found", "message": "..."}
              {"ok": true, "value": "..."}
              {"ok": true, "exists": true}
              {"ok": true, "backend": "os-keystore"}

Secret values travel only over that pipe. On a mismatch this script prints the
byte length and a SHA-256 prefix — never the value itself.

Usage:
    python test/runners/conformance.py --lang rust --lang go
    python test/runners/conformance.py --lang rust --no-build

Exit code 0 means every requested language matched every case.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from string import Template

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "test" / "fixtures" / "cases.json"
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from module_contract import (  # noqa: E402
    ContractError,
    clean_environment,
    host_platform_slug,
    native_file,
    resolve_library,
)


def fingerprint(value: str) -> str:
    """Describe a value without printing it."""
    data = value.encode("utf-8")
    return f"len={len(data)} sha256={hashlib.sha256(data).hexdigest()[:12]}"


def expand(value, variables: dict[str, str]):
    """Expand a fixture template or a ``{"repeat": {...}}`` generator."""
    if isinstance(value, dict) and "repeat" in value:
        spec = value["repeat"]
        return str(spec["text"]) * int(spec["count"])
    if not isinstance(value, str):
        return value
    return Template(value).safe_substitute(variables)


class RpcRunner:
    """One long-lived language runner process."""

    def __init__(self, lang: str, cmd: list[str], cwd: Path, env: dict[str, str]):
        self.lang = lang
        self.cmd = cmd
        self.cwd = cwd
        self.env = env
        self.proc: subprocess.Popen[str] | None = None

    def start(self) -> None:
        self.proc = subprocess.Popen(
            self.cmd,
            cwd=str(self.cwd),
            env=self.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )

    def request(self, payload: dict) -> dict:
        if self.proc is None or self.proc.stdin is None or self.proc.stdout is None:
            raise RuntimeError("runner is not running")
        self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            detail = ""
            if self.proc.poll() is not None and self.proc.stderr is not None:
                detail = self.proc.stderr.read().strip()
            raise RuntimeError(f"runner exited before replying: {detail}")
        return json.loads(line)

    def stop(self) -> None:
        if self.proc is None:
            return
        try:
            if self.proc.stdin is not None:
                self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()
        if self.proc.returncode not in (0, None) and self.proc.stderr is not None:
            detail = self.proc.stderr.read().strip()
            if detail:
                print(f"[{self.lang}] runner stderr:\n{detail}", file=sys.stderr)


def rust_runner(env: dict[str, str]) -> RpcRunner:
    return RpcRunner(
        "rust",
        ["cargo", "run", "--quiet", "-p", "kylinkeystore-conformance-runner"],
        REPO_ROOT,
        env,
    )


def go_runner(env: dict[str, str]) -> RpcRunner:
    return RpcRunner(
        "go",
        ["go", "run", "./cmd/conformance-runner"],
        REPO_ROOT / "wrappers" / "go",
        env,
    )


def python_runner(env: dict[str, str]) -> RpcRunner:
    return RpcRunner(
        "python",
        [sys.executable, str(REPO_ROOT / "wrappers" / "python" / "conformance_runner.py")],
        REPO_ROOT / "wrappers" / "python",
        env,
    )


def dart_runner(env: dict[str, str]) -> RpcRunner:
    # `dart` may be a .cmd/sh shim on Windows; CreateProcess only resolves
    # executables, so locate the real entry point first.
    dart = shutil.which("dart") or "dart"
    return RpcRunner(
        "dart",
        [dart, "run", "tool/conformance_runner.dart"],
        REPO_ROOT / "wrappers" / "dart",
        env,
    )


def _find_vcvarsall() -> Path | None:
    """Locate vcvars64.bat/vcvarsall.bat (vswhere first, then known layouts)."""
    vswhere = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")).joinpath(
        "Microsoft Visual Studio", "Installer", "vswhere.exe"
    )
    if vswhere.is_file():
        try:
            out = subprocess.run(
                [str(vswhere), "-latest", "-products", "*",
                 "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                 "-property", "installationPath"],
                capture_output=True, text=True, encoding="utf-8", timeout=30,
            ).stdout.strip().splitlines()
        except (OSError, subprocess.SubprocessError):
            out = []
        for line in out:
            candidate = Path(line.strip()) / "VC" / "Auxiliary" / "Build" / "vcvarsall.bat"
            if candidate.is_file():
                return candidate
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if not root:
            continue
        for candidate in sorted(Path(root).glob("Microsoft Visual Studio/*/*/VC/Auxiliary/Build/vcvarsall.bat")):
            if candidate.is_file():
                return candidate
    return None


def _build_cpp_runner(env: dict[str, str]) -> list[str]:
    """Compile the C++ JSON-lines runner on demand (outputs go to temp, never
    into the repo tree). Rebuild only when a source is newer than the binary."""
    sources = [
        REPO_ROOT / "wrappers" / "cpp" / "src" / "conformance_runner.cpp",
        REPO_ROOT / "wrappers" / "cpp" / "include" / "kylinkeystore.hpp",
        REPO_ROOT / "core" / "include" / "kylinkeystore.h",
    ]
    out_dir = Path(tempfile.gettempdir()) / "kylinkeystore" / "cpp-runner"
    out_dir.mkdir(parents=True, exist_ok=True)
    exe = out_dir / ("conformance_runner.exe" if os.name == "nt" else "conformance_runner")
    stale = (
        not exe.is_file()
        or any(s.stat().st_mtime > exe.stat().st_mtime for s in sources if s.is_file())
    )
    if not stale:
        return [str(exe)]

    inc = ["/I" + str(REPO_ROOT / "wrappers" / "cpp" / "include"),
           "/I" + str(REPO_ROOT / "core" / "include")]
    if os.name == "nt":
        vcvars = _find_vcvarsall()
        if vcvars is None:
            raise RuntimeError(
                "cpp: no MSVC vcvarsall.bat found (vswhere + standard layouts); "
                "install the MSVC C++ toolset or run without --lang cpp"
            )
        # NOTE: shell=True is required here — the list form passes `/c` with
        # backslash-escaped quotes that cmd.exe misparses. `/Fo` names the .obj
        # explicitly so the spec never ends in `\"` (which MSVC's argv parser
        # would treat as an escaped quote).
        obj = out_dir / "conformance_runner.obj"
        cmd = (
            f'"{vcvars}" x64 >nul 2>&1 && cl /nologo /std:c++17 /EHsc /utf-8 /O2 '
            f'{" ".join(inc)} /Fe:"{exe}" /Fo:"{obj}" '
            f'"{sources[0]}"'
        )
        proc = subprocess.run(cmd, shell=True, cwd=str(out_dir), env=env,
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace")
    else:
        compiler = shutil.which("c++") or shutil.which("clang++")
        if compiler is None:
            raise RuntimeError("cpp: no c++/clang++ compiler on PATH")
        argv = [compiler, "-std=c++17", "-O2", *sum(
            (["-I", str(p)] for p in
             (REPO_ROOT / "wrappers" / "cpp" / "include", REPO_ROOT / "core" / "include")),
            []),
            str(sources[0]), "-o", str(exe), "-ldl"]
        proc = subprocess.run(argv, cwd=str(out_dir), env=env,
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace")
    if proc.returncode != 0 or not exe.is_file():
        raise RuntimeError(
            "cpp: runner build failed:\n" + (proc.stdout + proc.stderr)[-4000:]
        )
    return [str(exe)]


def cpp_runner(env: dict[str, str]) -> RpcRunner:
    return RpcRunner("cpp", _build_cpp_runner(env), REPO_ROOT, env)


def _override_jar(env: dict[str, str], patterns: list[str]) -> Path | None:
    """ONLY the `KYLINKEYSTORE_EXTRA_JARS` override — no cache scan.

    The override is an explicit pin: CI provisioners hand flat temp-dir paths
    (`$RUNNER_TEMP/kk-jars/annotations-23.0.0.jar`) that carry no group
    directory, so no `require` substring can be applied to them. Entries needing
    version capping call this FIRST (override wins) and use the capped cache
    scan for the miss — never the whole-cache scan (see _kotlin_deps).
    """
    override = env.get("KYLINKEYSTORE_EXTRA_JARS", "")
    for part in override.split(os.pathsep):
        if part and any(fnmatch.fnmatch(Path(part).name, p) for p in patterns):
            candidate = Path(part)
            if candidate.is_file():
                return candidate
    return None


def _find_jar(
    env: dict[str, str],
    patterns: list[str],
    *,
    require: str | None = None,
) -> Path | None:
    """Locate one dependency jar: `KYLINKEYSTORE_EXTRA_JARS` override first,
    then the well-known offline caches. Picks the highest version among the
    matches and skips Gradle-instrumented caches (`jars-9`, `transforms`),
    whose jars only load inside a Gradle runtime. `require` is a plain path
    substring (e.g. `org.jetbrains`)."""
    override = env.get("KYLINKEYSTORE_EXTRA_JARS", "")
    for part in override.split(os.pathsep):
        if part and any(fnmatch.fnmatch(Path(part).name, p) for p in patterns):
            candidate = Path(part)
            if candidate.is_file():
                return candidate

    def acceptable(candidate: Path) -> bool:
        text = str(candidate)
        if "jars-9" in text or "transforms" in text:
            return False  # gradle-instrumented: needs gradle runtime classes
        if require is not None and require not in text:
            return False
        return True

    def version_key(candidate: Path) -> tuple[int, ...]:
        found = re.search(r"(\d+(?:\.\d+)*)", candidate.name)
        if not found:
            return ()
        return tuple(int(p) for p in found.group(1).split("."))

    matches: list[Path] = []
    for root in (Path.home() / ".gradle" / "caches",
                 Path.home() / ".m2" / "repository"):
        if not root.is_dir():
            continue
        for pattern in patterns:
            matches.extend(c for c in root.rglob(pattern)
                           if c.is_file() and acceptable(c))
    if not matches:
        return None
    return max(matches, key=version_key)


def _java_deps(env: dict[str, str]) -> list[Path]:
    jna = _find_jar(env, ["jna-5*.jar"])
    gson = _find_jar(env, ["gson-2*.jar"])
    missing = [
        name for name, jar in (("JNA", jna), ("gson", gson)) if jar is None
    ]
    if missing:
        raise RuntimeError(
            "java: missing dependency jar(s): "
            + ", ".join(missing)
            + ". Set KYLINKEYSTORE_EXTRA_JARS to the jar paths ("
            + os.pathsep
            + "-separated) or populate the gradle/maven offline cache."
        )
    return [jna, gson]  # type: ignore[list-item]


def _kotlin_deps(env: dict[str, str]) -> dict[str, Path]:
    """Compiler + runtime jars for the offline kotlin-compiler-embeddable.

    The embeddable compiler declares a RUNTIME dependency closure in its POM
    (verified against kotlin-compiler-embeddable 1.9.22: kotlin-stdlib,
    kotlin-script-runtime, kotlin-reflect, kotlin-daemon-embeddable, trove4j;
    the 2.x line additionally links kotlinx-coroutines-core-jvm). Shipping only
    the compiler jar yields a classpath that LOOKS complete and dies at compiler
    init with a different NoClassDefFoundError for each missing entry
    (KMappedMarker -> stdlib variant, ReflectJvmMapping -> kotlin-reflect,
    CoroutineScope -> coroutines), so the closure is declared here as a table
    instead of being discovered one stack trace at a time.

    Every entry is matched by its exact artifact-name shape (see the `re`
    column): sibling variants in a gradle/maven cache (-common / -js / -jdk7 /
    -jdk8 / -metadata / -sources) carry none of the runtime classes and must
    never be classified as the artifact. `capped` entries must agree with the
    compiler's language version (matched major, capped at its minor) because
    the compiler cannot read newer metadata; the rest are independent.

    Resolution order per entry: (1) the KYLINKEYSTORE_EXTRA_JARS override (an
    explicit pin — CI provisioners hand flat paths, so no group filter applies
    to it); (2) for `capped` entries ONLY, the version-capped cache scan below —
    never the whole-cache scan, which would pick the NEWEST stdlib regardless of
    the compiler's version (a 2.2.20 stdlib against a 1.9.22 compiler makes every
    stdlib symbol unresolvable); (3) for non-capped entries, the whole-cache scan.
    """
    compiler = _override_jar(env, ["kotlin-compiler-embeddable-*.jar"])
    # Same exact-name-shape rule as the table entries: a -sources/-javadoc
    # override is not the compiler.
    if compiler is not None and not _plain_jar("kotlin-compiler-embeddable").match(compiler.name):
        compiler = None
    if compiler is None:
        compiler = _find_jar(env, ["kotlin-compiler-embeddable-*.jar"])
    wanted: dict[str, Path | None] = {"compiler": compiler}
    for key, glob, artifact_re, capped, require in KOTLIN_TOOL_JARS:
        # An override that does not match the exact artifact shape is not the
        # artifact: drop it and let the cache scan (or the loud error) decide.
        found = _override_jar(env, [glob])
        if found is not None and not artifact_re.match(found.name):
            found = None
        wanted[key] = found
    if compiler is not None:
        found = re.search(r"(\d+)\.(\d+)", compiler.name)
        if found:
            ckey = (int(found.group(1)), int(found.group(2)))
            for key, glob, artifact_re, capped, require in KOTLIN_TOOL_JARS:
                if wanted[key] is not None:
                    continue
                if not capped:
                    found = _find_jar(env, [glob], require=require)
                    if found is not None and artifact_re.match(found.name):
                        wanted[key] = found
                    continue
                artifact = glob.rsplit("-", 1)[0]
                candidates: list[Path] = []
                for root in (Path.home() / ".gradle" / "caches",
                             Path.home() / ".m2" / "repository"):
                    if not root.is_dir():
                        continue
                    candidates.extend(
                        c for c in root.rglob(glob)
                        if c.is_file()
                        and artifact_re.match(c.name)
                        and "jars-9" not in str(c) and "transforms" not in str(c)
                        and artifact in c.parts
                        and (m2 := re.search(r"(\d+)\.(\d+)", c.name))
                        and (int(m2.group(1)), int(m2.group(2))) <= ckey
                    )
                if candidates:
                    wanted[key] = max(
                        candidates,
                        key=lambda c: tuple(
                            int(p) for p in
                            re.search(r"(\d+(?:\.\d+)*)", c.name).group(1).split(".")  # type: ignore[union-attr]
                        ),
                    )
    missing = [name for name, jar in wanted.items() if jar is None]
    if missing:
        raise RuntimeError(
            "kotlin: missing jar(s): "
            + ", ".join(missing)
            + ". Set KYLINKEYSTORE_EXTRA_JARS to the jar paths ("
            + os.pathsep
            + "-separated) or populate the gradle offline cache."
        )
    return wanted  # type: ignore[return-value]


def _build_java_runner(env: dict[str, str]) -> list[str]:
    """javac the wrapper + runner into temp (never the repo tree); recompile
    only when a source is newer than the newest class file."""
    src_root = REPO_ROOT / "wrappers" / "java" / "src" / "main" / "java"
    sources = sorted(src_root.rglob("*.java"))
    if not sources:
        raise RuntimeError("java: no sources under " + str(src_root))
    out_dir = Path(tempfile.gettempdir()) / "kylinkeystore" / "java-classes"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = out_dir / "build.stamp"
    newest_src = max(s.stat().st_mtime for s in sources)
    if stamp.is_file() and stamp.stat().st_mtime >= newest_src:
        jars = _java_deps(env)
        return ["-cp", os.pathsep.join([str(out_dir)] + [str(j) for j in jars]),
                "ai.kylinlab.kylinkeystore.ConformanceRunner"]

    jars = _java_deps(env)
    classpath = os.pathsep.join(str(j) for j in jars)
    proc = subprocess.run(
        ["javac", "-encoding", "UTF-8", "-cp", classpath,
         "-d", str(out_dir)] + [str(s) for s in sources],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError("java: javac failed:\n" + (proc.stdout + proc.stderr)[-4000:])
    stamp.write_text("ok", encoding="utf-8")
    return ["-cp", os.pathsep.join([str(out_dir)] + [str(j) for j in jars]),
            "ai.kylinlab.kylinkeystore.ConformanceRunner"]


def java_runner(env: dict[str, str]) -> RpcRunner:
    return RpcRunner("java", ["java"] + _build_java_runner(env), REPO_ROOT, env)


def _build_kotlin_runner(env: dict[str, str]) -> list[str]:
    """Compile the Kotlin wrapper + runner with the offline embeddable compiler
    into temp (never the repo tree); recompile only when a source is newer than
    the build stamp."""
    src_root = REPO_ROOT / "wrappers" / "kotlin" / "src" / "main" / "kotlin"
    sources = sorted(src_root.rglob("*.kt"))
    if not sources:
        raise RuntimeError("kotlin: no sources under " + str(src_root))
    deps = _kotlin_deps(env)
    out_dir = Path(tempfile.gettempdir()) / "kylinkeystore" / "kotlin-classes"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = out_dir / "build.stamp"
    newest_src = max(s.stat().st_mtime for s in sources)
    # The wrapper's own compile/run classpath: the stdlib it links against plus
    # the two jars the wrapper imports (JNA, gson). The compiler's runtime
    # closure stays in `tool_cp` — a wrapper does not need the compiler's
    # internals on its classpath.
    cp_jars = [deps["stdlib"], deps["annotations"],
               *_java_deps(env)]
    cp = os.pathsep.join(str(j) for j in cp_jars)
    if not (stamp.is_file() and stamp.stat().st_mtime >= newest_src):
        tool_cp = os.pathsep.join(
            str(deps[k]) for k in
            ("compiler", "stdlib", "reflect", "script-runtime",
             "daemon-embeddable", "coroutines", "annotations", "trove4j")
        )
        proc = subprocess.run(
            ["java", "-cp", tool_cp,
             "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
             "-no-stdlib", "-classpath", cp, "-d", str(out_dir)]
            + [str(s) for s in sources],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if proc.returncode != 0:
            raise RuntimeError(
                "kotlin: kotlinc failed:\n" + (proc.stdout + proc.stderr)[-4000:]
            )
        stamp.write_text("ok", encoding="utf-8")
    return ["-cp", os.pathsep.join([str(out_dir)] + [str(j) for j in cp_jars]),
            "ai.kylinlab.kylinkeystore.ConformanceRunnerKt"]


def kotlin_runner(env: dict[str, str]) -> RpcRunner:
    return RpcRunner("kotlin", ["java"] + _build_kotlin_runner(env), REPO_ROOT, env)


def _find_node_gyp(env: dict[str, str]) -> list[str]:
    """Command prefix that runs node-gyp's bin script, resolved offline:
    explicit override, npm's bundled copy (npm ships node-gyp precisely so
    `npm install` can build addons without a network fetch), then a PATH hit.
    The bundled copy is a .js file, so it runs through `node` directly."""
    override = env.get("NODE_GYP_JS") or env.get("KYLINKEYSTORE_NODE_GYP", "")
    if override and Path(override).is_file():
        return ["node", override] if override.endswith(".js") else [override]
    bundled = [
        Path(os.environ.get("APPDATA", "")) / "npm" / "node_modules" / "npm"
        / "node_modules" / "node-gyp" / "bin" / "node-gyp.js",
        Path("/usr/local/lib/node_modules/npm/node_modules/node-gyp/bin/node-gyp.js"),
        Path("/usr/lib/node_modules/npm/node_modules/node-gyp/bin/node-gyp.js"),
        Path("/opt/homebrew/lib/node_modules/npm/node_modules/node-gyp/bin/node-gyp.js"),
        Path("/usr/share/nodejs/node-gyp/bin/node-gyp.js"),
    ]
    for candidate in bundled:
        if candidate.is_file():
            return ["node", str(candidate)]
    found = shutil.which("node-gyp")
    if found:
        if found.lower().endswith((".cmd", ".bat")):
            # CreateProcess cannot run a batch shim directly; cmd.exe can.
            return ["cmd", "/c", found]
        return [found]  # unix shebang shim — executable as-is
    raise RuntimeError(
        "node: node-gyp not found. Set NODE_GYP_JS to node-gyp.js, install "
        "node-gyp globally, or use the npm-bundled copy (npm ships one)."
    )


def _build_node_runner(env: dict[str, str]) -> list[str]:
    """Build the raw-N-API addon if stale (zero npm dependencies; output
    stays under wrappers/node/build/, gitignored) and return the node command
    for the JSON-lines runner."""
    wrapper = REPO_ROOT / "wrappers" / "node"
    addon = wrapper / "build" / "Release" / "kylinkeystore.node"
    sources = [wrapper / "native" / "kylinkeystore.c", wrapper / "binding.gyp"]
    stale = not addon.is_file() or any(
        s.is_file() and s.stat().st_mtime > addon.stat().st_mtime
        for s in sources
    )
    if stale:
        proc = subprocess.run(
            _find_node_gyp(env) + ["rebuild"],
            cwd=str(wrapper),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0 or not addon.is_file():
            raise RuntimeError(
                "node: node-gyp rebuild failed:\n"
                + (proc.stdout + proc.stderr)[-4000:]
            )
    node = shutil.which("node") or "node"
    return [node, str(wrapper / "tool" / "conformance-runner.js")]


def node_runner(env: dict[str, str]) -> RpcRunner:
    return RpcRunner(
        "node", _build_node_runner(env), REPO_ROOT / "wrappers" / "node", env
    )


def _wasm_module(env: dict[str, str]) -> Path:
    """Locate the built WASM core module: `KYLINKEYSTORE_WASM`, then the
    scripts/build.py layout (release before debug)."""
    explicit = env.get("KYLINKEYSTORE_WASM")
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise RuntimeError(f"js-lite: KYLINKEYSTORE_WASM does not exist: {path}")
        return path
    for profile in ("release", "debug"):
        for path in sorted(
            REPO_ROOT.glob(
                f"build/*/*/obj/cargo/wasm32-unknown-unknown/{profile}/kylinkeystore.wasm"
            )
        ):
            if path.is_file():
                return path
    raise RuntimeError(
        "js-lite: no WASM core module found; run "
        "`python scripts/build.py build --platform any --lang js-lite` "
        "or set KYLINKEYSTORE_WASM"
    )


def _build_js_lite_runner(env: dict[str, str]) -> list[str]:
    """Run the Web binding's JSON-lines runner over the WASM core module.

    The Web binding owns no storage, so its host imports are bound to the repo's
    native Node addon (`conformance-runner.js` requires `wrappers/node`): the run
    proves the Web path reaches a real OS keystore, not a mock. Ensure that addon
    exists, then point the runner at the module.
    """
    wasm = _wasm_module(env)
    env["KYLINKEYSTORE_WASM"] = str(wasm)
    _build_node_runner(env)  # the host adapter must be built (stale-checked)
    node = shutil.which("node") or "node"
    return [
        node,
        str(REPO_ROOT / "wrappers" / "js-lite" / "tool" / "conformance-runner.js"),
    ]


def js_lite_runner(env: dict[str, str]) -> RpcRunner:
    return RpcRunner(
        "js-lite", _build_js_lite_runner(env), REPO_ROOT / "wrappers" / "js-lite", env
    )


def _build_swift_runner(env: dict[str, str]) -> list[str]:
    """Build the Swift package, then run the built runner binary.

    `swift run` must NOT be used: SwiftPM writes its build log to the same
    stdout the JSON-lines protocol uses, so the first "response" the
    orchestrator read would be a compiler line. The build output is consumed
    here and only the freshly built executable becomes the runner command.
    """
    wrapper = REPO_ROOT / "wrappers" / "swift"
    swift = shutil.which("swift") or "swift"
    proc = subprocess.run(
        [swift, "build", "-c", "release",
         "--product", "kylinkeystore-conformance-runner"],
        cwd=str(wrapper),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(
            "swift: swift build failed:\n" + (proc.stdout + proc.stderr)[-4000:]
        )
    binary = wrapper / ".build" / "release" / "kylinkeystore-conformance-runner"
    if os.name == "nt":
        binary = binary.with_suffix(".exe")
    if not binary.is_file():
        raise RuntimeError("swift: runner binary missing after build: " + str(binary))
    return [str(binary)]


def swift_runner(env: dict[str, str]) -> RpcRunner:
    return RpcRunner(
        "swift", _build_swift_runner(env), REPO_ROOT / "wrappers" / "swift", env
    )


RUNNERS = {
    "rust": rust_runner,
    "go": go_runner,
    "python": python_runner,
    "dart": dart_runner,
    "cpp": cpp_runner,
    "java": java_runner,
    "kotlin": kotlin_runner,
    "node": node_runner,
    "js-lite": js_lite_runner,
    "swift": swift_runner,
}

# A jar whose artifact name is exactly `kotlin-<name>-<semver>.jar` (no variant
# suffix). The "plain" shape rule exists because a gradle/maven cache also holds
# -common / -js / -jdk7 / -jdk8 / -metadata / -sources / -javadoc siblings that
# carry none of the runtime classes (see _kotlin_deps).
def _plain_jar(artifact: str) -> re.Pattern[str]:
    return re.compile(r"^" + re.escape(artifact) + r"-\d+(?:\.\d+)*(?:-RC\d+)?\.jar$")


# The tool classpath of the offline kotlin-compiler-embeddable, i.e. the
# RUNTIME dependency closure its POM declares. `(key, glob, name-shape,
# version-capped-to-the-compiler, group-substring)`. See _kotlin_deps for why
# each entry is there and why the name shape is pinned. The last column is the
# `_find_jar` `require` path substring, which must match BOTH cache layouts —
# gradle (`org.jetbrains/...`, dot-separated) and m2 (`org/jetbrains/...`,
# slash-separated) — so only a substring present in both works.
# `annotations-*.jar` alone also matches `com.android.tools:annotations` (a
# DIFFERENT artifact whose 31.x version beats org.jetbrains' 23.x on version_key
# and carries none of the `org.jetbrains.annotations` classes), so the group
# must be anchored; `jetbrains` anchors it without pinning one separator.
KOTLIN_TOOL_JARS = (
    ("stdlib", "kotlin-stdlib-*.jar", _plain_jar("kotlin-stdlib"), True, None),
    ("reflect", "kotlin-reflect-*.jar", _plain_jar("kotlin-reflect"), True, None),
    ("script-runtime", "kotlin-script-runtime-*.jar",
     _plain_jar("kotlin-script-runtime"), True, None),
    ("daemon-embeddable", "kotlin-daemon-embeddable-*.jar",
     _plain_jar("kotlin-daemon-embeddable"), True, None),
    # The 2.x compiler links coroutines; the artifact is a JVM multiplatform
    # target, so its name carries the `-jvm` suffix and it is NOT version-capped.
    ("coroutines", "kotlinx-coroutines-core-jvm-*.jar",
     _plain_jar("kotlinx-coroutines-core-jvm"), False, "kotlinx"),
    ("annotations", "annotations-*.jar", _plain_jar("annotations"),
     False, "jetbrains"),
    ("trove4j", "trove4j-*.jar", _plain_jar("trove4j"),
     False, "trove4j"),
)


def build_core(env: dict[str, str]) -> Path:
    """Build through the canonical entry, then stage into the app-owned bundle.

    `env` is kept for callers that prepare a clean child environment; the build
    entry applies the same clean-environment policy itself and owns the target
    triple, profile and output layout.
    """
    import build as build_script  # noqa: PLC0415  (single build authority)

    slug = host_platform_slug()
    root = build_script.build_dir(slug, "debug")
    built = build_script.build_core(root, slug, "debug")
    if built is None or not Path(built).is_file():
        raise SystemExit(
            "cargo build did not produce the core library for %s under %s" % (slug, root))
    return stage_bundle_library(built, slug, "debug")


def core_library(explicit: str | Path | None = None) -> Path:
    """Resolve the core from an explicit call-site path or the app-owned bundle."""
    if explicit:
        path = Path(explicit).resolve()
        if not path.is_file():
            raise SystemExit(f"explicit core library does not exist: {path}")
        return path
    try:
        return resolve_library(roots=[REPO_ROOT], platform_slug=host_platform_slug())
    except ContractError as exc:
        raise SystemExit(str(exc)) from exc


def stage_bundle_library(library: Path, platform_slug: str | None = None,
                         config: str = "release") -> Path:
    """Stage the resolved core into the app-owned bundle used by every wrapper."""
    slug = platform_slug or host_platform_slug()
    folder = "bin" if slug.startswith("windows-") else "lib"
    destination = REPO_ROOT / "build" / slug / config / folder / native_file(slug)
    source = Path(library).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source != destination.resolve():
        shutil.copy2(source, destination)
    return destination


def expand_expect(expect: dict, variables: dict[str, str]) -> dict:
    """Expand `$` templates inside a step's expectation."""
    expanded: dict = {}
    for key, value in expect.items():
        if key == "value" and isinstance(value, str):
            expanded[key] = expand(value, variables)
        else:
            expanded[key] = value
    return expanded


def check(expect: dict, response: dict) -> str | None:
    """Return a redacted problem description, or None when the step matched."""
    if not response.get("ok", False):
        got = response.get("error", "unknown")
        if "error" in expect:
            if got != expect["error"]:
                return f"expected error {expect['error']!r}, got {got!r}"
            return None
        return f"expected success, got error {got!r}"

    if "error" in expect:
        return f"expected error {expect['error']!r}, got success"

    if "value" in expect:
        if "value" not in response:
            return "expected a value, got none"
        expected = expect["value"]
        got = response["value"]
        if got != expected:
            return f"value mismatch (expected {fingerprint(expected)}, got {fingerprint(got)})"
        return None

    if "exists" in expect:
        if response.get("exists") != expect["exists"]:
            return f"expected exists={expect['exists']!r}, got {response.get('exists')!r}"
        return None

    if "backend" in expect:
        if response.get("backend") != expect["backend"]:
            return f"expected backend={expect['backend']!r}, got {response.get('backend')!r}"
        return None

    return None


def run_case(runner: RpcRunner, case: dict, namespace: str, run_id: str):
    """Run one case; return (names used, list of step problems)."""
    variables = {"ns": namespace, "run": run_id, "case": case["name"]}
    for key, value in case.get("vars", {}).items():
        variables[key] = expand(value, variables)

    names: list[str] = []
    problems: list[str] = []

    for index, step in enumerate(case["steps"], start=1):
        name = expand(step.get("name", ""), variables)
        names.append(name)
        payload = {"op": step["op"], "name": name}
        if "value" in step:
            payload["value"] = expand(step["value"], variables)

        expect = expand_expect(step.get("expect", {"ok": True}), variables)
        try:
            response = runner.request(payload)
        except Exception as exc:  # noqa: BLE001 - surfaced as a step failure
            problems.append(f"step {index} ({step['op']}): runner error: {exc}")
            break

        problem = check(expect, response)
        if problem:
            problems.append(f"step {index} ({step['op']}): {problem}")

    return names, problems


def cleanup(runner: RpcRunner, names: list[str]) -> None:
    """Best-effort delete of every name the case touched."""
    for name in names:
        try:
            runner.request({"op": "delete", "name": name})
        except Exception:  # noqa: BLE001 - cleanup must never mask the result
            return


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lang", action="append", choices=sorted(RUNNERS), required=True)
    parser.add_argument(
        "--no-build",
        action="store_true",
        help="skip `cargo build -p kylinkeystore` (the library must already exist)",
    )
    parser.add_argument(
        "--library",
        help="explicit core library path; it is staged into the app-owned bundle "
             "and is exclusive, with no environment or system-library fallback",
    )
    args = parser.parse_args()

    fixture = json.loads(FIXTURES.read_text(encoding="utf-8"))
    cases = fixture["cases"]
    if not cases:
        raise SystemExit("no conformance cases")

    env = clean_environment(os.environ)
    if args.library:
        library = stage_bundle_library(core_library(args.library))
    elif args.no_build:
        library = stage_bundle_library(core_library())
    else:
        library = build_core(env)
    print(f"core library: {library}")

    run_id = f"{os.getpid()}-{time.time_ns()}"
    total_steps = sum(len(case["steps"]) for case in cases)
    passed = 0
    failed = 0

    for lang in args.lang:
        try:
            runner = RUNNERS[lang](env)
            runner.start()
        except Exception as exc:  # noqa: BLE001 - reported as a language failure
            print(f"[{lang}] FAIL: cannot start runner: {exc}")
            failed += total_steps
            continue

        all_names: list[str] = []
        try:
            for case in cases:
                names, problems = run_case(runner, case, fixture["namespace"], run_id)
                all_names.extend(names)
                if problems:
                    failed += len(problems)
                    for problem in problems:
                        print(f"[{lang}] FAIL {case['name']} {problem}")
                else:
                    passed += len(case["steps"])
                    print(f"[{lang}] PASS {case['name']}")
        finally:
            cleanup(runner, all_names)
            runner.stop()

    print(f"\nconformance: {passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
