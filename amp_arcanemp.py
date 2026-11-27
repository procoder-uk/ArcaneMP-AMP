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
import socket
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

FOUNDATIONS_REPO = "arcane-mp/foundations"
STATE_FILE = ".arcanemp-amp-state.json"
MAX_SERVER_ZIP = 500 * 1024 * 1024
MAX_FOUNDATIONS_ZIP = 500 * 1024 * 1024
SERVER_FILES = {"ArcaneMPServer", "crashpad_handler"}
FOUNDATION_RESOURCES = {
    "hmp-mysql", "hmp-lib", "hmp-audio", "hmp-ui", "hmp-core", "hmp-pvp", "hmp-houses",
    "hmp-characters", "hmp-spawn", "hmp-inventory", "hmp-blips", "hmp-banking", "hmp-interact",
    "hmp-activities", "hmp-doors", "hmp-world", "hmp-express", "hmp-worldstate", "hmp-loot",
    "hmp-beasts", "hmp-npcs", "hmp-emotes", "hmp-shops", "hmp-progression", "hmp-spells",
    "hmp-duels", "hmp-jobs", "hmp-business", "hmp-admin", "hmp-webhooks",
}
RESOURCE_NAME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$")
VERSION_TAG = re.compile(r"^v?\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")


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
    managed = set(state.get("managed_resources", []))
    live = root / "resources"
    parked = root / "foundations-disabled"
    if enabled:
        moves = [(parked / name, live / name, name) for name in sorted(managed) if (parked / name).exists()]
        collision = next((name for source, destination, name in moves if destination.exists()), None)
        if collision:
            raise IntegrationError(f"Cannot re-enable Foundations: both active and parked copies of {collision} exist")
    else:
        official = {name for name in resource_dirs(root) if name.startswith("hmp-")}
        # The hmp-* namespace is reserved for Foundations. Park even a partial or
        # manually installed pack so disabling Foundations always yields vanilla
        # startup without deleting or modifying any resource files.
        managed.update(official)
        state["managed_resources"] = sorted(managed)
        moves = [(live / name, parked / name, name) for name in sorted(managed) if (live / name).exists()]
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
        if not enabled and managed:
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
    for field in ("resourceDependencies", "serverScripts", "clientScripts"):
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
                continue
            dependency = dep["name"]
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


def validate_resources(root: Path, foundations_enabled: bool, custom_enabled: bool) -> None:
    dirs = resource_dirs(root)
    manifests: dict[str, dict] = {}
    for name, path in dirs.items():
        if not RESOURCE_NAME.fullmatch(name):
            raise IntegrationError(f"Invalid resource directory name {name!r}")
        manifests[name] = load_manifest(path)
    state = read_state(root)
    managed = set(state.get("managed_resources", []))
    official = {name for name in dirs if name.startswith("hmp-")}
    custom = set(dirs) - official
    if custom and not custom_enabled:
        raise IntegrationError("Custom resources are installed but Enable custom resources is off; enable it or move them out of resources (they were not deleted)")
    if not foundations_enabled and official:
        raise IntegrationError("Foundations is disabled but official hmp-* resources remain installed. Disable only stops framework validation; to run vanilla, move the official resources yourself. No data or resources were deleted.")
    if foundations_enabled:
        if not official:
            raise IntegrationError("Foundations is enabled but no official hmp-* resources are installed; use AMP Update with automatic installation or install the official pack")
        versions = {str(manifests[name].get("version", "")) for name in official}
        if len(versions) != 1 or "" in versions:
            raise IntegrationError("Foundations resources have mixed or missing versions; install a complete official release as one unit")
        recorded = state.get("foundations_version")
        if recorded and versions != {recorded.lstrip("v")}:
            raise IntegrationError(f"Installed Foundations version {', '.join(sorted(versions))} does not match recorded version {recorded}")
        missing = FOUNDATION_RESOURCES - official
        if missing:
            raise IntegrationError(f"Foundations pack is incomplete; missing official resources: {', '.join(sorted(missing))}")
        for name in official:
            mafiahub = manifests[name].get("mafiahub", {})
            if not isinstance(mafiahub, dict):
                raise IntegrationError(f"Resource {name} has malformed mafiahub metadata")
            for dep in mafiahub.get("resourceDependencies", []):
                dependency = dep.get("name") if isinstance(dep, dict) else None
                wanted_version = str(dep.get("version", "")) if isinstance(dep, dict) else ""
                if dependency not in manifests:
                    raise IntegrationError(f"Resource {name} requires missing resource {dependency!r}; install the complete compatible pack")
                if wanted_version and str(manifests[dependency].get("version", "")) != wanted_version:
                    raise IntegrationError(f"Resource {name} requires {dependency} {wanted_version}, but {manifests[dependency].get('version')} is installed")
            for script in mafiahub.get("serverScripts", []):
                if not (dirs[name] / script).is_file():
                    raise IntegrationError(f"Resource {name} references missing server script {script}")
            for script in mafiahub.get("clientScripts", []):
                if not (dirs[name] / script).is_file():
                    raise IntegrationError(f"Resource {name} references missing client script {script}")
        if "hmp-mysql" not in official or "hmp-core" not in official:
            raise IntegrationError("Foundations is missing required hmp-mysql or hmp-core resources")
        validate_dependency_order(manifests)
        print(f"Foundations resource manifests, scripts and dependency versions verified ({next(iter(versions))}).")
    # The runtime loader resolves resourceDependencies and priority fields. Check declared dependencies for
    # every standalone resource too, while leaving actual startup ordering to that supported loader.
    for name in custom:
        for dep in manifests[name].get("mafiahub", {}).get("resourceDependencies", []):
            dependency = dep.get("name") if isinstance(dep, dict) else None
            if dependency not in manifests:
                raise IntegrationError(f"Custom resource {name} requires missing resource {dependency!r}")
            wanted = str(dep.get("version", "")) if isinstance(dep, dict) else ""
            if wanted and str(manifests[dependency].get("version", "")) != wanted:
                raise IntegrationError(f"Custom resource {name} requires {dependency} {wanted}; found {manifests[dependency].get('version')}")
    validate_dependency_order(manifests)
    if custom:
        print(f"Custom resource manifests and dependencies verified ({len(custom)} resource(s)); their directories are preserved by framework updates.")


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
    release = api_json(f"https://api.github.com/repos/{FOUNDATIONS_REPO}/releases/tags/{normalized}")
    if release.get("draft") or release.get("prerelease"):
        raise IntegrationError(f"Foundations release {normalized} is a draft or prerelease")
    assets = release.get("assets", [])
    candidates = [asset for asset in assets if str(asset.get("name", "")).lower().endswith(".zip") and "foundations" in str(asset.get("name", "")).lower() and "gamemode" not in str(asset.get("name", "")).lower()]
    if len(candidates) != 1:
        raise IntegrationError(f"Expected exactly one official Foundations pack ZIP in release {normalized}; found {len(candidates)}. No files changed.")
    return release, candidates[0]


def validate_foundations_compatibility(tag: str, server_version: str) -> str:
    if not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", server_version):
        raise IntegrationError("Set ArcaneMP host version to the server's exact major.minor[.patch] version before enabling Foundations")
    normalized = tag if tag.startswith("v") else "v" + tag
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
    return normalized


def extract_foundation_pack(archive: zipfile.ZipFile, stage: Path, expected_version: str) -> set[str]:
    infos = safe_zip_members(archive, MAX_FOUNDATIONS_ZIP)
    resource_roots: dict[str, str] = {}
    for info in infos:
        if info.is_dir():
            continue
        parts = PurePosixPath(info.filename).parts
        for index, part in enumerate(parts[:-1]):
            if part == "resources" and parts[index + 1].startswith("hmp-"):
                resource_roots[parts[index + 1]] = "/".join(parts[: index + 2])
                break
    missing = FOUNDATION_RESOURCES - set(resource_roots)
    if missing:
        raise IntegrationError(f"Official Foundations ZIP is incomplete; missing resources: {', '.join(sorted(missing))}")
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
    manifests = {name: load_manifest(stage / name) for name in resource_roots}
    versions = {str(manifest.get("version", "")) for manifest in manifests.values()}
    if versions != {expected_version.lstrip("v")}:
        raise IntegrationError(f"Release tag {expected_version} does not match resource versions: {', '.join(sorted(versions))}")
    for name, manifest in manifests.items():
        for dep in manifest.get("mafiahub", {}).get("resourceDependencies", []):
            dependency = dep.get("name") if isinstance(dep, dict) else None
            if dependency not in manifests:
                raise IntegrationError(f"Official pack resource {name} is missing dependency {dependency!r}")
            wanted = str(dep.get("version", "")) if isinstance(dep, dict) else ""
            if wanted and str(manifests[dependency].get("version", "")) != wanted:
                raise IntegrationError(f"Official pack resource {name} needs {dependency} {wanted}")
    validate_dependency_order(manifests)
    return set(resource_roots)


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
    installed = {name for name in resource_dirs(root) if name.startswith("hmp-")}
    if installed and not update:
        print("Foundations is already present; automatic installation did not replace it.")
        return
    if installed and update and state.get("foundations_version") == target_tag:
        print(f"Foundations {target_tag} is already installed.")
        return
    server_version = os.environ.get("HMP_AMP_SERVER_VERSION", "").strip()
    normalized_tag = validate_foundations_compatibility(tag, server_version)
    release, asset = foundations_release(tag)
    cfg = check_database()
    if installed:
        backup_before_update(root, cfg)
    temp = Path(tempfile.mkdtemp(prefix=".arcanemp-foundations-download-", dir=root))
    stage = Path(tempfile.mkdtemp(prefix=".arcanemp-foundations-stage-", dir=root))
    old = Path(tempfile.mkdtemp(prefix=".arcanemp-foundations-old-", dir=root))
    committed: list[str] = []
    try:
        archive_path = temp / "foundations.zip"
        download(asset["browser_download_url"], archive_path, MAX_FOUNDATIONS_ZIP)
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
            retained = backup_root / f"foundations-code-{__import__('datetime').datetime.now().strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
            os.replace(old, retained)
        state["managed_resources"] = sorted(names)
        state["foundations_version"] = target_tag
        state["foundations_release_url"] = release.get("html_url")
        state["compatible_server_version"] = server_version
        state["compatibility_foundations_version"] = normalized_tag
        if retained:
            history = state.get("foundations_code_backups", [])
            history.append({"version": previous_version, "path": str(retained.relative_to(root))})
            state["foundations_code_backups"] = history[-5:]
        write_state(root, state)
        print(f"Installed official Foundations {target_tag} ({len(names)} resources). Previous code retained at {retained or 'not applicable'}; custom resources were preserved.")
    except Exception:
        for name in committed:
            active = root / "resources" / name
            if active.exists():
                shutil.rmtree(active)
        for backup_dir in (old, retained if "retained" in locals() and retained else None):
            if backup_dir and backup_dir.exists():
                for backup in list(backup_dir.iterdir()):
                    os.replace(backup, root / "resources" / backup.name)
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
    sync_foundations_state(root, foundations_enabled)
    if foundations_enabled:
        has_pack = any(name.startswith("hmp-") for name in resource_dirs(root))
        version = os.environ.get("HMP_AMP_FOUNDATIONS_VERSION", "v0.12.0").strip()
        if not has_pack and flag("HMP_AMP_AUTO_INSTALL_FOUNDATIONS"):
            install_foundations(root, version, update=False)
        elif has_pack and flag("HMP_AMP_AUTO_UPDATE_FOUNDATIONS"):
            install_foundations(root, version, update=True)
        if has_pack:
            installed_versions = {str(load_manifest(path).get("version", "")) for name, path in resource_dirs(root).items() if name.startswith("hmp-")}
            if len(installed_versions) != 1 or "" in installed_versions:
                raise IntegrationError("Foundations resources have mixed or missing versions")
            installed_version = next(iter(installed_versions))
            server_version = os.environ.get("HMP_AMP_SERVER_VERSION", "").strip()
            validated_tag = validate_foundations_compatibility(installed_version, server_version)
            state = read_state(root)
            state["compatible_server_version"] = server_version
            state["compatibility_foundations_version"] = validated_tag
            write_state(root, state)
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
        state = read_state(root)
        versions = {str(load_manifest(path).get("version", "")) for name, path in resource_dirs(root).items() if name.startswith("hmp-")}
        if len(versions) != 1 or "" in versions:
            raise IntegrationError("Foundations resources have mixed or missing versions")
        if state.get("compatible_server_version") != os.environ.get("HMP_AMP_SERVER_VERSION", "").strip() or state.get("compatibility_foundations_version") != "v" + next(iter(versions)):
            raise IntegrationError("ArcaneMP/Foundations compatibility has not been verified for this host version. Run AMP Update to validate the official version matrix.")
        check_database()
    update_server_config(root)
    os.chdir(root)
    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = str(root) + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    os.execve(str(binary), [str(binary)], env)


def main() -> int:
    parser = argparse.ArgumentParser(description="ArcaneMP AMP Generic Module helper")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in ("reconcile", "run", "rollback"):
        sub = subparsers.add_parser(name)
        sub.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    try:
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
