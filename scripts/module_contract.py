"""Stdlib-only resolver for the single native module contract.

The app-owned package is the only source of native modules. An explicit
call-site path is exclusive: a wrong path must fail with an actionable message
instead of silently falling back to a system library or an environment variable.
"""

import json
import platform
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = REPO_ROOT / "ci" / "module-contract.json"
CORE_MODULE_ID = "kylinkeystore-core"

EXPECTED_FORBIDDEN_LOCATORS = (
    "KYLINKEYSTORE_DIR",
    "KYLINKEYSTORE_LIB",
    "KYLINKEYSTORE_LIB_DIR",
)

REQUIRED_FIELDS = (
    "id",
    "version_pin",
    "platform_slices",
    "binding",
    "native_file",
    "dev_materialization_path",
    "build_stage_path",
    "install_path",
    "runtime_resolver",
    "integrity_proof",
)


class ContractError(RuntimeError):
    """Raised when the contract or a resolved path violates the bundle policy."""


def load_contract(path=None):
    """Load and structurally validate the JSON contract."""
    target = Path(path) if path else CONTRACT_PATH
    with target.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ContractError("module contract must be a JSON object: %s" % target)
    modules = data.get("modules")
    if not isinstance(modules, list) or not modules:
        raise ContractError("module contract must declare a non-empty modules[] array")
    ids = [module.get("id") for module in modules]
    if any(not isinstance(module_id, str) or not module_id for module_id in ids):
        raise ContractError("every module must declare a non-empty id")
    if len(ids) != len(set(ids)):
        raise ContractError("duplicate module id in module contract: %s" % ids)
    return data


def _iter_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _iter_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _iter_strings(item)


def _reject_system_paths(value, label):
    for text in _iter_strings(value):
        normalized = text.lower().replace("\\", "/")
        if (normalized.startswith("/usr/") or normalized.startswith("/lib/")
                or normalized.startswith("c:/windows")
                or "system32" in normalized):
            raise ContractError(
                "contract field %s points to a system library location: %s" % (label, text))


def validate_contract(data=None):
    """Fail closed if the contract is incomplete or permits a system fallback."""
    contract = data if data is not None else load_contract()
    policy = contract.get("environment_policy") or {}
    forbidden = policy.get("forbidden_module_locators")
    if set(forbidden or ()) != set(EXPECTED_FORBIDDEN_LOCATORS):
        raise ContractError("forbidden_module_locators must be exactly %s"
                            % (list(EXPECTED_FORBIDDEN_LOCATORS),))
    rule = str(policy.get("rule") or "")
    if "environment" not in rule or "global system" not in rule:
        raise ContractError("environment_policy.rule must ban environment lookup and global fallback")
    for module in contract["modules"]:
        module_id = module.get("id")
        missing = [field for field in REQUIRED_FIELDS
                   if field not in module or module[field] in (None, "", {}, [])]
        extra = sorted(set(module) - set(REQUIRED_FIELDS))
        if missing or extra:
            raise ContractError(
                "module %s has missing fields %s or unexpected fields %s"
                % (module_id, missing, extra))
        for field, value in module.items():
            _reject_system_paths(value, "%s.%s" % (module_id, field))
    return contract


CONTRACT = validate_contract()
FORBIDDEN_LOCATORS = tuple(CONTRACT["environment_policy"]["forbidden_module_locators"])


def module_ids():
    return tuple(module["id"] for module in CONTRACT["modules"])


def get_module(module_id=CORE_MODULE_ID):
    for module in CONTRACT["modules"]:
        if module["id"] == module_id:
            return module
    raise ContractError("unknown native module %r; contract declares %s"
                        % (module_id, ", ".join(module_ids())))


def host_platform_slug():
    """Best-effort host slug for guard tests; real wrappers pass their own slice."""
    system = platform.system().lower()
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    if system == "darwin":
        return "darwin-" + arch
    if system == "linux":
        return "linux-" + arch
    if system == "windows":
        return "windows-" + arch
    raise ContractError("unsupported host platform %r" % system)


def native_file(platform_slug, module_id=CORE_MODULE_ID):
    """Resolve a native filename by exact slice, then by family prefix."""
    module = get_module(module_id)
    table = module["native_file"]
    family = platform_slug.split("-", 1)[0] + "-*" if "-" in platform_slug else None
    for key in (platform_slug, family):
        if key and key in table:
            return table[key]
    raise ContractError(
        "module %s has no native_file for platform slice %s; declared slices: %s"
        % (module_id, platform_slug, ", ".join(module["platform_slices"])))


def _layouts(module_id, name):
    if module_id == CORE_MODULE_ID:
        return (
            "bin/{name}", "lib/{name}", "lib/{slug}/{name}",
            "stage/core/lib/{name}", "stage/core/lib/{slug}/{name}",
        )
    if module_id == "kylinkeystore-node-addon":
        return (
            "build/Release/{name}", "{name}", "lib/{name}", "bin/{name}",
            "obj/node/build/Release/{name}",
        )
    if module_id == "kylinkeystore-arkts-napi":
        return ("libs/arm64-v8a/{name}", "lib/{name}", "bin/{name}")
    if module_id == "kylinkeystore-wasm":
        return ("{name}", "lib/{name}", "stage/js-lite/{name}")
    return ("lib/{name}", "bin/{name}")


def bundle_candidates(roots, platform_slug=None, config="release", module_id=CORE_MODULE_ID):
    """Return an ordered, app-owned candidate list; never consult the environment."""
    module = get_module(module_id)
    slug = platform_slug or host_platform_slug()
    name = native_file(slug, module_id)
    if isinstance(roots, (str, Path)):
        roots = [roots]
    bases = [Path(root).resolve() for root in roots]
    layouts = _layouts(module_id, name)
    results = []
    seen = set()
    prefixes = ("", "build/%s/%s/" % (slug, config))
    for base in bases:
        for prefix in prefixes:
            for layout in layouts:
                relative = (prefix + layout).format(name=name, slug=slug, config=config)
                candidate = base / Path(relative)
                if not candidate.is_relative_to(base):
                    raise ContractError("candidate escapes its app-owned root: %s" % candidate)
                key = str(candidate)
                if key not in seen:
                    seen.add(key)
                    results.append(candidate)
    _reject_system_paths([str(path) for path in results], "bundle_candidates")
    return results


def resolve_library(explicit_path=None, roots=None, platform_slug=None, config="release",
                    module_id=CORE_MODULE_ID):
    """Resolve one native module, exclusively by explicit path or app-owned bundle.

    An explicit path is exclusive on purpose: an instrumentation typo must fail
    with the exact path it supplied, never silently load a different module.
    """
    module = get_module(module_id)
    slug = platform_slug or host_platform_slug()
    name = native_file(slug, module_id)
    if explicit_path:
        candidate = Path(explicit_path).resolve()
        if not candidate.is_file():
            raise ContractError(
                "native module %s (%s) not found at explicit path %s; "
                "no fallback is attempted" % (module_id, name, candidate))
        return candidate
    if roots is None:
        roots = [REPO_ROOT]
    searched = bundle_candidates(roots, slug, config, module_id)
    for candidate in searched:
        if candidate.is_file():
            return candidate
    raise ContractError(
        "native module %s (%s) for %s is missing from the app-owned bundle. "
        "Stage it with 'python scripts/build.py build --platform %s' or pass an "
        "explicit call-site path. No environment lookup or global system-library "
        "fallback is attempted. Searched: %s"
        % (module_id, name, slug, slug, ", ".join(str(path) for path in searched)))


def clean_environment(values):
    """Return a copy without module-location variables; diagnostics remain allowed."""
    return {key: value for key, value in values.items() if key not in FORBIDDEN_LOCATORS}
