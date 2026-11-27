#!/usr/bin/env python3
"""AMP adapter for the manually supplied ArcaneMP Linux runtime."""
from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

FOUNDATIONS_REPO = "arcane-mp/foundations"
STATE_FILE = ".arcanemp-amp-state.json"
MAX_SERVER_ZIP = 500 * 1024 * 1024
MAX_FOUNDATIONS_ZIP = 500 * 1024 * 1024
SERVER_FILES = {"ArcaneMPServer", "crashpad_handler"}
RESOURCE_NAME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$")
VERSION_TAG = re.compile(r"^v?\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
RUNTIME_BUILD_MARKER = re.compile(rb"(?<![0-9A-Za-z])(?P<version>\d+\.\d+\.\d+)\x00(?P<commit>[0-9a-f]{7,40})\x00")
EMBEDDED_NODE_VERSION = re.compile(rb"(?<![0-9A-Za-z])v(?P<version>\d+\.\d+\.\d+)(?![0-9A-Za-z])")
LEGACY_OVERLAP_NAMES = {
    "hmp-discord", "charselect", "interactables", "breakables", "rp-core", "rp-inventory", "rp-ui",
    "roles", "house", "housepoints", "items", "audio", "blips", "doors", "emotes", "spells",
    "progression", "spellupgrades", "duels", "pvp", "blips-dev", "gamemode",
}


def foundations_catalog() -> dict:
    path = Path(__file__).with_name("foundations-resources.json")
    try:
        catalog = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IntegrationError(f"Could not read the pinned Foundations resource catalog: {exc}") from exc
    if not isinstance(catalog, dict) or catalog.get("foundationsVersion") != "0.12.0":
        raise IntegrationError("The Foundations resource catalog is missing or does not describe a supported release")
    resources = catalog.get("resources")
    if not isinstance(resources, list) or len(resources) != catalog.get("compatibility", {}).get("resourceCount"):
        raise IntegrationError("The pinned Foundations catalog has an invalid resource list")
    names = [item.get("name") for item in resources if isinstance(item, dict)]
    if len(names) != len(resources) or len(names) != len(set(names)) or any(not isinstance(name, str) for name in names):
        raise IntegrationError("The pinned Foundations catalog has duplicate or malformed resource names")
    gamemodes = catalog.get("gamemodes", [])
    game_names = [item.get("name") for item in gamemodes if isinstance(item, dict)]
    if (len(gamemodes) != catalog.get("compatibility", {}).get("gamemodeCount")
            or len(game_names) != len(gamemodes) or len(game_names) != len(set(game_names))
            or set(names) & set(game_names)):
        raise IntegrationError("The pinned Foundations catalog has an invalid optional gamemode list")
    return catalog


def foundation_resource_map() -> dict[str, dict]:
    return {item["name"]: item for item in foundations_catalog()["resources"]}


FOUNDATION_RESOURCES = set(foundation_resource_map())


def gamemode_resource_map() -> dict[str, dict]:
    return {item["name"]: item for item in foundations_catalog()["gamemodes"]}


def all_foundation_resource_map() -> dict[str, dict]:
    return foundation_resource_map() | gamemode_resource_map()


FOUNDATION_GAMEMODES = set(gamemode_resource_map())


def foundations_enabled() -> bool:
    return flag("HMP_AMP_ENABLE_FOUNDATIONS")


def foundations_mode() -> str:
    if not foundations_enabled():
        return "disabled"
    mode = os.environ.get("HMP_AMP_FOUNDATIONS_MODE", "full").strip().lower()
    if mode not in {"full", "custom"}:
        raise IntegrationError("Foundations mode must be Full or Custom; use the Enable Foundations toggle for Disabled mode")
    return mode


def selection_env_name(resource: str, suffix: str = "ENABLED") -> str:
    return f"HMP_AMP_RESOURCE_{resource.upper().replace('-', '_')}_{suffix}"


def update_setting_allowlist() -> set[str]:
    safe = {
        "HMP_AMP_ENABLE_FOUNDATIONS", "HMP_AMP_AUTO_INSTALL_FOUNDATIONS", "HMP_AMP_AUTO_UPDATE_FOUNDATIONS",
        "HMP_AMP_FOUNDATIONS_MODE", "HMP_AMP_FOUNDATIONS_VERSION", "HMP_AMP_ENABLE_CUSTOM_RESOURCES",
        "HMP_AMP_IMPORT_ARCHIVE", "HMP_AMP_BACKUP_DATABASE", "HMP_AMP_SERVER_PORT",
    }
    for name in foundation_resource_map():
        safe.add(selection_env_name(name))
        safe.add(selection_env_name(name, "REPLACEMENT"))
    for name in gamemode_resource_map():
        safe.add(gamemode_env_name(name))
    return safe


def requested_foundation_resources() -> tuple[str, dict[str, str]]:
    mode = foundations_mode()
    catalog = foundation_resource_map()
    if mode == "disabled":
        return mode, {}
    selected: dict[str, str] = {}
    replacements = {}
    for name in catalog:
        enabled_default = name in {"hmp-mysql", "hmp-lib", "hmp-core"}
        enabled = flag(selection_env_name(name), enabled_default)
        raw_path = os.environ.get(selection_env_name(name, "REPLACEMENT"), "").strip()
        if raw_path:
            replacements[name] = raw_path
        if mode == "full":
            if raw_path:
                raise IntegrationError(f"{name}: custom replacement paths are available in Custom mode only")
            selected[name] = "official"
        elif enabled:
            selected[name] = "custom" if raw_path else "official"
        elif raw_path:
            raise IntegrationError(f"{name}: a replacement path is set but the resource is disabled; enable it or clear the path")
    if mode == "custom" and not selected:
        raise IntegrationError("Custom mode has no selected Foundations resources; enable at least one resource or turn Foundations off")
    validate_catalog_selection(selected, catalog)
    return mode, selected


def gamemode_env_name(resource: str) -> str:
    return f"HMP_AMP_GAMEMODE_{resource.upper().replace('-', '_')}_ENABLED"


def requested_gamemode_resources() -> dict[str, str]:
    if foundations_mode() == "disabled":
        return {}
    return {name: "gamemode" for name in gamemode_resource_map() if flag(gamemode_env_name(name))}


def requested_all_foundation_resources() -> tuple[str, dict[str, str]]:
    mode, core = requested_foundation_resources()
    games = requested_gamemode_resources()
    combined = core | games
    if mode != "disabled":
        validate_catalog_selection(combined, all_foundation_resource_map())
    return mode, combined


def replacement_sources(root: Path) -> dict[str, Path]:
    """Resolve custom replacements strictly inside the instance and outside discovery paths."""
    sources: dict[str, Path] = {}
    for name in foundation_resource_map():
        raw = os.environ.get(selection_env_name(name, "REPLACEMENT"), "").strip()
        if not raw:
            continue
        relative = Path(raw)
        if relative.is_absolute() or any(part in {".", ".."} for part in relative.parts):
            raise IntegrationError(f"{name}: replacement path must be a safe instance-relative path")
        candidate = root / relative
        if any(part in {"resources", "foundations-disabled"} for part in relative.parts):
            raise IntegrationError(f"{name}: replacement source must be outside active and parked resource discovery paths")
        cursor = root
        for part in relative.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                raise IntegrationError(f"{name}: replacement path contains a symlink")
        resolved = candidate.resolve(strict=True)
        if root.resolve() not in resolved.parents or not resolved.is_dir():
            raise IntegrationError(f"{name}: replacement directory must be inside this AMP instance")
        manifest = load_manifest(resolved)
        official = foundation_resource_map()[name]
        metadata = manifest.get("mafiahub", {})
        missing_exports = set(official.get("exports", [])) - set(metadata.get("exports", []))
        declared_dependencies = {item.get("name"): str(item.get("version", "")) for item in metadata.get("resourceDependencies", [])}
        missing_dependencies = {item["name"] for item in official.get("dependencies", [])} - set(declared_dependencies)
        if missing_exports or missing_dependencies:
            detail = []
            if missing_exports:
                detail.append("missing declared exports: " + ", ".join(sorted(missing_exports)))
            if missing_dependencies:
                detail.append("missing dependencies: " + ", ".join(sorted(missing_dependencies)))
            raise IntegrationError(f"{name}: custom replacement does not declare the upstream compatibility contract ({'; '.join(detail)}). Matching resource names do not establish runtime compatibility.")
        for dependency in official.get("dependencies", []):
            if declared_dependencies.get(dependency["name"]) != str(dependency["version"]):
                raise IntegrationError(f"{name}: custom replacement must pin {dependency['name']} {dependency['version']}")
        validate_manifest_runtime_files(name, resolved, manifest)
        sources[name] = resolved
    return sources


def directory_digest(path: Path) -> str:
    digest = hashlib.sha256()
    for item in sorted(path.rglob("*")):
        if item.is_symlink():
            raise IntegrationError(f"Resource tree contains a symlink: {item}")
        if item.is_file():
            digest.update(item.relative_to(path).as_posix().encode("utf-8"))
            with item.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
    return digest.hexdigest()


def reconcile_resource_selection(root: Path, mode: str, selected: dict[str, str]) -> None:
    """Park unselected official resources and stage custom replacements without deleting data."""
    live = root / "resources"
    parked = root / "foundations-disabled"
    live.mkdir(exist_ok=True)
    parked.mkdir(exist_ok=True)
    catalog = foundation_resource_map()
    sources = replacement_sources(root) if mode == "custom" else {}
    state = read_state(root)
    # Resolve every ordinary validation/collision failure before moving a single
    # resource directory, so a bad selection cannot half-apply a new graph.
    for name in sorted(catalog):
        active = live / name
        parked_copy = parked / name
        if name in selected and not active.is_dir() and not parked_copy.is_dir():
            raise IntegrationError(f"Selected Foundations resource {name} is not installed. Import the official v{foundations_catalog()['foundationsVersion']} pack, or enable automatic installation.")
        if name not in selected and active.exists() and parked_copy.exists():
            raise IntegrationError(f"Cannot disable {name}: both active and parked copies exist. Resolve the collision without deleting either copy.")
    # Move only resources with a first-party name; unrelated resources are left alone.
    for name in sorted(catalog):
        active = live / name
        parked_copy = parked / name
        if name not in selected and active.exists():
            if parked_copy.exists():
                raise IntegrationError(f"Cannot disable {name}: both active and parked copies exist. Resolve the collision without deleting either copy.")
            os.replace(active, parked_copy)
        elif name in selected and not active.exists() and parked_copy.exists():
            os.replace(parked_copy, active)

    variants = state.get("resource_modes", {})
    for name, selected_mode in selected.items():
        active = live / name
        if not active.is_dir():
            raise IntegrationError(f"Selected Foundations resource {name} is not installed. Import the official v{foundations_catalog()['foundationsVersion']} pack, or enable automatic installation.")
        if selected_mode == "custom":
            source = sources.get(name)
            if not source:
                raise IntegrationError(f"{name}: custom replacement path is missing")
            if source.resolve() == active.resolve():
                raise IntegrationError(f"{name}: replacement source cannot be inside the active resource directory")
            previous = variants.get(name, {})
            if previous.get("mode") == "custom" and previous.get("source") == str(source.relative_to(root)) and directory_digest(active) == directory_digest(source):
                continue
            replacement = Path(tempfile.mkdtemp(prefix=f".amp-{name}-replacement-", dir=root)) / name
            try:
                shutil.copytree(source, replacement)
                load_manifest(replacement)
                validate_manifest_runtime_files(name, replacement, load_manifest(replacement))
                retained_root = root / "backups" / "resource-variants" / name
                retained_root.mkdir(parents=True, exist_ok=True, mode=0o700)
                retained = retained_root / f"official-{foundations_catalog()['foundationsVersion']}-{int(time.time())}"
                if not retained.exists():
                    shutil.copytree(active, retained)
                temporary_old = active.with_name(f".{name}.amp-old")
                if temporary_old.exists():
                    raise IntegrationError(f"Cannot stage {name}: a previous adapter swap directory exists")
                os.replace(active, temporary_old)
                try:
                    os.replace(replacement, active)
                except Exception:
                    os.replace(temporary_old, active)
                    raise
                retained_custom = retained_root / f"custom-active-{time.time_ns()}"
                os.replace(temporary_old, retained_custom)
            finally:
                shutil.rmtree(replacement.parent, ignore_errors=True)
            variants[name] = {"mode": "custom", "source": str(source.relative_to(root)), "official_backup": str(retained.relative_to(root))}
        else:
            previous = variants.get(name, {})
            current_version = str(load_manifest(active).get("version", ""))
            if previous.get("mode") == "custom" and current_version != str(catalog[name]["version"]):
                backup_relative = Path(previous.get("official_backup", ""))
                backup = (root / backup_relative).resolve()
                if root.resolve() not in backup.parents or not backup.is_dir():
                    raise IntegrationError(f"Cannot restore official {name}: retained pinned resource backup is missing")
                replacement = Path(tempfile.mkdtemp(prefix=f".amp-{name}-official-", dir=root)) / name
                try:
                    shutil.copytree(backup, replacement)
                    temporary_old = active.with_name(f".{name}.amp-old")
                    os.replace(active, temporary_old)
                    try:
                        os.replace(replacement, active)
                    except Exception:
                        os.replace(temporary_old, active)
                        raise
                    # Keep custom replacement source and the swapped-out copy for owners.
                    retained_custom = root / "backups" / "resource-variants" / name / f"custom-{time.time_ns()}"
                    os.replace(temporary_old, retained_custom)
                finally:
                    shutil.rmtree(replacement.parent, ignore_errors=True)
            variants[name] = {"mode": "official", "version": catalog[name]["version"]}
    # Core resources and the separately packaged gamemodes have independent
    # ownership records. Do not overwrite the gamemode list with core names.
    state["resource_modes"] = variants
    state["selected_resources"] = sorted(selected)
    state["framework_mode"] = mode
    write_state(root, state)


def reconcile_gamemode_selection(root: Path, selected: dict[str, str]) -> None:
    """Keep optional official gamemodes pinned and outside discovery when disabled."""
    live = root / "resources"
    parked = root / "foundations-disabled"
    live.mkdir(exist_ok=True)
    parked.mkdir(exist_ok=True)
    catalog = gamemode_resource_map()
    state = read_state(root)
    managed = set(state.get("managed_gamemodes", []))
    for name in sorted(catalog):
        active, parked_copy = live / name, parked / name
        if active.exists() and parked_copy.exists():
            raise IntegrationError(f"Cannot change {name}: both active and parked copies exist. Resolve the collision without deleting either copy.")
        if name in selected and not active.is_dir() and not parked_copy.is_dir():
            raise IntegrationError(f"Selected gamemode {name} is not installed. Enable automatic Foundations installation or import the official matching gamemode release.")
        if name in selected and (active.exists() or parked_copy.exists()) and name not in managed:
            raise IntegrationError(f"Selected gamemode {name} is not adapter-managed. Enable automatic installation after moving the unowned directory aside; matching names do not prove it is the pinned official release")
    for name in sorted(catalog):
        active, parked_copy = live / name, parked / name
        if name not in selected and active.exists():
            os.replace(active, parked_copy)
        elif name in selected and not active.exists() and parked_copy.exists():
            os.replace(parked_copy, active)
    state["managed_gamemodes"] = sorted(managed)
    state["selected_gamemodes"] = sorted(selected)
    write_state(root, state)


def validate_catalog_selection(selected: dict[str, str], catalog: dict[str, dict] | None = None) -> None:
    catalog = catalog or all_foundation_resource_map()
    unknown = set(selected) - set(catalog)
    if unknown:
        raise IntegrationError(f"Selected resource(s) are not in the pinned official pack: {', '.join(sorted(unknown))}")
    required_core = {"hmp-mysql", "hmp-lib", "hmp-core"} if any(name in FOUNDATION_RESOURCES for name in selected) else set()
    missing_core = required_core - set(selected)
    if missing_core:
        raise IntegrationError("Foundations Custom mode requires the core resources " + ", ".join(sorted(missing_core)) + "; enable them before selecting optional resources")
    for name in sorted(selected):
        for dependency in catalog[name].get("dependencies", []):
            dep_name = dependency.get("name")
            if dep_name not in selected:
                raise IntegrationError(f"{name} depends on disabled resource {dep_name}; enable it in Framework Resources or disable {name}")
            if dependency.get("version") != catalog[dep_name].get("version"):
                raise IntegrationError(f"{name} requires {dep_name} {dependency.get('version')}; the pinned catalog disagrees")
    # Detect cycles in the pinned manifest graph before making any filesystem changes.
    visiting: set[str] = set()
    visited: set[str] = set()
    def visit(name: str) -> None:
        if name in visiting:
            raise IntegrationError(f"Foundations dependency cycle includes {name}")
        if name in visited:
            return
        visiting.add(name)
        for dependency in catalog[name].get("dependencies", []):
            if dependency["name"] in selected:
                visit(dependency["name"])
        visiting.remove(name)
        visited.add(name)
    for name in selected:
        visit(name)


class IntegrationError(RuntimeError):
    pass


def flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def state_path(root: Path) -> Path:
    return root / STATE_FILE


def read_state(root: Path) -> dict:
    path = state_path(root)
    if not path.exists():
        return {"managed_resources": [], "foundations_version": None, "server_archive_sha256": None}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IntegrationError(f"Could not read integration state {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise IntegrationError(f"Integration state {path} must contain a JSON object")
    return value


def write_state(root: Path, state: dict) -> None:
    path = state_path(root)
    fd, temp_name = tempfile.mkstemp(prefix=".arcanemp-state-", dir=root)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(state, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp_name, 0o600)
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def prepare_directories(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for name in ("resources", "data", "logs", "backups"):
        (root / name).mkdir(exist_ok=True)


def safe_zip_members(archive: zipfile.ZipFile, max_total: int) -> list[zipfile.ZipInfo]:
    infos = archive.infolist()
    if not infos:
        raise IntegrationError("The ZIP archive is empty")
    total = 0
    seen: set[str] = set()
    for info in infos:
        raw = info.filename
        if raw in seen:
            raise IntegrationError(f"Duplicate ZIP member: {raw!r}")
        seen.add(raw)
        if "\\" in raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
            raise IntegrationError(f"Unsafe ZIP path: {raw!r}")
        parts = PurePosixPath(raw).parts
        if any(part in ("..", ".") for part in parts):
            raise IntegrationError(f"Unsafe ZIP path: {raw!r}")
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise IntegrationError(f"ZIP symlinks are not accepted: {raw!r}")
        file_type = stat.S_IFMT(mode)
        if not (info.is_dir() or file_type in (0, stat.S_IFREG)):
            raise IntegrationError(f"Unsupported special file in ZIP: {raw!r}")
        total += info.file_size
        if total > max_total:
            raise IntegrationError(f"ZIP expands beyond the {max_total // (1024 * 1024)} MiB safety limit")
    return infos


def server_archive_members(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    infos = safe_zip_members(archive, MAX_SERVER_ZIP)
    found: dict[str, zipfile.ZipInfo] = {}
    for info in infos:
        if info.is_dir():
            continue
        parts = PurePosixPath(info.filename).parts
        if len(parts) == 2 and parts[0] == "server-linux":
            name = parts[1]
        elif len(parts) == 1:
            name = parts[0]
        else:
            continue
        if name in SERVER_FILES or re.fullmatch(r"libnode\.so(?:\.\d+)+", name):
            if name in found:
                raise IntegrationError(f"The ZIP contains duplicate runtime file {name}")
            found[name] = info
    libraries = [name for name in found if name.startswith("libnode.so.")]
    if set(found) != SERVER_FILES | set(libraries) or len(libraries) != 1:
        raise IntegrationError("Expected exactly ArcaneMPServer, crashpad_handler, and one versioned libnode.so library (at archive root or under server-linux/)")
    for name, info in found.items():
        if info.file_size <= 0:
            raise IntegrationError(f"Runtime file is empty: {name}")
    return found


def install_server_archive(root: Path, archive_path: Path) -> None:
    if not archive_path.is_file() or archive_path.is_symlink():
        raise IntegrationError(f"Manual server archive is missing or is a symlink: {archive_path}")
    if archive_path.stat().st_size > MAX_SERVER_ZIP:
        raise IntegrationError("Manual server archive exceeds the 500 MiB limit")
    hasher = hashlib.sha256()
    with archive_path.open("rb") as archive_stream:
        for block in iter(lambda: archive_stream.read(1024 * 1024), b""):
            hasher.update(block)
    digest = hasher.hexdigest()
    state = read_state(root)
    if state.get("server_archive_sha256") == digest and (root / "ArcaneMPServer").exists():
        print("ArcaneMP server archive already imported; no files changed.")
        return
    prepare_directories(root)
    stage = Path(tempfile.mkdtemp(prefix=".arcanemp-server-stage-", dir=root))
    rollback = Path(tempfile.mkdtemp(prefix=".arcanemp-server-old-", dir=root))
    moved: list[str] = []
    installed: list[str] = []
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = server_archive_members(archive)
            for name, info in members.items():
                destination = stage / name
                with archive.open(info) as source, destination.open("wb") as target:
                    shutil.copyfileobj(source, target)
                if destination.stat().st_size != info.file_size:
                    raise IntegrationError(f"Extracted size did not match archive for {name}")
                if name != next((n for n in members if n.startswith("libnode.so.")), ""):
                    destination.chmod(0o700)
                else:
                    destination.chmod(0o600)
        for name in members:
            existing = root / name
            if existing.exists():
                os.replace(existing, rollback / name)
                moved.append(name)
            os.replace(stage / name, root / name)
            installed.append(name)
        state["server_archive_sha256"] = digest
        state["server_runtime_files"] = sorted(members)
        write_state(root, state)
        print(f"Imported official Linux runtime files: {', '.join(sorted(members))}")
    except Exception:
        for name in installed:
            installed_path = root / name
            if installed_path.exists():
                installed_path.unlink()
        for name in moved:
            if (rollback / name).exists():
                os.replace(rollback / name, root / name)
        raise
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        shutil.rmtree(rollback, ignore_errors=True)


def resolve_db_host(host: str) -> None:
    if not host or len(host) > 253 or any(ch.isspace() for ch in host) or any(ch in host for ch in ";/\\"):
        raise IntegrationError("Foundations database hostname is empty or malformed")
    try:
        addresses = {ipaddress.ip_address(host.strip("[]"))}
    except ValueError:
        try:
            addresses = {ipaddress.ip_address(item[4][0]) for item in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
        except (OSError, ValueError) as exc:
            raise IntegrationError(f"Could not resolve Foundations database host {host!r}: {exc}") from exc
    if not addresses:
        raise IntegrationError("Foundations database host did not resolve to an address")
    if any(not (address.is_private or address.is_loopback or address.is_link_local) for address in addresses):
        raise IntegrationError("Foundations database host resolves to a public address; use a loopback or private network database endpoint")


def validate_db_settings() -> dict[str, str]:
    values = {
        "host": os.environ.get("HMP_MYSQL_HOST", "127.0.0.1").strip(),
        "port": os.environ.get("HMP_MYSQL_PORT", "3306").strip(),
        "database": os.environ.get("HMP_MYSQL_DATABASE", "hogwartsmp").strip(),
        "user": os.environ.get("HMP_MYSQL_USER", "hogwartsmp").strip(),
        "password": os.environ.get("HMP_MYSQL_PASSWORD", ""),
    }
    try:
        port = int(values["port"])
    except ValueError as exc:
        raise IntegrationError("Foundations database port must be an integer from 1 to 65535") from exc
    if not 1 <= port <= 65535:
        raise IntegrationError("Foundations database port must be an integer from 1 to 65535")
    values["port"] = str(port)
    for key in ("database", "user"):
        if not re.fullmatch(r"[A-Za-z0-9_$-]{1,64}", values[key]):
            raise IntegrationError(f"Foundations database {key} contains unsupported characters")
    if not values["password"]:
        raise IntegrationError("Foundations is enabled but the database password is empty")
    resolve_db_host(values["host"])
    return values


def check_database() -> dict[str, str]:
    cfg = validate_db_settings()
    mysql = shutil.which("mysql")
    if not mysql:
        raise IntegrationError("Foundations is enabled, but the 'mysql' client is not installed; install mysql-client on the AMP host for authenticated startup validation")
    env = os.environ.copy()
    env["MYSQL_PWD"] = cfg["password"]
    command = [mysql, "--protocol=TCP", f"--host={cfg['host']}", f"--port={cfg['port']}", f"--user={cfg['user']}", f"--database={cfg['database']}", "--connect-timeout=5", "--batch", "--skip-column-names", "--execute=SELECT 1"]
    result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=10, check=False)
    if result.returncode or result.stdout.strip() != "1":
        message = (result.stderr or result.stdout).strip().splitlines()
        reason = message[-1] if message else f"mysql exited with code {result.returncode}"
        raise IntegrationError(f"Foundations database authentication/connectivity check failed for {cfg['user']}@{cfg['host']}:{cfg['port']}/{cfg['database']}: {reason}")
    print(f"Foundations database connection verified at {cfg['host']}:{cfg['port']}/{cfg['database']}.")
    return cfg


def validate_admin_bootstrap(selected: dict[str, str]) -> None:
    if "hmp-admin" not in selected:
        return
    secret = os.environ.get("HMP_ADMIN_BOOTSTRAP_SECRET", "")
    if secret and len(secret.encode("utf-8")) < 16:
        raise IntegrationError("hmp-admin bootstrap secret must be at least 16 bytes when supplied; use a unique random secret")


def resource_dirs(root: Path) -> dict[str, Path]:
    base = root / "resources"
    if not base.exists():
        return {}
    if base.is_symlink():
        raise IntegrationError("The resources directory must not be a symlink")
    result = {}
    for path in base.iterdir():
        if path.is_symlink():
            raise IntegrationError(f"Resource symlinks are not accepted: {path.name}")
        if path.is_dir():
            result[path.name] = path
    return result


def sync_foundations_state(root: Path, enabled: bool) -> None:
    """Park all first-party HMP code outside loader discovery while disabled."""
    state = read_state(root)
    managed = set(state.get("managed_resources", [])) | set(state.get("managed_gamemodes", []))
    live = root / "resources"
    parked = root / "foundations-disabled"
    if enabled:
        _mode, selected = requested_all_foundation_resources()
        desired = set(selected)
        moves = [(parked / name, live / name, name) for name in sorted(desired) if (parked / name).exists()]
        collision = next((name for source, destination, name in moves if destination.exists()), None)
        if collision:
            raise IntegrationError(f"Cannot re-enable Foundations: both active and parked copies of {collision} exist")
    else:
        official = {name for name in resource_dirs(root) if name.startswith("hmp-")}
        # The hmp-* namespace is reserved for Foundations. Park even a partial or
        # manually installed pack so disabling Foundations always yields vanilla
        # startup without deleting or modifying any resource files.
        state["managed_resources"] = sorted(managed & FOUNDATION_RESOURCES)
        state["managed_gamemodes"] = sorted(managed & FOUNDATION_GAMEMODES)
        moves = [(live / name, parked / name, name) for name in sorted(managed | official) if (live / name).exists()]
        collision = next((name for source, destination, name in moves if destination.exists()), None)
        if collision:
            raise IntegrationError(f"Cannot disable Foundations: both active and parked copies of {collision} exist")
        if moves:
            parked.mkdir(exist_ok=True)
    moved: list[tuple[Path, Path]] = []
    try:
        for source, destination, _name in moves:
            os.replace(source, destination)
            moved.append((source, destination))
        if not enabled and (managed or official):
            write_state(root, state)
    except Exception:
        for source, destination in reversed(moved):
            if destination.exists() and not source.exists():
                os.replace(destination, source)
        raise


def load_manifest(path: Path) -> dict:
    for item in path.rglob("*"):
        if item.is_symlink():
            raise IntegrationError(f"Resource {path.name!r} contains a symlink: {item.relative_to(path)}")
    manifest_path = path / "package.json"
    if not manifest_path.is_file():
        raise IntegrationError(f"Resource {path.name!r} is missing package.json")
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IntegrationError(f"Invalid resource manifest {manifest_path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("name") != path.name:
        raise IntegrationError(f"Resource directory {path.name!r} must match package.json name")
    metadata = data.get("mafiahub", {})
    if not isinstance(metadata, dict):
        raise IntegrationError(f"Resource {path.name!r} has malformed mafiahub metadata")
    for field in ("resourceDependencies", "serverScripts", "clientScripts", "sharedScripts", "files", "exports"):
        if field in metadata and not isinstance(metadata[field], list):
            raise IntegrationError(f"Resource {path.name!r} mafiahub.{field} must be an array")
    if any(not isinstance(dep, dict) or not isinstance(dep.get("name"), str) for dep in metadata.get("resourceDependencies", [])):
        raise IntegrationError(f"Resource {path.name!r} has a malformed resourceDependencies entry")
    return data


def validate_dependency_order(manifests: dict[str, dict]) -> None:
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(name: str) -> None:
        if name in visiting:
            raise IntegrationError(f"Resource dependency cycle includes {name}")
        if name in visited:
            return
        visiting.add(name)
        metadata = manifests[name].get("mafiahub", {})
        for dep in metadata.get("resourceDependencies", []) if isinstance(metadata, dict) else []:
            if not isinstance(dep, dict) or dep.get("name") not in manifests:
                dependency_name = dep.get("name") if isinstance(dep, dict) else "(malformed)"
                raise IntegrationError(f"Resource {name} depends on missing resource {dependency_name}; enable/install it or disable {name}")
            dependency = dep["name"]
            wanted = str(dep.get("version", ""))
            actual = str(manifests[dependency].get("version", ""))
            if wanted and wanted != actual:
                raise IntegrationError(f"Resource {name} requires {dependency} {wanted}, but {actual or 'no version'} is installed")
            visit(dependency)
            try:
                dependency_priority = int(manifests[dependency].get("mafiahub", {}).get("priority", 0))
                resource_priority = int(metadata.get("priority", 0))
            except (TypeError, ValueError) as exc:
                raise IntegrationError(f"Resource {name} has a non-numeric load priority") from exc
            if dependency_priority > resource_priority:
                raise IntegrationError(f"Resource load order conflict: {name} depends on {dependency}, but its priority {resource_priority} precedes dependency priority {dependency_priority}")
        visiting.remove(name)
        visited.add(name)

    for resource_name in manifests:
        visit(resource_name)


def validate_manifest_runtime_files(name: str, path: Path, manifest: dict) -> None:
    metadata = manifest.get("mafiahub", {})
    for field in ("serverScripts", "clientScripts", "sharedScripts"):
        for script in metadata.get(field, []):
            safe = PurePosixPath(script)
            if safe.is_absolute() or any(part in (".", "..") for part in safe.parts):
                raise IntegrationError(f"Resource {name} has an unsafe {field} path {script!r}")
            if not (path / Path(*safe.parts)).is_file():
                raise IntegrationError(f"Resource {name} references missing {field} file {script}")
    for pattern in metadata.get("files", []):
        safe = PurePosixPath(pattern)
        if safe.is_absolute() or any(part in (".", "..") for part in safe.parts):
            raise IntegrationError(f"Resource {name} has an unsafe client file pattern {pattern!r}")
        try:
            matches = list(path.glob(pattern))
        except (OSError, ValueError) as exc:
            raise IntegrationError(f"Resource {name} has an invalid client file pattern {pattern!r}: {exc}") from exc
        if not matches or any(item.is_symlink() for item in matches):
            raise IntegrationError(f"Resource {name} client file pattern {pattern!r} is missing or resolves to a symlink")


def validate_resources(root: Path, foundations_enabled: bool, custom_enabled: bool) -> None:
    dirs = resource_dirs(root)
    manifests: dict[str, dict] = {}
    for name, path in dirs.items():
        if not RESOURCE_NAME.fullmatch(name):
            raise IntegrationError(f"Invalid resource directory name {name!r}")
        manifests[name] = load_manifest(path)
        validate_manifest_runtime_files(name, path, manifests[name])
    state = read_state(root)
    official = {name for name in dirs if name.startswith("hmp-")}
    custom = set(dirs) - official
    if custom and not custom_enabled:
        raise IntegrationError("Custom resources are installed but Enable custom resources is off; enable it or move them out of resources (they were not deleted)")
    if not foundations_enabled and official:
        raise IntegrationError("Foundations is disabled but hmp-* resources remain active; use AMP Update to park them outside resources/. No resource, config, or player data was deleted.")
    if foundations_enabled:
        mode, selected_modes = requested_all_foundation_resources()
        selected = set(selected_modes)
        if official != selected:
            missing = selected - official
            extra = official - selected
            detail = []
            if missing:
                detail.append("selected but missing: " + ", ".join(sorted(missing)))
            if extra:
                detail.append("active while disabled: " + ", ".join(sorted(extra)))
            raise IntegrationError(f"Foundations {mode} resource selection does not match active files ({'; '.join(detail) or 'selection mismatch'}); run AMP Update to reconcile")
        resource_modes = state.get("resource_modes", {})
        catalog = all_foundation_resource_map()
        official_versions = {str(manifests[name].get("version", "")) for name in official if selected_modes[name] in {"official", "gamemode"}}
        if len(official_versions) > 1 or "" in official_versions:
            raise IntegrationError("Official Foundations resources have mixed or missing versions; install one complete pinned release")
        recorded = state.get("foundations_version")
        if recorded and official_versions and official_versions != {recorded.lstrip("v")}:
            raise IntegrationError(f"Installed official Foundations version {', '.join(sorted(official_versions))} does not match recorded version {recorded}")
        for name in sorted(official):
            manifest = manifests[name]
            metadata = manifest.get("mafiahub", {})
            if selected_modes[name] in {"official", "gamemode"}:
                if str(manifest.get("version", "")) != str(catalog[name]["version"]):
                    raise IntegrationError(f"Official {name} must stay pinned to Foundations {catalog[name]['version']}; installed version is {manifest.get('version')}")
            else:
                required = set(catalog[name].get("exports", []))
                declared = set(metadata.get("exports", []))
                missing_exports = sorted(required - declared)
                if missing_exports:
                    raise IntegrationError(f"Custom replacement {name} is missing declared compatibility exports: {', '.join(missing_exports)}; a matching name alone does not prove compatibility")
                required_dependencies = {item["name"] for item in catalog[name].get("dependencies", [])}
                declared_dependencies = {item["name"] for item in metadata.get("resourceDependencies", [])}
                if not required_dependencies <= declared_dependencies:
                    raise IntegrationError(f"Custom replacement {name} must declare official dependencies: {', '.join(sorted(required_dependencies - declared_dependencies))}")
                if resource_modes.get(name, {}).get("mode") != "custom":
                    raise IntegrationError(f"Custom replacement {name} is not recorded in adapter state; run AMP Update to reconcile it")
        validate_dependency_order(manifests)
        if "hmp-core" in selected and "hmp-mysql" not in selected:
            raise IntegrationError("hmp-core depends on hmp-mysql; enable both in Custom mode")
        print(f"Foundations {mode} resource status: {len(selected)} selected; dependencies, cycles, load priorities, declared exports, scripts, and client assets verified. Custom replacement behavior still needs owner runtime testing.")
    overlaps = sorted(LEGACY_OVERLAP_NAMES & set(dirs)) if foundations_enabled else []
    if overlaps:
        raise IntegrationError("Foundations conflicts with upstream legacy/demo resources: " + ", ".join(overlaps) + ". Move or disable them before starting; the integration preserves their files.")
    validate_dependency_order(manifests)
    if custom:
        print(f"Standalone/custom resources: {len(custom)} manifests and dependencies validated; files are preserved by Foundations updates.")


def api_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "ArcaneMP-AMP/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read(4 * 1024 * 1024).decode("utf-8"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        raise IntegrationError(f"Could not read official Foundations release metadata: {exc}") from exc


def download(url: str, destination: Path, limit: int) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "ArcaneMP-AMP/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response, destination.open("wb") as output:
            total = 0
            while True:
                block = response.read(1024 * 1024)
                if not block:
                    break
                total += len(block)
                if total > limit:
                    raise IntegrationError("Downloaded Foundations release exceeds the 500 MiB safety limit")
                output.write(block)
    except (OSError, urllib.error.URLError) as exc:
        raise IntegrationError(f"Could not download official Foundations release asset: {exc}") from exc


def foundations_release(tag: str) -> tuple[dict, dict]:
    if not VERSION_TAG.fullmatch(tag):
        raise IntegrationError("Foundations version must be an exact release tag such as v0.12.0; 'latest' is not accepted")
    normalized = tag if tag.startswith("v") else "v" + tag
    if normalized != "v" + foundations_catalog()["foundationsVersion"]:
        raise IntegrationError(f"Foundations {normalized} is not in the pinned resource/API catalog; supported version is v{foundations_catalog()['foundationsVersion']}")
    release = api_json(f"https://api.github.com/repos/{FOUNDATIONS_REPO}/releases/tags/{normalized}")
    if release.get("draft") or release.get("prerelease"):
        raise IntegrationError(f"Foundations release {normalized} is a draft or prerelease")
    assets = release.get("assets", [])
    candidates = [asset for asset in assets if str(asset.get("name", "")).lower().endswith(".zip") and "foundations" in str(asset.get("name", "")).lower() and "gamemode" not in str(asset.get("name", "")).lower()]
    if len(candidates) != 1:
        raise IntegrationError(f"Expected exactly one official Foundations pack ZIP in release {normalized}; found {len(candidates)}. No files changed.")
    expected_name = foundations_catalog()["compatibility"].get("releaseAsset")
    if candidates[0].get("name") != expected_name:
        raise IntegrationError(f"Official Foundations asset name changed from pinned {expected_name!r}; update the verified catalog before installing this release")
    remote_digest = str(candidates[0].get("digest", ""))
    expected_digest = foundations_catalog()["compatibility"].get("releaseSha256", "")
    if remote_digest.startswith("sha256:") and remote_digest.removeprefix("sha256:") != expected_digest:
        raise IntegrationError("Official Foundations GitHub asset digest does not match the pinned catalog")
    return release, candidates[0]


def compatible_runtime_info(root: Path) -> dict[str, str]:
    binary_info = detect_arcane_runtime(root)
    state = read_state(root)
    runtime_info = state.get("runtime_info", {})
    if runtime_info.get("runtime_sha256") != binary_info["runtime_sha256"]:
        raise IntegrationError("Foundations compatibility requires detected runtime metadata for this exact ArcaneMP binary. Start once with Foundations disabled so the local information API can record its version.")
    for key in ("node_version", "runtime_sha256"):
        if runtime_info.get(key) != binary_info.get(key):
            raise IntegrationError(f"Stored runtime detection for {key} does not match the imported ArcaneMP binary; start vanilla once to refresh it")
    matching_builds = [item for item in binary_info.get("runtime_builds", []) if item.get("version") == runtime_info.get("arcane_version")]
    if not matching_builds or runtime_info.get("runtime_commit") not in {item.get("commit") for item in matching_builds}:
        raise IntegrationError("ArcaneMP API version does not match an embedded version marker in the imported binary; runtime detection is not trustworthy")
    if not runtime_info.get("mafiahub_framework_version"):
        raise IntegrationError("MafiaHub Framework version has not been detected; start vanilla once with Foundations disabled before installing the database-backed framework")
    return runtime_info


def resolve_foundations_version(preference: str, runtime: dict[str, str]) -> str:
    catalog_version = foundations_catalog()["foundationsVersion"]
    requested = preference.strip().lower()
    if requested in {"", "auto", "automatic"}:
        # Automatic selection is limited to releases for which this integration has a pinned,
        # manifest-by-manifest compatibility catalog. Unknown future tags are never guessed.
        releases = api_json(f"https://api.github.com/repos/{FOUNDATIONS_REPO}/releases?per_page=100")
        tags = {item.get("tag_name") for item in releases if isinstance(item, dict) and not item.get("draft") and not item.get("prerelease")}
        target = "v" + catalog_version
        if target not in tags:
            raise IntegrationError(f"Automatic Foundations selection found no published, catalog-verified compatible release (expected {target})")
        validate_foundations_compatibility(target, runtime)
        foundations_release(target)
        print(f"Foundations release selection: auto resolved to catalog-verified {target}; the published HogwartsMP 1.11+ matrix baseline is met by ArcaneMP {runtime['arcane_version']} under the product-lineage assumption. MafiaHub Framework {runtime['mafiahub_framework_version']} / Node.js {runtime['node_version']} pass their published baselines; live runtime compatibility is not established by this check.")
        return target
    normalized = preference if preference.startswith("v") else "v" + preference
    if normalized != "v" + catalog_version:
        raise IntegrationError(f"Unsupported Foundations upgrade {normalized}; this integration currently supports only catalog-verified v{catalog_version}. Update the integration catalog before selecting newer releases.")
    validate_foundations_compatibility(normalized, runtime)
    return normalized


def cached_foundations_version(preference: str, runtime: dict[str, str], state: dict) -> str:
    """Check previously verified compatibility without requiring Internet at every start."""
    requested = preference.strip().lower()
    target = "v" + foundations_catalog()["foundationsVersion"] if requested in {"", "auto", "automatic"} else (preference if preference.startswith("v") else "v" + preference)
    if target != "v" + foundations_catalog()["foundationsVersion"]:
        raise IntegrationError(f"Unsupported Foundations version {target}; this instance only has a pinned catalog for v{foundations_catalog()['foundationsVersion']}")
    expected = {
        "compatibility_foundations_version": target,
        "compatibility_runtime_sha256": runtime["runtime_sha256"],
        "compatibility_arcane_version": runtime["arcane_version"],
        "compatibility_framework_version": runtime["mafiahub_framework_version"],
        "compatibility_node_version": runtime["node_version"],
    }
    for key, value in expected.items():
        if state.get(key) != value:
            raise IntegrationError(f"Cached compatibility check {key} is stale; run AMP Update while GitHub is reachable")
    return target


def local_server_info(root: Path, timeout: float = 20.0) -> dict[str, str]:
    port = 27015
    host = "127.0.0.1"
    config_path = root / "server.json"
    if config_path.is_file() and not config_path.is_symlink():
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
            port = int(config.get("port", port))
            configured_host = str(config.get("host", "0.0.0.0"))
            host = "127.0.0.1" if configured_host in {"", "0.0.0.0", "::"} else configured_host
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
            raise IntegrationError(f"Cannot query the ArcaneMP local information API because server.json is invalid: {exc}") from exc
    if not 1 <= port <= 65535:
        raise IntegrationError("Cannot query ArcaneMP information API: game port is outside 1-65535")
    url = f"http://{host if ':' not in host else '[' + host + ']'}:{port}/"
    deadline = time.monotonic() + timeout
    last_error = "no response"
    while time.monotonic() < deadline:
        try:
            request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "ArcaneMP-AMP/1.0"})
            with urllib.request.urlopen(request, timeout=2) as response:
                body = json.loads(response.read(1024 * 1024).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError("response was not a JSON object")
            mod_version = str(body.get("mod_version", ""))
            framework_version = str(body.get("framework_version", ""))
            if not re.fullmatch(r"\d+\.\d+\.\d+", mod_version) or not re.fullmatch(r"\d+\.\d+\.\d+", framework_version):
                raise ValueError("mod_version or framework_version is absent/invalid")
            return {"mod_version": mod_version, "mafiahub_framework_version": framework_version}
        except (OSError, urllib.error.URLError, json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
            last_error = str(exc)
            time.sleep(0.25)
    raise IntegrationError(f"ArcaneMP local information API did not return version metadata at {url}: {last_error}")


def detect_arcane_runtime(root: Path) -> dict[str, str]:
    binary = root / "ArcaneMPServer"
    library_matches = list(root.glob("libnode.so.*"))
    if not binary.is_file() or binary.is_symlink():
        raise IntegrationError("Cannot detect ArcaneMP runtime version: ArcaneMPServer is missing")
    if len(library_matches) != 1 or library_matches[0].is_symlink():
        raise IntegrationError("Cannot detect embedded Node.js version: expected exactly one regular libnode.so.* runtime library")
    try:
        binary_data = binary.read_bytes()
        runtime_matches = list(RUNTIME_BUILD_MARKER.finditer(binary_data))
        if not runtime_matches:
            raise IntegrationError("ArcaneMPServer does not contain an embedded version/build marker; Foundations compatibility cannot be verified safely")
        node_data = library_matches[0].read_bytes()
        node_versions = sorted({match.group("version").decode("ascii") for match in EMBEDDED_NODE_VERSION.finditer(node_data)
                                 if int(match.group("version").split(b".", 1)[0]) >= 22})
    except OSError as exc:
        raise IntegrationError(f"Could not inspect ArcaneMP runtime version metadata: {exc}") from exc
    if len(node_versions) != 1:
        raise IntegrationError(f"Could not identify one embedded Node.js 22+ version in {library_matches[0].name}; found {', '.join(node_versions) or 'none'}")
    builds = sorted({(match.group("version").decode("ascii"), match.group("commit").decode("ascii")) for match in runtime_matches})
    releases = sorted({version for version, _commit in builds})
    # The supplied runtime embeds other product/library semver markers too. Its
    # local information API identifies mod_version; it must match an embedded
    # candidate before Foundations compatibility can be accepted.
    release = releases[0] if len(releases) == 1 else ""
    commit = builds[0][1] if len(builds) == 1 else ""
    sha = hashlib.sha256(binary_data).hexdigest()
    return {"arcane_version": release, "runtime_version_candidates": releases, "runtime_builds": [{"version": version, "commit": commit_id} for version, commit_id in builds], "runtime_commit": commit, "runtime_sha256": sha, "node_version": node_versions[0], "node_library": library_matches[0].name}


def validate_foundations_compatibility(tag: str, runtime: dict[str, str]) -> str:
    server_version = runtime.get("arcane_version", "").strip()
    framework_version = runtime.get("mafiahub_framework_version", "").strip()
    node_version = runtime.get("node_version", "").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", server_version):
        raise IntegrationError("The ArcaneMP runtime version was not detected from its imported server binary")
    if not re.fullmatch(r"\d+\.\d+\.\d+", framework_version):
        raise IntegrationError("The MafiaHub Framework version has not been detected from ArcaneMP's local information API; start vanilla once, then enable Foundations")
    if not re.fullmatch(r"\d+\.\d+\.\d+", node_version) or int(node_version.split(".")[0]) < 22:
        raise IntegrationError(f"Foundations requires an embedded Node.js 22-compatible runtime; detected {node_version or 'unknown'}")
    normalized = tag if tag.startswith("v") else "v" + tag
    if normalized != "v0.12.0":
        raise IntegrationError(f"Foundations {normalized} is not in this integration's verified resource catalog; supported release is v0.12.0")
    url = f"https://raw.githubusercontent.com/{FOUNDATIONS_REPO}/{normalized}/COMPATIBILITY.md"
    request = urllib.request.Request(url, headers={"User-Agent": "ArcaneMP-AMP/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            matrix = response.read(1024 * 1024).decode("utf-8")
    except (OSError, urllib.error.URLError, UnicodeDecodeError) as exc:
        raise IntegrationError(f"Could not verify ArcaneMP/Foundations compatibility for {normalized}: {exc}") from exc
    row = next((line for line in matrix.splitlines() if "HogwartsMP scripting host" in line or "ArcaneMP scripting host" in line), None)
    if not row:
        raise IntegrationError(f"Official Foundations {normalized} compatibility matrix does not identify its scripting host baseline")
    versions = re.findall(r"`(\d+\.\d+(?:\.\d+)?)`", row)
    if not versions:
        raise IntegrationError(f"Could not parse the scripting host baseline in official compatibility matrix row: {row.strip()}")
    host = tuple(int(part) for part in server_version.split("."))
    baseline = tuple(int(part) for part in versions[0].split("."))
    host += (0,) * (3 - len(host))
    baseline += (0,) * (3 - len(baseline))
    if "newer" in row.lower():
        compatible = host >= baseline
    else:
        compatible = any(host[:len(tuple(v.split(".")))] == tuple(int(part) for part in v.split(".")) for v in versions)
    if not compatible:
        raise IntegrationError(f"ArcaneMP host {server_version} is not listed as compatible with Foundations {normalized}; matrix row: {row.strip()}")
    framework_row = next((line for line in matrix.splitlines() if "MafiaHub Framework" in line), None)
    framework_min = re.findall(r"`(\d+\.\d+(?:\.\d+)?)`", framework_row or "")
    if not framework_row or not framework_min:
        raise IntegrationError(f"Official Foundations {normalized} compatibility matrix does not identify its MafiaHub Framework baseline")
    def version_tuple(value: str) -> tuple[int, ...]:
        return tuple(int(part) for part in value.split("."))
    if "newer" in framework_row.lower():
        framework_ok = version_tuple(framework_version) >= version_tuple(framework_min[0])
    else:
        framework_ok = version_tuple(framework_version) == version_tuple(framework_min[0])
    if not framework_ok:
        raise IntegrationError(f"ArcaneMP uses MafiaHub Framework {framework_version}, but Foundations {normalized} requires {framework_min[0]} or newer")
    expected = foundations_catalog()["compatibility"]
    if int(node_version.split(".")[0]) < int(expected["embeddedNodeMajor"]):
        raise IntegrationError(f"Foundations {normalized} requires Node.js {expected['embeddedNodeMajor']} or newer; runtime provides {node_version}")
    return normalized


def extract_foundation_pack(archive: zipfile.ZipFile, stage: Path, expected_version: str) -> set[str]:
    infos = safe_zip_members(archive, MAX_FOUNDATIONS_ZIP)
    catalog = foundation_resource_map()
    if expected_version.lstrip("v") != foundations_catalog()["foundationsVersion"]:
        raise IntegrationError(f"Foundations {expected_version} is not in this integration's pinned compatibility catalog")
    resource_roots: dict[str, str] = {}
    for info in infos:
        if info.is_dir():
            continue
        parts = PurePosixPath(info.filename).parts
        for index, part in enumerate(parts[:-1]):
            if part == "resources" and parts[index + 1].startswith("hmp-"):
                resource_roots[parts[index + 1]] = "/".join(parts[: index + 2])
                break
    actual_names = set(resource_roots)
    missing = set(catalog) - actual_names
    unexpected = actual_names - set(catalog)
    if missing or unexpected:
        details = []
        if missing:
            details.append("missing " + ", ".join(sorted(missing)))
        if unexpected:
            details.append("unexpected " + ", ".join(sorted(unexpected)))
        raise IntegrationError("Official Foundations ZIP does not match the pinned 30-resource catalog: " + "; ".join(details))
    for name, prefix in resource_roots.items():
        if not RESOURCE_NAME.fullmatch(name):
            raise IntegrationError(f"Unsafe official resource name {name!r}")
        for info in infos:
            if not info.is_dir() and info.filename.startswith(prefix + "/"):
                relative = PurePosixPath(info.filename).parts[len(PurePosixPath(prefix).parts):]
                if not relative or any(part in (".", "..") for part in relative):
                    raise IntegrationError(f"Unsafe Foundation resource path {info.filename!r}")
                dest = stage / name / Path(*relative)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, dest.open("wb") as target:
                    shutil.copyfileobj(source, target)
    # The upstream ZIP ships resource configuration examples separately from
    # resources. Preserve those examples as defaults, while never replacing the
    # operator's existing data/hmp-*.json configuration.
    seed_data = stage / ".amp-config-seed"
    seed_data.mkdir(exist_ok=True)
    config_names: set[str] = set()
    for info in infos:
        if info.is_dir():
            continue
        parts = PurePosixPath(info.filename).parts
        if len(parts) < 2 or parts[-2] != "data" or not parts[-1].startswith("hmp-") or not parts[-1].endswith(".json"):
            continue
        if "examples" not in parts:
            continue
        filename = parts[-1]
        if filename in config_names:
            raise IntegrationError(f"Found duplicate Foundations example configuration {filename}")
        config_names.add(filename)
        with archive.open(info) as source, (seed_data / filename).open("wb") as target:
            shutil.copyfileobj(source, target)
    manifests = {name: load_manifest(stage / name) for name in resource_roots}
    versions = {str(manifest.get("version", "")) for manifest in manifests.values()}
    if versions != {expected_version.lstrip("v")}:
        raise IntegrationError(f"Release tag {expected_version} does not match resource versions: {', '.join(sorted(versions))}")
    for name, manifest in manifests.items():
        expected = catalog[name]
        metadata = manifest.get("mafiahub", {})
        if manifest.get("name") != name or manifest.get("version") != expected["version"]:
            raise IntegrationError(f"Foundations resource {name} does not match the pinned catalog name/version")
        if sorted(metadata.get("exports", [])) != sorted(expected.get("exports", [])):
            raise IntegrationError(f"Foundations resource {name} exports differ from the official v{expected_version.lstrip('v')} catalog")
        if sorted(metadata.get("resourceDependencies", []), key=lambda item: item.get("name", "")) != sorted(expected.get("dependencies", []), key=lambda item: item.get("name", "")):
            raise IntegrationError(f"Foundations resource {name} dependency manifest differs from the pinned catalog")
        if metadata.get("priority", 0) != expected.get("priority", 0):
            raise IntegrationError(f"Foundations resource {name} priority differs from the pinned catalog")
        validate_manifest_runtime_files(name, stage / name, manifest)
        for dep in manifest.get("mafiahub", {}).get("resourceDependencies", []):
            dependency = dep.get("name") if isinstance(dep, dict) else None
            if dependency not in manifests:
                raise IntegrationError(f"Official pack resource {name} is missing dependency {dependency!r}")
            wanted = str(dep.get("version", "")) if isinstance(dep, dict) else ""
            if wanted and str(manifests[dependency].get("version", "")) != wanted:
                raise IntegrationError(f"Official pack resource {name} needs {dependency} {wanted}")
    validate_dependency_order(manifests)
    return set(resource_roots)


def extract_gamemode_pack(archive: zipfile.ZipFile, stage: Path, expected_version: str) -> set[str]:
    """Validate and stage the separate, official version-locked gamemode archive."""
    infos = safe_zip_members(archive, MAX_FOUNDATIONS_ZIP)
    catalog = gamemode_resource_map()
    manifests = [item for item in infos if PurePosixPath(item.filename).name == "gamemodes.json" and not item.is_dir()]
    if len(manifests) != 1:
        raise IntegrationError("Official gamemode ZIP must contain exactly one gamemodes.json pack manifest")
    try:
        pack = json.loads(archive.read(manifests[0]).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise IntegrationError(f"Official gamemode pack manifest is invalid: {exc}") from exc
    required = {"name": "hmp-gamemodes", "version": expected_version.lstrip("v"), "schemaVersion": 1}
    if not isinstance(pack, dict) or any(pack.get(key) != value for key, value in required.items()):
        raise IntegrationError("Official gamemode pack version or schema does not match the pinned release")
    if pack.get("requires", {}).get("hogwarts-mp-foundations") != expected_version.lstrip("v"):
        raise IntegrationError("Official gamemode pack does not require the matching pinned Foundations core version")
    expected_names = set(catalog)
    declared = {item.get("name") for item in pack.get("resources", []) if isinstance(item, dict)}
    if declared != expected_names or any(item.get("version") != expected_version.lstrip("v") for item in pack.get("resources", []) if isinstance(item, dict)):
        raise IntegrationError("Official gamemode pack manifest does not list the exact pinned gamemode set/version")
    roots: dict[str, str] = {}
    for info in infos:
        if info.is_dir():
            continue
        parts = PurePosixPath(info.filename).parts
        for index, part in enumerate(parts[:-1]):
            if part == "resources" and parts[index + 1] in catalog:
                roots[parts[index + 1]] = "/".join(parts[:index + 2])
                break
    if set(roots) != expected_names:
        raise IntegrationError("Official gamemode ZIP is missing or adds resources outside the pinned v0.12.0 catalog")
    for name, prefix in roots.items():
        for info in infos:
            if info.is_dir() or not info.filename.startswith(prefix + "/"):
                continue
            relative = PurePosixPath(info.filename).parts[len(PurePosixPath(prefix).parts):]
            if not relative or any(part in {".", ".."} for part in relative):
                raise IntegrationError(f"Unsafe gamemode resource path {info.filename!r}")
            destination = stage / name / Path(*relative)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, destination.open("wb") as target:
                shutil.copyfileobj(source, target)
    staged = {name: load_manifest(stage / name) for name in roots}
    for name, manifest in staged.items():
        expected = catalog[name]
        metadata = manifest.get("mafiahub", {})
        if manifest.get("version") != expected_version.lstrip("v") or manifest.get("name") != name:
            raise IntegrationError(f"Gamemode {name} name/version differs from the pinned release")
        for field in ("serverScripts", "clientScripts", "sharedScripts", "files", "exports"):
            if metadata.get(field, []) != expected.get(field, []):
                raise IntegrationError(f"Gamemode {name} mafiahub.{field} differs from its pinned upstream manifest")
        if metadata.get("priority", 0) != expected.get("priority", 0):
            raise IntegrationError(f"Gamemode {name} load priority differs from its pinned upstream manifest")
        if metadata.get("resourceDependencies", []) != expected.get("dependencies", []):
            raise IntegrationError(f"Gamemode {name} dependency manifest differs from its pinned upstream manifest")
        validate_manifest_runtime_files(name, stage / name, manifest)
    return set(roots)


def install_gamemodes(root: Path, tag: str, selected: set[str], update: bool) -> None:
    if not selected:
        return
    catalog = foundations_catalog()
    version = catalog["foundationsVersion"]
    normalized = tag if tag.startswith("v") else "v" + tag
    if normalized != "v" + version:
        raise IntegrationError(f"Unsupported gamemode upgrade {normalized}; the pinned catalog only supports v{version}")
    managed = set(read_state(root).get("managed_gamemodes", []))
    live, parked = root / "resources", root / "foundations-disabled"
    for name in selected:
        if name not in FOUNDATION_GAMEMODES:
            raise IntegrationError(f"Unknown official gamemode {name}")
        if ((live / name).exists() or (parked / name).exists()) and name not in managed:
            raise IntegrationError(f"Refusing to replace unowned gamemode {name}; move or back it up first")
        if (live / name).exists() and (parked / name).exists():
            raise IntegrationError(f"Both active and parked copies exist for {name}; resolve the collision before updating")
    # Reject unsafe ownership/collision states before making a network request.
    # This keeps recovery actionable even when GitHub is unavailable or rate-limited.
    release, _core_asset = foundations_release(normalized)
    assets = release.get("assets", [])
    asset_name = catalog["compatibility"].get("gamemodeReleaseAsset")
    asset = next((item for item in assets if item.get("name") == asset_name), None)
    if not asset or not asset.get("browser_download_url"):
        raise IntegrationError(f"Foundations release {normalized} has no official {asset_name} archive")
    temp = Path(tempfile.mkdtemp(prefix=".arcanemp-gamemode-download-", dir=root))
    stage = Path(tempfile.mkdtemp(prefix=".arcanemp-gamemode-stage-", dir=root))
    old = Path(tempfile.mkdtemp(prefix=".arcanemp-gamemode-old-", dir=root))
    installed: list[tuple[str, Path]] = []
    retained: Path | None = None
    try:
        archive_path = temp / "gamemodes.zip"
        download(asset["browser_download_url"], archive_path, MAX_FOUNDATIONS_ZIP)
        digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
        expected_digest = catalog["compatibility"].get("gamemodeReleaseSha256", "")
        if not re.fullmatch(r"[0-9a-f]{64}", expected_digest) or digest != expected_digest:
            raise IntegrationError(f"Official gamemode archive SHA-256 mismatch (expected {expected_digest or 'a pinned digest'}, received {digest})")
        with zipfile.ZipFile(archive_path) as archive:
            names = extract_gamemode_pack(archive, stage, normalized)
        state = read_state(root)
        for name in sorted(selected):
            if name not in names:
                raise IntegrationError(f"Official gamemode ZIP did not contain selected resource {name}")
            active, parked_copy = live / name, parked / name
            existing = active if active.exists() else parked_copy if parked_copy.exists() else None
            if existing and not update:
                if load_manifest(existing).get("version") == version:
                    continue
                raise IntegrationError(f"{name} is already installed at another version; enable controlled update after taking a database backup")
            if existing:
                os.replace(existing, old / name)
            destination_root = parked if existing == parked_copy else live
            destination_root.mkdir(exist_ok=True)
            os.replace(stage / name, destination_root / name)
            installed.append((name, destination_root))
        if any(old.iterdir()):
            backup_root = root / "backups"
            backup_root.mkdir(exist_ok=True)
            retained = backup_root / f"gamemodes-code-{time.time_ns()}-{os.getpid()}"
            os.replace(old, retained)
            history = state.get("gamemode_code_backups", [])
            history.append({"version": state.get("foundations_version"), "path": str(retained.relative_to(root))})
            state["gamemode_code_backups"] = history[-5:]
            if flag("HMP_AMP_BACKUP_DATABASE", True):
                state["database_backup_pending"] = {"from": state.get("foundations_version"), "to": normalized, "kind": "gamemode update"}
        state["managed_gamemodes"] = sorted(set(state.get("managed_gamemodes", [])) | set(selected))
        write_state(root, state)
        print(f"Installed official Foundations gamemodes {normalized}: {', '.join(sorted(selected))}; prior code is retained when replaced.")
    except Exception:
        for name, destination_root in reversed(installed):
            current = destination_root / name
            if current.exists():
                shutil.rmtree(current)
            previous = old / name
            if not previous.exists() and retained:
                previous = retained / name
            if previous.exists():
                os.replace(previous, destination_root / name)
        raise
    finally:
        shutil.rmtree(temp, ignore_errors=True)
        shutil.rmtree(stage, ignore_errors=True)
        shutil.rmtree(old, ignore_errors=True)


def backup_before_update(root: Path, cfg: dict[str, str]) -> None:
    if not flag("HMP_AMP_BACKUP_DATABASE", True):
        print("Database backup is disabled by Framework Settings.")
        return
    executable = shutil.which("mysqldump")
    if not executable:
        raise IntegrationError("Database backup is enabled but mysqldump is unavailable; install mysql-client or disable the backup option explicitly")
    directory = root / "backups"
    directory.mkdir(mode=0o700, exist_ok=True)
    if os.name != "nt":
        directory.chmod(0o700)
    timestamp = __import__('datetime').datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    target = directory / f"foundations-{cfg['database']}-{timestamp}.sql"
    env = os.environ.copy()
    env["MYSQL_PWD"] = cfg["password"]
    command = [executable, f"--host={cfg['host']}", f"--port={cfg['port']}", f"--user={cfg['user']}", "--single-transaction", "--routines", "--triggers", "--databases", cfg["database"]]
    with target.open("xb") as output:
        os.chmod(target, 0o600)
        result = subprocess.run(command, env=env, stdout=output, stderr=subprocess.PIPE, timeout=300, check=False)
    if result.returncode or target.stat().st_size == 0:
        target.unlink(missing_ok=True)
        raise IntegrationError(f"mysqldump failed before Foundations update: {result.stderr.decode('utf-8', 'replace').strip() or result.returncode}")
    os.chmod(target, 0o600)
    data_backup = directory / f"foundations-config-{timestamp}"
    data_backup.mkdir(mode=0o700)
    for item in (root / "data").glob("hmp-*.json"):
        shutil.copy2(item, data_backup / item.name)
        os.chmod(data_backup / item.name, 0o600)
    print(f"Database and Foundations config backup created at {target}.")


def install_foundations(root: Path, tag: str, update: bool) -> None:
    state = read_state(root)
    previous_version = state.get("foundations_version")
    target_tag = tag if tag.startswith("v") else "v" + tag
    installed = {name for name in resource_dirs(root) if name in FOUNDATION_RESOURCES}
    parked = root / "foundations-disabled"
    parked_existing = {path.name for path in parked.iterdir() if path.is_dir() and path.name in FOUNDATION_RESOURCES} if parked.exists() else set()
    managed = set(state.get("managed_resources", []))
    unowned = (installed | parked_existing) - managed
    if unowned:
        raise IntegrationError("Refusing to replace unowned Foundations-looking resources: " + ", ".join(sorted(unowned)))
    collisions = installed & parked_existing
    if collisions:
        raise IntegrationError("Both active and parked copies exist for " + ", ".join(sorted(collisions)) + "; compare them before updating")
    if (installed | parked_existing) == FOUNDATION_RESOURCES and not update:
        print("Foundations is already present; automatic installation did not replace it.")
        return
    if (installed | parked_existing) == FOUNDATION_RESOURCES and update and state.get("foundations_version") == target_tag:
        print(f"Foundations {target_tag} is already installed.")
        return
    runtime = compatible_runtime_info(root)
    normalized_tag = resolve_foundations_version(tag, runtime)
    target_tag = normalized_tag
    release, asset = foundations_release(normalized_tag)
    if (installed or parked_existing) and flag("HMP_AMP_BACKUP_DATABASE", True) and not shutil.which("mysqldump"):
        raise IntegrationError("Database backup is enabled but mysqldump is unavailable; install mysql-client or disable the backup option before replacing the resource pack")
    temp = Path(tempfile.mkdtemp(prefix=".arcanemp-foundations-download-", dir=root))
    stage = Path(tempfile.mkdtemp(prefix=".arcanemp-foundations-stage-", dir=root))
    old = Path(tempfile.mkdtemp(prefix=".arcanemp-foundations-old-", dir=root))
    committed: list[str] = []
    seeded_configs: list[Path] = []
    parked_before: set[str] = set()
    try:
        archive_path = temp / "foundations.zip"
        download(asset["browser_download_url"], archive_path, MAX_FOUNDATIONS_ZIP)
        with archive_path.open("rb") as archive_stream:
            digest = hashlib.file_digest(archive_stream, "sha256").hexdigest()
        expected_digest = foundations_catalog()["compatibility"].get("releaseSha256", "")
        if not re.fullmatch(r"[0-9a-f]{64}", expected_digest) or digest != expected_digest:
            raise IntegrationError(f"Downloaded official Foundations archive SHA-256 mismatch (expected {expected_digest or 'a pinned digest'}, received {digest}); no resources were installed")
        with zipfile.ZipFile(archive_path) as archive:
            names = extract_foundation_pack(archive, stage, target_tag)
        # Do not overwrite a manually installed hmp-* resource unless the adapter recorded it as managed.
        managed = set(state.get("managed_resources", []))
        for name in names:
            existing = root / "resources" / name
            if existing.exists() and name not in managed:
                raise IntegrationError(f"Refusing to replace unowned resource {name}; move or back it up, then retry")
        for name in names:
            existing = root / "resources" / name
            parked_resource = parked / name
            if parked_resource.exists():
                os.replace(parked_resource, old / name)
                parked_before.add(name)
            if existing.exists():
                os.replace(existing, old / name)
            os.replace(stage / name, existing)
            committed.append(name)
        previous = set(state.get("managed_resources", []))
        for stale in previous - names:
            stale_path = root / "resources" / stale
            if stale_path.exists():
                os.replace(stale_path, old / stale)
        retained = None
        if any(old.iterdir()):
            backup_root = root / "backups"
            backup_root.mkdir(exist_ok=True)
            retained = backup_root / f"foundations-code-{time.time_ns()}-{os.getpid()}"
            os.replace(old, retained)
        state["managed_resources"] = sorted(names)
        state["foundations_version"] = target_tag
        state["foundations_release_url"] = release.get("html_url")
        state["compatibility_foundations_version"] = normalized_tag
        state["compatibility_runtime_sha256"] = runtime["runtime_sha256"]
        state["compatibility_arcane_version"] = runtime["arcane_version"]
        state["compatibility_framework_version"] = runtime["mafiahub_framework_version"]
        state["compatibility_node_version"] = runtime["node_version"]
        if (installed or parked_existing) and flag("HMP_AMP_BACKUP_DATABASE", True):
            state["database_backup_pending"] = {"from": previous_version, "to": target_tag}
        seed_data = stage / ".amp-config-seed"
        target_data = root / "data"
        target_data.mkdir(exist_ok=True)
        for example in seed_data.glob("hmp-*.json") if seed_data.exists() else []:
            destination = target_data / example.name
            if not destination.exists():
                with example.open("rb") as source, destination.open("xb") as target:
                    shutil.copyfileobj(source, target)
                os.chmod(destination, 0o600)
                seeded_configs.append(destination)
        if retained:
            history = state.get("foundations_code_backups", [])
            history.append({"version": previous_version, "path": str(retained.relative_to(root))})
            state["foundations_code_backups"] = history[-5:]
        write_state(root, state)
        print(f"Installed official Foundations {target_tag} ({len(names)} resources). Previous code retained at {retained or 'not applicable'}; custom resources were preserved.")
    except Exception:
        for path in seeded_configs:
            path.unlink(missing_ok=True)
        for name in committed:
            active = root / "resources" / name
            if active.exists():
                shutil.rmtree(active)
        for backup_dir in (old, retained if "retained" in locals() and retained else None):
            if backup_dir and backup_dir.exists():
                for backup in list(backup_dir.iterdir()):
                    destination_root = parked if backup.name in parked_before else root / "resources"
                    destination_root.mkdir(exist_ok=True)
                    os.replace(backup, destination_root / backup.name)
        raise
    finally:
        shutil.rmtree(temp, ignore_errors=True)
        shutil.rmtree(stage, ignore_errors=True)
        shutil.rmtree(old, ignore_errors=True)


def rollback_foundations_code(root: Path) -> None:
    state = read_state(root)
    history = state.get("foundations_code_backups", [])
    if not history:
        raise IntegrationError("No retained Foundations code backup is available")
    entry = history[-1]
    relative = Path(str(entry.get("path", "")))
    backup = (root / relative).resolve()
    if root.resolve() not in backup.parents or not backup.is_dir():
        raise IntegrationError("The retained Foundations code backup path is missing or outside this instance")
    restored = {path.name for path in backup.iterdir() if path.is_dir() and path.name.startswith("hmp-")}
    if not restored:
        raise IntegrationError("The retained Foundations code backup contains no resource directories")
    live = root / "resources"
    current_names = set(state.get("managed_resources", []))
    current_version = state.get("foundations_version")
    current = root / "backups" / f"foundations-code-before-rollback-{__import__('datetime').datetime.now().strftime('%Y%m%d-%H%M%S')}"
    current.mkdir(parents=True, mode=0o700)
    for name in sorted(current_names):
        path = live / name
        if path.exists():
            os.replace(path, current / name)
    try:
        for name in sorted(restored):
            destination = live / name
            if destination.exists():
                raise IntegrationError(f"Cannot roll back because resource {name} already exists")
            os.replace(backup / name, destination)
        history.pop()
        # Keep the code being replaced as the next rollback entry, so rollback
        # remains reversible and state continues to identify the active pack.
        history.append({"version": current_version, "path": str(current.relative_to(root))})
        state["foundations_code_backups"] = history[-5:]
        state["foundations_version"] = entry.get("version")
        state["managed_resources"] = sorted(restored)
        write_state(root, state)
    except Exception:
        for name in restored:
            active = live / name
            if active.exists():
                os.replace(active, backup / name)
        for name in current_names:
            old = current / name
            if old.exists():
                os.replace(old, live / name)
        raise
    print(f"Restored Foundations code {state['foundations_version'] or '(previous version unknown)'}. Code rollback does not reverse database migrations; restore the matching SQL backup if needed.")


def update_server_config(root: Path) -> None:
    config_path = root / "server.json"
    if not config_path.exists():
        return  # ArcaneMP writes the authoritative defaults on first launch.
    if config_path.is_symlink():
        raise IntegrationError("server.json must not be a symlink")
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IntegrationError(f"Invalid server.json: {exc}") from exc
    if not isinstance(config, dict):
        raise IntegrationError("Invalid server.json: expected a JSON object")
    # Current ArcaneMP builds require these framework keys to exist when a
    # server.json is supplied. Older template seeds omitted `map`; preserve
    # existing values and add only missing defaults.
    defaults = {"host": "0.0.0.0", "map": "", "maxplayers": 32, "server-token": ""}
    for key, value in defaults.items():
        config.setdefault(key, value)
    for key in ("host", "map", "server-token"):
        if not isinstance(config.get(key), str):
            raise IntegrationError(f"Invalid server.json: {key} must be a string")
    if isinstance(config.get("maxplayers"), bool) or not isinstance(config.get("maxplayers"), int) or config["maxplayers"] < 1:
        raise IntegrationError("Invalid server.json: maxplayers must be a positive integer")
    port_raw = os.environ.get("HMP_AMP_SERVER_PORT", "27015")
    try:
        port = int(port_raw)
    except ValueError as exc:
        raise IntegrationError("AMP game port must be an integer from 1 to 65535") from exc
    if not 1 <= port <= 65535:
        raise IntegrationError("AMP game port must be an integer from 1 to 65535")
    config["port"] = port
    temp = config_path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    os.chmod(temp, 0o600)
    os.replace(temp, config_path)


def reconcile(root: Path) -> None:
    prepare_directories(root)
    archive = os.environ.get("HMP_AMP_IMPORT_ARCHIVE", "").strip()
    if archive:
        archive_path = Path(archive).expanduser()
        if not archive_path.is_absolute():
            archive_path = root / archive_path
        if archive_path.is_symlink():
            raise IntegrationError("Manual server archive must not be a symlink")
        resolved_archive = archive_path.resolve()
        try:
            resolved_archive.relative_to(root.resolve())
        except ValueError as exc:
            raise IntegrationError("Manual server archive must be inside this AMP instance directory") from exc
        install_server_archive(root, resolved_archive)
    elif not (root / "ArcaneMPServer").is_file():
        raise IntegrationError("ArcaneMP Linux server is not installed. Upload the official server-linux ZIP, set Manual ArcaneMP Linux archive path, then run AMP Update.")
    foundations_enabled = flag("HMP_AMP_ENABLE_FOUNDATIONS")
    mode, selection = requested_foundation_resources()
    gamemodes = requested_gamemode_resources()
    if foundations_enabled:
        runtime = compatible_runtime_info(root)
        binary_info = detect_arcane_runtime(root)
        matching = [item for item in binary_info.get("runtime_builds", []) if item.get("version") == runtime.get("arcane_version")]
        if not matching or runtime.get("runtime_commit") not in {item.get("commit") for item in matching}:
            raise IntegrationError("ArcaneMP version reported by its local API differs from the imported runtime binary; refusing an unverified Foundations combination")
        selected_tag = resolve_foundations_version(os.environ.get("HMP_AMP_FOUNDATIONS_VERSION", "auto"), runtime)
        selected_present = set(selection) <= {name for name in resource_dirs(root) if name.startswith("hmp-")}
        if not selected_present and flag("HMP_AMP_AUTO_INSTALL_FOUNDATIONS"):
            install_foundations(root, selected_tag, update=False)
        elif flag("HMP_AMP_AUTO_UPDATE_FOUNDATIONS"):
            install_foundations(root, selected_tag, update=True)
        if gamemodes and (flag("HMP_AMP_AUTO_INSTALL_FOUNDATIONS") or flag("HMP_AMP_AUTO_UPDATE_FOUNDATIONS")):
            present_core = {name for name in resource_dirs(root) if name in FOUNDATION_RESOURCES}
            parked_core = {name for name in (root / "foundations-disabled").iterdir() if name.is_dir() and name.name in FOUNDATION_RESOURCES} if (root / "foundations-disabled").exists() else set()
            if not set(selection) <= (present_core | parked_core):
                raise IntegrationError("Install the selected Foundations core resources before installing optional gamemodes")
            install_gamemodes(root, selected_tag, set(gamemodes), update=flag("HMP_AMP_AUTO_UPDATE_FOUNDATIONS"))
        sync_foundations_state(root, True)
        reconcile_resource_selection(root, mode, selection)
        reconcile_gamemode_selection(root, gamemodes)
        has_selected = set(selection) <= {name for name in resource_dirs(root) if name.startswith("hmp-")}
        if not has_selected:
            missing = sorted(set(selection) - set(resource_dirs(root)))
            raise IntegrationError("Foundations resources are missing: " + ", ".join(missing) + ". Upload the official compatible release pack or enable automatic installation.")
        installed_versions = {str(load_manifest(resource_dirs(root)[name]).get("version", "")) for name, kind in selection.items() if kind == "official"}
        if installed_versions and installed_versions != {foundations_catalog()["foundationsVersion"]}:
            raise IntegrationError(f"Official Foundations resources must all be pinned to v{foundations_catalog()['foundationsVersion']}; found {', '.join(sorted(installed_versions))}")
        state = read_state(root)
        state["foundations_version"] = selected_tag
        state["compatibility_foundations_version"] = selected_tag
        state["compatibility_runtime_sha256"] = runtime["runtime_sha256"]
        state["compatibility_arcane_version"] = runtime["arcane_version"]
        state["compatibility_framework_version"] = runtime["mafiahub_framework_version"]
        state["compatibility_node_version"] = runtime["node_version"]
        write_state(root, state)
        # The official pack provides resource JSON examples; seed missing files without
        # overwriting any operator configuration already present in data/.
        print(f"Compatibility baseline: passed; Foundations {selected_tag} / ArcaneMP {runtime['arcane_version']} (binary SHA-256 {runtime['runtime_sha256'][:12]}), MafiaHub Framework {runtime['mafiahub_framework_version']}, embedded Node.js {runtime['node_version']}. ArcaneMP host-name continuity and live scripting/client behavior still require confirmation.")
        print(f"Resource validation status: {mode} mode, {len(selection)} enabled resources; official release versions remain pinned together.")
        print(f"Optional Foundations gamemodes: {', '.join(sorted(gamemodes)) if gamemodes else 'none selected'}.")
    else:
        sync_foundations_state(root, False)
        print("Foundations status: Disabled (vanilla ArcaneMP mode); no database configuration is required.")
    validate_resources(root, foundations_enabled, flag("HMP_AMP_ENABLE_CUSTOM_RESOURCES", True))
    print("AMP ArcaneMP update reconciliation complete.")


def run_server(root: Path) -> None:
    prepare_directories(root)
    binary = root / "ArcaneMPServer"
    if not binary.is_file() or binary.is_symlink():
        raise IntegrationError("ArcaneMPServer is missing. Upload and import the official Linux server archive with AMP Update.")
    if os.geteuid() == 0:
        raise IntegrationError("Refusing to run ArcaneMP as root. Run this AMP instance under its unprivileged instance account.")
    enabled = flag("HMP_AMP_ENABLE_FOUNDATIONS")
    custom_enabled = flag("HMP_AMP_ENABLE_CUSTOM_RESOURCES", True)
    sync_foundations_state(root, enabled)
    validate_resources(root, enabled, custom_enabled)
    if enabled:
        runtime = compatible_runtime_info(root)
        state = read_state(root)
        tag = cached_foundations_version(os.environ.get("HMP_AMP_FOUNDATIONS_VERSION", "auto"), runtime, state)
        print(f"Compatibility status: validated ArcaneMP {runtime['arcane_version']}, Foundations {tag}, MafiaHub Framework {runtime['mafiahub_framework_version']}, embedded Node.js {runtime['node_version']}.", flush=True)
        cfg = check_database()
        pending_backup = state.get("database_backup_pending")
        if pending_backup:
            backup_before_update(root, cfg)
            state["database_backup_pending"] = None
            state["last_database_backup_for_update"] = pending_backup
            write_state(root, state)
    update_server_config(root)
    os.chdir(root)
    env = os.environ.copy()
    if not enabled:
        for key in ("HMP_MYSQL_HOST", "HMP_MYSQL_PORT", "HMP_MYSQL_DATABASE", "HMP_MYSQL_USER", "HMP_MYSQL_PASSWORD", "HMP_ADMIN_BOOTSTRAP_SECRET"):
            env.pop(key, None)
    else:
        _mode, selected = requested_all_foundation_resources()
        validate_admin_bootstrap(selected)
        if "hmp-admin" not in selected:
            env.pop("HMP_ADMIN_BOOTSTRAP_SECRET", None)
        # Safe defaults from the upstream installation guidance. Operators can
        # still tighten policy in their dedicated resource configuration.
        env.setdefault("HMP_ADMIN_REQUIRE_VERIFIED", "true")
        env.setdefault("HMP_ADMIN_UNSAFE_ASSERTED_BANS", "false")
    env["LD_LIBRARY_PATH"] = str(root) + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    # Keep the helper as AMP's managed foreground process so stdout remains a live
    # Generic Module console. Pass stdin through for server console commands.
    child = subprocess.Popen([str(binary)], cwd=root, env=env, stdin=sys.stdin,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace", bufsize=1)
    ready = False
    previous_sigterm = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGTERM, lambda _signum, _frame: child.terminate() if child.poll() is None else None)
    try:
        assert child.stdout is not None
        for line in child.stdout:
            print(line, end="", flush=True)
            if not ready and re.search(r"Server successfully started", line, re.IGNORECASE):
                ready = True
                try:
                    detected = local_server_info(root)
                    actual = detect_arcane_runtime(root)
                    if detected["mod_version"] not in actual["runtime_version_candidates"]:
                        raise IntegrationError(f"ArcaneMP local API reports {detected['mod_version']} but embedded runtime markers are {', '.join(actual['runtime_version_candidates'])}")
                    matching = [item for item in actual["runtime_builds"] if item["version"] == detected["mod_version"]]
                    if len(matching) != 1:
                        raise IntegrationError(f"ArcaneMP version {detected['mod_version']} has ambiguous embedded build identifiers")
                    info = {**actual, "arcane_version": detected["mod_version"], "runtime_commit": matching[0]["commit"], "mafiahub_framework_version": detected["mafiahub_framework_version"], "detected_at": int(time.time())}
                    current = read_state(root)
                    if enabled:
                        cached_foundations_version(os.environ.get("HMP_AMP_FOUNDATIONS_VERSION", "auto"), info, current)
                    current["runtime_info"] = info
                    write_state(root, current)
                    print(f"[ArcaneMP AMP] Runtime detected: ArcaneMP {info['arcane_version']} ({info['runtime_commit']}), MafiaHub Framework {info['mafiahub_framework_version']}, embedded Node.js {info['node_version']}.", flush=True)
                except IntegrationError as exc:
                    if enabled:
                        print(f"[ArcaneMP AMP] ERROR: {exc}", file=sys.stderr, flush=True)
                        child.terminate()
                    else:
                        print(f"[ArcaneMP AMP] WARNING: runtime API detection failed: {exc}", file=sys.stderr, flush=True)
        return_code = child.wait()
    except KeyboardInterrupt:
        child.terminate()
        return_code = child.wait(timeout=15)
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm)
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=15)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
    if return_code:
        raise IntegrationError(f"ArcaneMP exited with status {return_code}")


def main() -> int:
    parser = argparse.ArgumentParser(description="ArcaneMP AMP Generic Module helper")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in ("reconcile", "run", "rollback"):
        sub = subparsers.add_parser(name)
        sub.add_argument("--root", required=True, type=Path)
        sub.add_argument("--setting", action="append", default=[], metavar="NAME=VALUE",
                         help="AMP update-time non-secret setting; only an explicit allowlist is accepted")
    args = parser.parse_args()
    try:
        allowed = update_setting_allowlist()
        for pair in args.setting:
            name, separator, value = pair.partition("=")
            if not separator or name not in allowed:
                raise IntegrationError(f"Unsupported update setting {name!r}; secrets are never accepted as command-line settings")
            if len(value) > 4096 or "\x00" in value:
                raise IntegrationError(f"Update setting {name} is too long or contains a NUL byte")
            os.environ[name] = value
        root = args.root.expanduser().resolve(strict=False)
        if args.command == "reconcile":
            reconcile(root)
        elif args.command == "rollback":
            rollback_foundations_code(root)
        else:
            run_server(root)
    except IntegrationError as exc:
        print(f"[ArcaneMP AMP] ERROR: {exc}", file=sys.stderr, flush=True)
        return 2
    except (OSError, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        print(f"[ArcaneMP AMP] ERROR: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
