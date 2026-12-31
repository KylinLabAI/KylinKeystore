#!/usr/bin/env python3
"""Fail-closed shape-coverage gate: discovered surface -> emitted pipeline step.

This is the second axis, alongside channel reconciliation. Channel audits ask
"does every declared channel have a step?"; this gate asks "does every observed
surface have the steps its shape obliges?". A legal asset name plus a green
pipeline is not a pass.

Inputs (all read-only, no network, no build):

* ``--shape``        the discovery record (``ci/repo-shape.json``)
* ``--generated-dir`` directory holding the generated YAML pipeline(s)
* ``--build-py``     the generated ``scripts/build.py``

Both evidence sources are parsed structurally: pipeline YAML is loaded with
``yaml.safe_load_all`` and only values of command-bearing keys (``run`` /
``commands`` / ``script`` / ``cmd`` / ``command`` / ``entrypoint``) count;
``scripts/build.py`` is parsed with ``ast`` and only string arguments to actual
command-executing calls count. Comments, prose, ``name:`` labels, docstrings and
``help=`` text never count as evidence. Binding (``package --lang``) and CI-slice
obligations are evaluated per generated workflow file for standalone/GitHub files,
and per Woodpecker track group (``ci-*`` / ``release-*``) for Woodpecker-schema
files, so deleting a row from one file fails and the finding names the file(s).
Exit codes:

* ``0`` obligations fully covered (or a valid, unexpired named exemption)
* ``1`` coverage gap, declaration conflict, or an expired/incomplete exemption
* ``2`` missing or unparseable input

There is intentionally no warning mode, no ``--allow-missing``, no
``--skip-shape`` and no environment-variable bypass.
"""

from __future__ import annotations

import argparse
import ast
import datetime as _dt
import json
import re
import sys
from pathlib import Path

GATE_STEM = "audit_shape_coverage.py"
EXEMPTION_REQUIRED = ("surface", "owner", "reason", "signed_at",
                      "expires_at", "linked_plan")
EXEMPTION_MAX_DAYS = 90
# One core slice per registered platform. The platform matrix authority is the
# Engine §3 capability table; this tuple is the shape gate's expected PUBLISH-TIME
# delivery set, not a second definition of the capability matrix. It deliberately
# does NOT contain `android-x64`: that slug is a CI slice, never a publish asset
# (Engine §3.2). Adding it here would create a release slot no device needs.
CORE_PLATFORMS = ("darwin-x64", "darwin-arm64", "windows-x64", "linux-x64",
                  "ios-arm64", "android-arm64", "ohos-desktop-arm64", "ohos-mobile-arm64")
# Engine §3.1 environment-policy CI-slice set (decided in §3.2). This is NOT a
# copy of the capability matrix: it is the expected slice policy that the
# generated build.py's own CI_SLICE_SLUGS must agree with (double reconciliation).
EXPECTED_CI_SLICES = ("ios-sim-arm64", "ios-sim-x64", "android-x64")
LANG_CALL_RE = re.compile(r"package\s+--lang\s+([a-z][a-z0-9-]*)")
PLATFORM_CALL_RE = re.compile(r"build\s+--platform\s+([a-z0-9-]+)")
CI_SLICE_CMD_RE = re.compile(r"package\s+--platform\s+(\S+)\s+--slices")
LITERAL_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
GHA_EXPR_RE = re.compile(r"\$\{\{[^{}]*\}\}")


def _normalise_gha(command: str) -> str:
    """Collapse a quoted GitHub Actions expression into one token.

    Templates write ``--platform "${{ matrix.platform }}"``; the quotes and the
    inner whitespace must not break command-shape matching, or a correctly
    generated GitHub pipeline would be reported as missing its slice step.
    """
    collapsed = GHA_EXPR_RE.sub(
        lambda match: "${{" + re.sub(r"\s+", "", match.group(0)[3:-2]) + "}}",
        command)
    return re.sub(r'"\s*(\$\{\{[^{}]*\}\})\s*"', r"\1", collapsed)
# Only these YAML keys hold executable commands. GHA uses `run:`; Woodpecker
# uses `commands:`. A `name:`/`description:`/`help:` value is documentation,
# never evidence of a step.
COMMAND_KEYS = frozenset({"run", "commands", "script", "cmd", "command",
                          "entrypoint"})
# Only calls that actually EXECUTE something may contribute build.py evidence.
# log()/print()/add_argument(help=...) are prose, not emitted steps.
EXEC_CALL_NAMES = frozenset({
    "run", "run_cmd", "run_step", "check_call", "check_output", "Popen",
    "call", "system", "exec_command", "sh", "execute",
})

try:
    import yaml
except ImportError:  # pragma: no cover - fail closed, never guess
    yaml = None


APP_SIM_SLUG_RE = re.compile(r"^(?:%s)$" % "|".join(re.escape(s) for s in EXPECTED_CI_SLICES))
APP_SIM_BUILD_RE = re.compile(r"build\s+--platform\s+(\S+)")
APP_SIM_PUBLISH_RE = re.compile(r"publish\s+--platform\s+(\S+)")


def _app_sim_parity_findings(shape: dict, commands: list, declared_slices,
                             required=None) -> list:
    """App-shaped parity: every required native-SDK slice needs a CI row.

    Simulator/emulator slices are verification artifacts only: each required
    slug must have a dedicated build + `package --slices` invocation with
    `--allow-cross --strict`, must be declared in the generated script's slice
    set, and must never appear in a publish invocation.
    """
    required = required if required is not None else (
        shape.get("native_sdk_slices") or [])
    if not required or shape["surfaces"].get("sdk_core"):
        return []
    findings = []
    declared = set(declared_slices or ())
    build_rows = {}
    package_rows = {}
    for command in commands:
        match = CI_SLICE_CMD_RE.search(_normalise_gha(command))
        if match:
            package_rows.setdefault(match.group(1), []).append(command)
        match = APP_SIM_BUILD_RE.search(_normalise_gha(command))
        if match:
            build_rows.setdefault(match.group(1), []).append(command)
    for slug in required:
        if slug not in declared:
            findings.append("app parity: generated build.py does not declare "
                            "CI slice %s" % slug)
        builds = build_rows.get(slug, [])
        if not any("--allow-cross" in c and "--strict" in c for c in builds):
            findings.append("app parity: missing `build --platform %s "
                            "--allow-cross --strict` row" % slug)
        packages = package_rows.get(slug, [])
        if not any("--allow-cross" in c and "--strict" in c for c in packages):
            findings.append("app parity: missing `package --platform %s "
                            "--slices --allow-cross --strict` row" % slug)
        for command in commands:
            match = APP_SIM_PUBLISH_RE.search(_normalise_gha(command))
            if match and match.group(1) == slug:
                findings.append("app parity: simulator/emulator slice %s "
                                "must never be a publish row" % slug)
                break
    return findings


def _required_app_slices(shape: dict, lock_slices=None) -> list:
    """Complete required slice set, fail-closed on partial iOS/Android declarations.

    An iOS native SDK always requires BOTH simulator slices and an Android
    native SDK requires ``android-x64``; a shape record that lists only one iOS
    simulator slice is stale and must not narrow the obligation to that subset.
    """
    required = set(shape.get("native_sdk_slices") or [])
    if lock_slices:
        required.update(str(item) for item in lock_slices)
    if any(slug.startswith("ios-") for slug in required):
        required.update(("ios-sim-arm64", "ios-sim-x64"))
    if any(slug.startswith("android-") for slug in required):
        required.add("android-x64")
    return sorted(required)


def _repo_staleness_findings(shape: dict, repo: Path) -> tuple:
    """Compare the committed shape record against live discovery (fail closed).

    Returns (findings, discovered_native_slices). A record that omits a surface
    or a lock-derived native slice requirement is stale and fails the gate.
    """
    import importlib.util  # noqa: PLC0415
    discover_path = Path(__file__).resolve().parent / "discover_repo_shape.py"
    spec = importlib.util.spec_from_file_location(
        "_kylin_shape_discovery_for_gate", discover_path)
    if spec is None or spec.loader is None:
        raise ValueError("cannot load shape discovery script: %s" % discover_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    try:
        discovered = module.discover(Path(repo).resolve())
    except (RuntimeError, OSError) as exc:
        raise ValueError("shape discovery failed on --repo: %s" % exc)
    findings = []
    surfaces = shape["surfaces"]
    live = discovered.get("surfaces") or {}
    for key in ("client", "sdk_core", "server"):
        if live.get(key) and not surfaces.get(key):
            findings.append("stale shape record: repository detects surface %s "
                            "(%s) but the record declares it false"
                            % (key, (discovered.get("evidence") or {}).get(key, "?")))
    recorded_bindings = set(surfaces.get("bindings") or [])
    for lang in live.get("bindings") or []:
        if lang not in recorded_bindings:
            findings.append("stale shape record: repository detects binding %s "
                            "but the record omits it" % lang)
    lock_slices = set(discovered.get("native_sdk_slices") or [])
    recorded_slices = set(shape.get("native_sdk_slices") or [])
    for slug in sorted(lock_slices - recorded_slices):
        findings.append("stale shape record: kylinartifacts.lock requires native "
                        "slice %s but the record omits it" % slug)
    return findings, sorted(lock_slices)


def _load_shape(path: Path) -> dict:
    if not path.is_file():
        raise ValueError("missing discovery record: %s" % path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("cannot parse discovery record %s: %s" % (path, exc))
    if not isinstance(data, dict) or not isinstance(data.get("surfaces"), dict):
        raise ValueError("discovery record has no surfaces object")
    surfaces = data["surfaces"]
    required = {"client", "sdk_core", "bindings", "server"}
    missing = required - set(surfaces)
    if missing:
        raise ValueError("discovery record is missing surfaces: %s"
                         % ", ".join(sorted(missing)))
    for key in ("client", "sdk_core", "server"):
        if not isinstance(surfaces[key], bool):
            raise ValueError("surface %r must be a boolean" % key)
    bindings = surfaces["bindings"]
    if (not isinstance(bindings, list)
            or not all(isinstance(item, str) for item in bindings)):
        raise ValueError("surface 'bindings' must be a list of strings")
    shape = data.get("shape")
    if not isinstance(shape, str) or not shape or shape == "unknown":
        raise ValueError("discovery record has no resolved shape (got %r); "
                         "an unknown shape must not be gated as green" % shape)
    for key in ("unknowns", "exemptions", "evidence"):
        if key in data and not isinstance(data[key], (list, dict)):
            raise ValueError("discovery record field %r has an invalid type" % key)
    slices = data.get("native_sdk_slices")
    if slices is not None:
        if (not isinstance(slices, list)
                or not all(isinstance(item, str) and APP_SIM_SLUG_RE.match(item)
                           for item in slices)):
            raise ValueError("discovery record 'native_sdk_slices' must be a "
                             "list of CI-slice slugs (ios-sim-arm64, "
                             "ios-sim-x64, android-x64)")
    return data


# A command-bearing key is only EXECUTABLE when it belongs to a real step in a
# `steps` container (GHA `jobs.<job>.steps[]`, Woodpecker `steps:`), and only
# when no statically-false condition disables that step or its parent job.
STEP_CONTAINERS = frozenset({"steps"})
FALSE_CONDITIONS = frozenset({"false", "0", "no", "off", "never"})


def _false_condition(cond) -> bool:
    """A condition that is statically false, including GHA `${{ false }}`."""
    if cond is False or (cond == 0 and isinstance(cond, int)):
        return True
    if isinstance(cond, str):
        text = cond.strip().lower()
        if text in FALSE_CONDITIONS:
            return True
        # GitHub Actions wraps expressions in `${{ ... }}`; a bare literal
        # `false` inside is just as disabled as an unquoted YAML `false`.
        expr = re.fullmatch(r"\$\{\{\s*([^{}]*?)\s*\}\}", text)
        if expr and expr.group(1).strip("'\"") in FALSE_CONDITIONS:
            return True
        return False
    if isinstance(cond, dict):
        return _false_condition(cond.get("evaluate"))
    if isinstance(cond, list):
        # Woodpecker `when:` may be a LIST of condition dicts. Any statically
        # false member means the step never runs.
        return any(_false_condition(item) for item in cond)
    return False


def _disabled(node) -> bool:
    """True when a job/step is statically never executed."""
    if not isinstance(node, dict):
        return False
    return any(_false_condition(node[key]) for key in ("if", "when")
               if key in node)


def _collect_steps(node, out: list) -> None:
    """`steps` is a list of step dicts (GHA) or a name->step dict (Woodpecker)."""
    if isinstance(node, dict):
        items = list(node.values())
    elif isinstance(node, list):
        items = node
    else:
        items = []
    for step in items:
        if not isinstance(step, dict) or _disabled(step):
            continue
        for key, value in step.items():
            if key in COMMAND_KEYS:
                _collect_command_value(value, out)
            elif key in STEP_CONTAINERS:
                _collect_steps(value, out)


def _collect_commands(node, out: list) -> None:
    """Walk a PARSED YAML document; keep only commands of ENABLED real steps.

    A `run:` / `commands:` value outside a step container is metadata, not an
    executed command; a disabled step never runs. Both must be excluded or a
    single dead step could satisfy every shape obligation and turn the gate
    green with zero real coverage.
    """
    if isinstance(node, dict):
        if _disabled(node):
            return
        for key, value in node.items():
            if key in STEP_CONTAINERS:
                _collect_steps(value, out)
            elif key not in COMMAND_KEYS:
                _collect_commands(value, out)
    elif isinstance(node, list):
        for item in node:
            _collect_commands(item, out)


def _collect_command_value(node, out: list) -> None:
    """A command value may be a scalar, a list, or a block scalar with newlines."""
    if isinstance(node, str):
        out.append(node)
    elif isinstance(node, list):
        for item in node:
            _collect_command_value(item, out)
    elif isinstance(node, dict):
        for value in node.values():
            _collect_command_value(value, out)


def _yaml_files(generated_dir: Path) -> list:
    if not generated_dir.is_dir():
        raise ValueError("generated directory not found: %s" % generated_dir)
    return [path for path in sorted(generated_dir.rglob("*"))
            if path.is_file() and path.suffix.lower() in (".yml", ".yaml")]


def _commands_for_file(path: Path) -> list:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        documents = list(yaml.safe_load_all(text))
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError("cannot parse pipeline %s: %s" % (path, exc))
    commands = []
    for document in documents:
        _collect_commands(document, commands)
    return commands


def _pipeline_commands_by_file(generated_dir: Path) -> dict:
    """Executable command strings keyed by each generated pipeline YAML file."""
    if yaml is None:
        raise ValueError("PyYAML is required to parse pipeline YAML structure")
    return {path: _commands_for_file(path) for path in _yaml_files(generated_dir)}


def _pipeline_commands(generated_dir: Path) -> list:
    """Executable command strings from generated pipeline YAML.

    Comments are discarded by the YAML parser, so a line like
    ``# package --lang python`` can never satisfy an obligation. A file that
    cannot be parsed is a hard input error (exit 2), never a silent skip.
    """
    commands = []
    for path_commands in _pipeline_commands_by_file(generated_dir).values():
        commands.extend(path_commands)
    return commands


def _callee_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _call_strings(node: ast.Call) -> list:
    """Positional string arguments to an EXECUTING call only.

    Keyword arguments are excluded: ``add_argument(help="package --lang x")``
    is documentation, not a step. Docstrings and module-level constants are not
    inside any Call and therefore never reach here.
    """
    out = []

    def _collect(value):
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            out.append(value.value)
        elif isinstance(value, (ast.List, ast.Tuple, ast.Set)):
            for element in value.elts:
                _collect(element)
        elif isinstance(value, ast.JoinedStr):
            for part in value.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    out.append(part.value)
        elif isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add):
            _collect(value.left)
            _collect(value.right)

    for arg in node.args:
        _collect(arg)
    return out


def _build_py_calls(path: Path) -> set:
    """Real ``--lang`` / ``--platform`` execution sites in build.py, AST only."""
    if not path.is_file():
        raise ValueError("generated build script not found: %s" % path)
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError, UnicodeDecodeError) as exc:
        raise ValueError("cannot parse build script %s: %s" % (path, exc))
    found = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or _callee_name(node) not in EXEC_CALL_NAMES:
            continue
        for value in _call_strings(node):
            found.update(LANG_CALL_RE.findall(value))
            found.update(PLATFORM_CALL_RE.findall(value))
    return found


def _build_py_ci_slices(path: Path):
    """Read CI_SLICE_SLUGS from the GENERATED build.py (the generator's own
    slice set) so this gate reconciles against produced bytes, not a copy."""
    if not path.is_file():
        return None
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return None
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if any(isinstance(t, ast.Name) and t.id == "CI_SLICE_SLUGS"
               for t in node.targets):
            try:
                return tuple(ast.literal_eval(node.value))
            except (ValueError, TypeError, SyntaxError):
                return None
    return None


def _slice_rows_for_files(paths: list) -> set:
    """Structural `platform:` values from the given parsed pipeline YAML files."""
    if yaml is None:
        return set()
    found = set()

    def walk(node, in_matrix=False):
        if isinstance(node, dict):
            if _disabled(node):
                return
            # Only strategy.matrix.include rows count. An arbitrary `platform:`
            # key (Woodpecker labels, env, action `with:`) must never satisfy a
            # slice obligation.
            if in_matrix:
                include = node.get("include")
                if isinstance(include, list):
                    for row in include:
                        if (isinstance(row, dict)
                                and isinstance(row.get("platform"), str)):
                            found.add(row["platform"])
            for key, value in node.items():
                walk(value, in_matrix or key == "matrix")
        elif isinstance(node, list):
            for item in node:
                walk(item)

    for path in paths:
        try:
            documents = list(yaml.safe_load_all(
                path.read_text(encoding="utf-8", errors="replace")))
        except (OSError, yaml.YAMLError):
            continue
        for document in documents:
            walk(document)
    return found


def _pipeline_slice_rows(generated_dir: Path) -> set:
    """Structural `platform:` values from parsed pipeline YAML.

    Parsed values only: a YAML comment naming `android-x64` can never satisfy
    the obligation (same fail-closed rule as _pipeline_commands).
    """
    if yaml is None or not generated_dir.is_dir():
        return set()
    return _slice_rows_for_files(_yaml_files(generated_dir))


def _workflow_track(name: str):
    """Track key for a generated workflow filename (ci-* / release-*), else None."""
    stem = name.lower().rsplit(".", 1)[0]
    if stem == "ci" or stem.startswith(("ci-", "ci_")):
        return "pre-release"
    if stem == "release" or stem.startswith(("release-", "release_")):
        return "official release"
    return None


def _is_woodpecker_workflow(path: Path) -> bool:
    """True when the YAML has the Woodpecker schema (steps + workflow-level keys).

    GitHub workflows carry `jobs:`; a flat `steps:` file is treated as its own
    standalone pipeline so two same-prefix files (e.g. `ci-client.yml` and
    `ci-server.yml`) cannot mask each other's missing rows.
    """
    if yaml is None:
        return False
    try:
        documents = list(yaml.safe_load_all(
            path.read_text(encoding="utf-8", errors="replace")))
    except (OSError, yaml.YAMLError):
        return False
    for document in documents:
        if not isinstance(document, dict) or "jobs" in document:
            continue
        if "steps" in document and any(
                key in document for key in
                ("labels", "depends_on", "when", "clone", "workspace")):
            return True
    return False


def _workflow_groups(files: list, generated_dir: Path) -> list:
    """Coverage groups of generated build workflows with relative-file labels.

    GitHub workflows (one file per track, `ci.yml` / `release.yml`) and
    standalone flat-step files are evaluated one file per group, so deleting a
    required row from one file fails even when a sibling file still carries it.
    A Woodpecker pipeline legitimately spreads one track over several files
    (`ci-hub.yaml`, `ci-macos.yaml`, `ci-windows.yaml`), so those files are
    unioned per track (pre-release / official release). Non-build workflows
    (cleanup, nightly, ...) are not coverage carriers.
    """
    groups = []
    woodpecker = {}
    for path in files:
        track = _workflow_track(path.name)
        if track is None:
            continue
        if _is_woodpecker_workflow(path):
            woodpecker.setdefault(track, []).append(path)
        else:
            rel = path.relative_to(generated_dir).as_posix()
            groups.append((rel, [path]))
    for track in sorted(woodpecker):
        paths = sorted(woodpecker[track])
        label = ", ".join(path.relative_to(generated_dir).as_posix()
                          for path in paths)
        groups.append((label, paths))
    if not groups:
        if not files:
            return []
        label = ", ".join(path.relative_to(generated_dir).as_posix()
                          for path in files)
        return [(label, files)]
    return groups


def _today() -> _dt.date:
    return _dt.date.today()


def _exemptions(shape: dict, findings: list) -> dict:
    """Return {surface: exemption}; an expired or incomplete one is absent."""
    result = {}
    raw = shape.get("exemptions", [])
    if not isinstance(raw, list):
        findings.append("exemptions must be an array")
        return result
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            findings.append("exemption[%d] is not an object" % index)
            continue
        missing = [key for key in EXEMPTION_REQUIRED if not entry.get(key)]
        if missing:
            findings.append("exemption for %r is missing %s"
                            % (entry.get("surface", "?"), ", ".join(missing)))
            continue
        try:
            signed = _dt.date.fromisoformat(str(entry["signed_at"]))
        except ValueError:
            findings.append("exemption for %r has an invalid signed_at: %r"
                            % (entry["surface"], entry["signed_at"]))
            continue
        if signed > _today():
            findings.append("exemption for %r is signed in the future (%s)"
                            % (entry["surface"], signed.isoformat()))
            continue
        try:
            expires = _dt.date.fromisoformat(str(entry["expires_at"]))
        except ValueError:
            findings.append("exemption for %r has an invalid expires_at: %r"
                            % (entry["surface"], entry["expires_at"]))
            continue
        if expires <= signed:
            findings.append("exemption for %r expires before it was signed"
                            % entry["surface"])
            continue
        # A far-future expiry would be a permanent bypass in disguise.
        if (expires - signed).days > EXEMPTION_MAX_DAYS:
            findings.append("exemption for %r spans %d days (max %d)"
                            % (entry["surface"], (expires - signed).days,
                               EXEMPTION_MAX_DAYS))
            continue
        if expires < _today():
            findings.append("exemption for %r expired on %s"
                            % (entry["surface"], expires.isoformat()))
            continue
        result[str(entry["surface"])] = entry
    return result


def audit(shape_path: Path, generated_dir: Path, build_py: Path,
           require_ci_slices: bool = False,
           require_app_sim_parity: bool = False,
           repo: Path | None = None) -> tuple:
    """Return (findings, exemptions). ``findings`` empty means covered."""
    shape = _load_shape(shape_path)
    commands_by_file = _pipeline_commands_by_file(generated_dir)
    commands = [command for path in sorted(commands_by_file)
                for command in commands_by_file[path]]
    groups = _workflow_groups(sorted(commands_by_file), generated_dir)
    pipeline = "\n".join(commands)
    build_calls = _build_py_calls(build_py)
    findings: list = []
    exempt = _exemptions(shape, findings)

    lock_slices = []
    if repo is not None:
        stale, lock_slices = _repo_staleness_findings(shape, repo)
        findings.extend(stale)
    else:
        lock_slices = sorted(shape.get("native_sdk_slices") or [])

    # A discovery record with unresolved unknowns is NOT evidence of coverage.
    # If the binding detector crashed and the discovery tool collapsed the repo
    # into `client`, that failure must stay visible here instead of producing a
    # green gate with zero SDK obligations.
    unknowns = shape.get("unknowns") or []
    if unknowns:
        for item in unknowns:
            findings.append("unresolved discovery unknown: %s" % item)

    # The gate must itself be INVOKED as a command: a comment mentioning it, or
    # a step named after it, does not run the audit.
    if not any(GATE_STEM in command for command in commands):
        findings.append("pipeline does not invoke the shape gate (%s)" % GATE_STEM)

    surfaces = shape["surfaces"]
    emitted_langs = set()
    emitted_platforms = set()
    for command in commands:
        emitted_langs.update(LANG_CALL_RE.findall(command))
        emitted_platforms.update(PLATFORM_CALL_RE.findall(command))
    emitted_langs |= {t for t in build_calls if t and "-" not in t}
    emitted_platforms |= {t for t in build_calls if t and "-" in t}

    # Binding coverage is evaluated per workflow track group: each generated
    # track (or standalone file) must carry every required binding row; a
    # sibling file cannot mask a deleted row in this one.
    for binding in surfaces.get("bindings") or []:
        key = "binding:%s" % binding
        if key in exempt or binding in exempt:
            continue
        for label, paths in groups:
            group_commands = [command for path in paths
                              for command in commands_by_file[path]]
            group_langs = set()
            for command in group_commands:
                group_langs.update(LANG_CALL_RE.findall(command))
            group_langs |= {t for t in build_calls if t and "-" not in t}
            if binding not in group_langs:
                findings.append(
                    "missing: package --lang %s (surface binding %s) [%s]"
                    % (binding, binding, label))

    if surfaces.get("sdk_core"):
        for platform in CORE_PLATFORMS:
            key = "core-slice:%s" % platform
            if platform in emitted_platforms:
                continue
            if key in exempt or platform in exempt:
                continue
            findings.append("missing: %s core slice (platform %s)"
                            % (platform, platform))
        for marker in ("build/dist/slices/", "_fragments/"):
            if marker not in pipeline and marker not in build_calls:
                key = "assembly:%s" % marker
                if key not in exempt:
                    findings.append("missing: %s assembly step" % marker)

    # A declared shape that contradicts discovery is a failure, not a warning.
    declared = shape.get("declared_shape")
    if declared and declared != shape.get("shape"):
        if "declared_shape" not in exempt:
            findings.append("declaration conflict: config declares %r but "
                            "discovery observed %r" % (declared, shape.get("shape")))

    # --- CI slice rows: double reconciliation (Engine §3.1 / §3.2) ----------
    # Reconcile the Engine policy set against the generator's own CI_SLICE_SLUGS
    # (read from the produced build.py), then require a real slice row for each.
    # Auto-enabled for SDK-shaped repos as soon as the generated script
    # declares a slice set, so a newer generator can never emit slices this
    # gate forgets to check. App-shaped repos are checked separately by
    # --require-app-sim-parity against their declared native_sdk_slices.
    declared_slices = _build_py_ci_slices(build_py)
    if require_ci_slices or (declared_slices and shape["surfaces"].get("sdk_core")):
        if declared_slices is None:
            findings.append("missing: generated build.py declares no "
                            "CI_SLICE_SLUGS - cannot reconcile CI slice rows "
                            "(Engine §3.1)")
        elif set(declared_slices) != set(EXPECTED_CI_SLICES):
            findings.append("CI slice set in generated build.py %s disagrees "
                            "with Engine §3.1 policy set %s"
                            % (sorted(declared_slices),
                               sorted(EXPECTED_CI_SLICES)))
        # Per-track evaluation: each generated track group must independently
        # carry every slice row and a real slices package step.
        for label, paths in groups:
            group_commands = [command for path in paths
                              for command in commands_by_file[path]]
            slice_rows = _slice_rows_for_files(paths)
            # A matrix row alone is not enough: each slice needs a REAL package
            # command carrying --slices --allow-cross --strict. GitHub templates
            # pass a matrix variable rather than a literal slug, so a correctly
            # flagged generic slice command plus the structural row is accepted.
            slice_cmds = {}
            generic_ok = False
            for command in group_commands:
                match = CI_SLICE_CMD_RE.search(_normalise_gha(command))
                if not match:
                    continue
                token = match.group(1)
                if GHA_EXPR_RE.search(token):
                    if "--allow-cross" in command and "--strict" in command:
                        generic_ok = True
                elif LITERAL_SLUG_RE.match(token):
                    slice_cmds.setdefault(token, []).append(command)
            for slug in EXPECTED_CI_SLICES:
                rows = slice_cmds.get(slug, [])
                if slug not in slice_rows and not rows:
                    findings.append("missing: CI slice row for %s in %s "
                                    "(--slices --allow-cross --strict)"
                                    % (slug, label))
                    continue
                if rows and not any("--allow-cross" in c and "--strict" in c
                                    for c in rows):
                    findings.append("CI slice row for %s lacks "
                                    "--allow-cross --strict in %s"
                                    % (slug, label))
                elif not rows and not generic_ok:
                    findings.append("CI slice row for %s has no real "
                                    "`package --slices --allow-cross --strict` "
                                    "step in %s" % (slug, label))
            if not generic_ok and not slice_cmds:
                findings.append("missing: CI slice `package --slices` step with "
                                "--allow-cross --strict in %s" % label)

    # App simulator/emulator parity is AUTOMATIC whenever the repo (by its
    # shape record or its committed lock) declares a mobile native SDK: the
    # opt-in flag is kept only as a compatibility alias. A partial iOS
    # declaration always expands to both simulator slices.
    required_app = _required_app_slices(shape, lock_slices)
    if required_app and not shape["surfaces"].get("sdk_core"):
        findings.extend(_app_sim_parity_findings(
            shape, commands, declared_slices, required=required_app))

    for surface, exemption in sorted(exempt.items()):
        print("EXEMPTION surface=%s owner=%s reason=%s expires_at=%s"
              % (surface, exemption["owner"], exemption["reason"],
                 exemption["expires_at"]))
    return findings, exempt


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shape", required=True, help="ci/repo-shape.json")
    parser.add_argument("--generated-dir", required=True,
                        help="directory holding generated pipeline YAML")
    parser.add_argument("--build-py", required=True,
                        help="generated scripts/build.py")
    parser.add_argument("--json", action="store_true", dest="as_json",
                        help="emit machine-readable findings")
    parser.add_argument("--require-ci-slices", action="store_true",
                        dest="require_ci_slices",
                        help="require the Engine §3.1 CI-slice rows even when "
                             "the generated build.py declares no slice set")
    parser.add_argument("--require-app-sim-parity", action="store_true",
                        dest="require_app_sim_parity",
                        help="compatibility alias: app simulator/emulator parity "
                             "is already enforced automatically for every shape "
                             "record declaring native_sdk_slices")
    parser.add_argument("--repo", default=None,
                        help="repository root; cross-checks the shape record "
                             "against live discovery and kylinartifacts.lock")
    args = parser.parse_args(argv)
    try:
        findings, exempt = audit(Path(args.shape), Path(args.generated_dir),
                                 Path(args.build_py),
                                 require_ci_slices=args.require_ci_slices,
                                 require_app_sim_parity=args.require_app_sim_parity,
                                 repo=Path(args.repo) if args.repo else None)
    except ValueError as exc:
        print("shape gate cannot run: %s" % exc, file=sys.stderr)
        return 2
    if args.as_json:
        print(json.dumps({"ok": not findings, "findings": findings,
                          "exemptions": sorted(exempt)}, indent=2,
                         sort_keys=True))
    else:
        for finding in findings:
            print("FAIL %s" % finding)
        if not findings:
            print("shape coverage: complete (%d exemption(s))" % len(exempt))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
