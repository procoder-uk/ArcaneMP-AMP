#!/usr/bin/env python3
"""AMP adapter for the manually supplied ArcaneMP Linux runtime."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import ipaddress
import json
import os
from urllib.parse import urlparse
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
import uuid
import zipfile
from pathlib import Path, PurePosixPath

FOUNDATIONS_REPO = "arcane-mp/foundations"
ACADEMY_REPO = "Reissmc/Eternal-Academy-RP"
ACADEMY_ARCHIVE_LIMIT = 200 * 1024 * 1024
STATE_FILE = ".arcanemp-amp-state.json"
UPDATE_LOCK_FILE = ".arcanemp-update.lock"
UPDATE_JOURNAL_FILE = ".arcanemp-update-journal.json"
CUSTOM_RESOURCE_JOURNAL_FILE = ".arcanemp-custom-resource-journal.json"
MAX_SERVER_ZIP = 500 * 1024 * 1024
MAX_FOUNDATIONS_ZIP = 500 * 1024 * 1024
MAX_CUSTOM_RESOURCE_ZIP = 100 * 1024 * 1024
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


def academy_catalog() -> dict:
    path = Path(__file__).with_name("academy-resources.json")
    try:
        catalog = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IntegrationError(f"Could not read the pinned Academy resource catalog: {exc}") from exc
    if catalog.get("sourceRepository") != ACADEMY_REPO or not re.fullmatch(r"[0-9a-f]{40}", str(catalog.get("sourceCommit", ""))):
        raise IntegrationError("The pinned Academy catalog has an invalid repository or immutable source commit")
    resources = catalog.get("resources")
    names = [item.get("name") for item in resources if isinstance(item, dict)] if isinstance(resources, list) else []
    if len(names) != 30 or len(names) != len(set(names)) or any(not re.fullmatch(r"academy-[a-z0-9-]+", str(name)) for name in names):
        raise IntegrationError("The Academy catalog must describe the 30 audited modular academy-* resources")
    if set(catalog.get("legacyResources", [])) & set(names):
        raise IntegrationError("The Academy catalog mixes legacy monolithic resources with modular resources")
    return catalog


def academy_resource_map() -> dict[str, dict]:
    return {item["name"]: item for item in academy_catalog()["resources"]}


def academy_env_name(resource: str, suffix: str = "ENABLED") -> str:
    return f"HMP_AMP_ACADEMY_{resource.upper().replace('-', '_')}_{suffix}"


def academy_enabled() -> bool:
    return flag("HMP_AMP_ENABLE_ACADEMY")


def requested_academy_resources() -> set[str]:
    catalog = academy_resource_map()
    selected = {name for name in catalog if flag(academy_env_name(name))}
    if not selected:
        raise IntegrationError("Academy is enabled but no Academy resources are selected")
    blocked = sorted(name for name in selected if catalog[name].get("blocked"))
    if blocked:
        reasons = "; ".join(f"{name}: {catalog[name].get('description', 'blocked by upstream audit')}" for name in blocked)
        raise IntegrationError("Unsafe upstream Academy resource selection refused: " + reasons)
    for name in sorted(selected):
        missing = sorted(set(catalog[name].get("inferredDependencies", [])) - selected)
        unavailable = sorted(set(catalog[name].get("inferredDependencies", [])) - set(catalog))
        if unavailable:
            raise IntegrationError(f"{name} references unavailable upstream dependencies: {', '.join(unavailable)}; install a reviewed custom implementation or disable {name}")
        if missing:
            raise IntegrationError(f"{name} depends on disabled Academy resources: {', '.join(missing)}; enable them or disable {name}. Dependencies are statically inferred, not declared upstream.")
    # The pinned Academy package manifests do not declare resourceDependencies.
    # Their static source references contain event/callback cycles (notably
    # actions <-> characters). Treat the catalog's inferred references as
    # co-selection requirements, never as a loader ordering graph. Real hard
    # dependency ordering remains validated from each package.json below.
    return selected


def academy_replacement_sources(root: Path, selected: set[str]) -> dict[str, Path]:
    sources = {}
    catalog = academy_resource_map()
    for name in sorted(catalog):
        raw = os.environ.get(academy_env_name(name, "REPLACEMENT"), "").strip()
        if not raw:
            continue
        if name not in selected:
            raise IntegrationError(f"{name}: replacement path is set while the module is disabled; enable it or clear the path")
        relative = Path(raw)
        if relative.is_absolute() or any(part in {".", ".."} for part in relative.parts) or any(part in {"resources", "academy-disabled"} for part in relative.parts):
            raise IntegrationError(f"{name}: replacement path must be a safe instance-relative directory outside resource discovery")
        candidate = root / relative
        cursor = root
        for part in relative.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                raise IntegrationError(f"{name}: replacement path contains a symlink")
        resolved = candidate.resolve(strict=True)
        if root.resolve() not in resolved.parents or not resolved.is_dir():
            raise IntegrationError(f"{name}: replacement directory must remain inside this AMP instance")
        manifest = load_manifest(resolved)
        if any(item.is_symlink() for item in resolved.rglob("*")):
            raise IntegrationError(f"{name}: replacement directory contains a symlink")
        validate_manifest_runtime_files(name, resolved, manifest)
        metadata = manifest.get("mafiahub", {})
        if not metadata.get("exports"):
            raise IntegrationError(f"{name}: custom replacement must declare mafiahub.exports; matching name alone does not prove compatibility")
        declared_dependencies = {item.get("name") for item in metadata.get("resourceDependencies", []) if isinstance(item, dict)}
        required = set(catalog[name].get("inferredDependencies", [])) & set(catalog)
        if not required <= declared_dependencies:
            raise IntegrationError(f"{name}: replacement manifest must declare inferred dependencies: {', '.join(sorted(required - declared_dependencies))}; behavioral compatibility remains owner-verified")
        sources[name] = resolved
    return sources


def validate_framework_selection() -> str:
    selected = os.environ.get("HMP_AMP_FRAMEWORK_SELECTION", "vanilla").strip().lower()
    if selected not in {"vanilla", "foundations", "academy", "custom", "mixture"}:
        raise IntegrationError("Framework selection must be Vanilla, HMP Foundations, Eternal Academy RP, Custom Resources, or Mixture (Experimental)")
    if selected == "mixture":
        raise IntegrationError("Mixture mode is experimental and blocked: no cross-framework resource combination has passed dependency, client-asset, API, and live compatibility review")
    hmp, academy = foundations_enabled(), academy_enabled()
    if hmp and academy:
        raise IntegrationError("HMP Foundations and Eternal Academy RP cannot be active at the same time; no resources were changed")
    if hmp and selected != "foundations":
        raise IntegrationError("Enable Foundations is on but the new framework selector is not HMP Foundations. For an existing installation, select HMP Foundations before Update; no files or data were changed.")
    if academy and selected != "academy":
        raise IntegrationError("Enable Eternal Academy RP is on but the framework selector is not Eternal Academy RP; no resources were changed")
    if academy and not flag("HMP_AMP_ACADEMY_SOURCE_AUTHORIZED"):
        raise IntegrationError("Academy installation is blocked until you confirm separate authorization for its unlicensed upstream source")
    if selected == "custom" and not flag("HMP_AMP_ENABLE_CUSTOM_RESOURCES", True):
        raise IntegrationError("Custom Resources is selected but Enable standalone custom resources is off")
    return selected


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
        "HMP_AMP_FRAMEWORK_SELECTION", "HMP_AMP_ENABLE_ACADEMY", "HMP_AMP_ACADEMY_SOURCE_AUTHORIZED",
        "HMP_AMP_ACADEMY_VERSION", "HMP_AMP_APPLY_SERVER_SETTINGS", "HMP_AMP_SERVER_HOST", "HMP_AMP_MAX_PLAYERS",
        "HMP_AMP_SERVER_TOKEN", "HMP_AMP_PACKAGE_SECRET", "HMP_AMP_JOIN_PASSWORD",
        "HMP_AMP_FOUNDATIONS_MODE", "HMP_AMP_FOUNDATIONS_VERSION", "HMP_AMP_ENABLE_CUSTOM_RESOURCES",
        "HMP_AMP_ENABLE_DATABASE_FOR_CUSTOM_RESOURCES", "HMP_AMP_CUSTOM_RESOURCE_CODE_REVIEWED",
        "HMP_AMP_IMPORT_ARCHIVE", "HMP_AMP_IMPORT_ARCHIVE_SHA256", "HMP_AMP_BACKUP_DATABASE", "HMP_AMP_SERVER_PORT",
    }
    for name in foundation_resource_map():
        safe.add(selection_env_name(name))
        safe.add(selection_env_name(name, "REPLACEMENT"))
    for name in gamemode_resource_map():
        safe.add(gamemode_env_name(name))
    for name in academy_resource_map():
        safe.add(academy_env_name(name))
        safe.add(academy_env_name(name, "REPLACEMENT"))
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
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise IntegrationError(f"{name} must be a boolean value (0/1, true/false, yes/no, or on/off); AMP supplied {value!r}")


def amp_setting_field_map() -> dict[str, str]:
    """Map helper environment keys back to their AMP custom setting names."""
    fields = {
        "HMP_AMP_ENABLE_FOUNDATIONS": "EnableFoundations",
        "HMP_AMP_FRAMEWORK_SELECTION": "FrameworkSelection",
        "HMP_AMP_ENABLE_ACADEMY": "EnableAcademy",
        "HMP_AMP_ACADEMY_SOURCE_AUTHORIZED": "AcademySourceAuthorized",
        "HMP_AMP_ACADEMY_VERSION": "AcademyVersion",
        "HMP_AMP_APPLY_SERVER_SETTINGS": "ApplyServerSettings",
        "HMP_AMP_SERVER_HOST": "ServerHost",
        "HMP_AMP_MAX_PLAYERS": "MaxPlayers",
        "HMP_AMP_SERVER_TOKEN": "ServerToken",
        "HMP_AMP_PACKAGE_SECRET": "PackageSecret",
        "HMP_AMP_JOIN_PASSWORD": "JoinPassword",
        "HMP_AMP_AUTO_INSTALL_FOUNDATIONS": "AutoInstallFoundations",
        "HMP_AMP_AUTO_UPDATE_FOUNDATIONS": "AutoUpdateFoundations",

        "HMP_AMP_FOUNDATIONS_MODE": "FoundationsMode",
        "HMP_AMP_FOUNDATIONS_VERSION": "FoundationsVersion",
        "HMP_AMP_ENABLE_CUSTOM_RESOURCES": "EnableCustomResources",
        "HMP_AMP_ENABLE_DATABASE_FOR_CUSTOM_RESOURCES": "EnableDatabaseForCustomResources",
        "HMP_AMP_CUSTOM_RESOURCE_CODE_REVIEWED": "ReviewCustomResourceCode",
        "HMP_AMP_IMPORT_ARCHIVE": "ImportArchivePath",
        "HMP_AMP_IMPORT_ARCHIVE_SHA256": "ImportArchiveSHA256",
        "HMP_AMP_BACKUP_DATABASE": "BackupDatabaseBeforeUpdates",
        "HMP_AMP_SERVER_PORT": "ServerPort",
        "HMP_MYSQL_HOST": "DatabaseHost",
        "HMP_MYSQL_PORT": "DatabasePort",
        "HMP_MYSQL_DATABASE": "DatabaseName",
        "HMP_MYSQL_USER": "DatabaseUsername",
        "HMP_MYSQL_PASSWORD": "DatabasePassword",
        "HMP_ADMIN_BOOTSTRAP_SECRET": "AdminBootstrapSecret",
    }
    for name in foundation_resource_map():
        field_slug = name.replace("-", "_")
        fields[selection_env_name(name)] = f"Resource_{field_slug}_Enabled"
        fields[selection_env_name(name, "REPLACEMENT")] = f"Resource_{field_slug}_Replacement"
    for name in gamemode_resource_map():
        fields[gamemode_env_name(name)] = f"Gamemode_{name.replace('-', '_')}_Enabled"
    for name in academy_resource_map():
        fields[academy_env_name(name)] = f"AcademyResource_{name.replace('-', '_')}_Enabled"
        fields[academy_env_name(name, "REPLACEMENT")] = f"AcademyResource_{name.replace('-', '_')}_Replacement"
    return fields


AMP_PLACEHOLDER = re.compile(r"\{\{\s*\$?[A-Za-z][A-Za-z0-9_]*\s*\}\}")


def validate_amp_substitutions(action: str | None = None, setting_pairs: list[str] | None = None) -> None:
    """Fail closed when AMP passes a custom setting template literally."""
    fields = amp_setting_field_map()
    if action is not None:
        if AMP_PLACEHOLDER.search(action) or action == "$UpdateAction":
            raise IntegrationError("AMP did not substitute UpdateAction. Custom AppSettings use {{UpdateAction}} (without $); {{$Name}} is only for AMP built-in settings.")
    for pair in setting_pairs or []:
        name, separator, value = pair.partition("=")
        expected = fields.get(name)
        if separator and expected and (value.strip() in {"{{" + expected + "}}", "{{$" + expected + "}}"} or value == f"${expected}"):
            raise IntegrationError(f"AMP did not substitute custom setting {expected}. Use {{{{{expected}}}}} without $ in the Generic Module template.")
    boolean_keys = {
        "HMP_AMP_ENABLE_FOUNDATIONS", "HMP_AMP_AUTO_INSTALL_FOUNDATIONS", "HMP_AMP_AUTO_UPDATE_FOUNDATIONS",
        "HMP_AMP_ENABLE_ACADEMY", "HMP_AMP_ACADEMY_SOURCE_AUTHORIZED", "HMP_AMP_APPLY_SERVER_SETTINGS",
        "HMP_AMP_ENABLE_CUSTOM_RESOURCES", "HMP_AMP_ENABLE_DATABASE_FOR_CUSTOM_RESOURCES", "HMP_AMP_BACKUP_DATABASE", "HMP_AMP_CUSTOM_RESOURCE_CODE_REVIEWED",
    }
    boolean_keys.update(selection_env_name(name) for name in foundation_resource_map())
    boolean_keys.update(gamemode_env_name(name) for name in gamemode_resource_map())
    boolean_keys.update(academy_env_name(name) for name in academy_resource_map())
    for name, value in os.environ.items():
        expected = fields.get(name)
        if not expected or not name.startswith(("HMP_AMP_", "HMP_MYSQL_", "HMP_ADMIN_")):
            continue
        if value.strip() in {"{{" + expected + "}}", "{{$" + expected + "}}"} or value == f"${expected}":
            raise IntegrationError(f"AMP did not substitute custom setting {expected}. Use {{{{{expected}}}}} without $ in App.EnvironmentVariables and UpdateSourceArgs.")
        if name in boolean_keys and value.strip().lower() not in {"1", "true", "yes", "on", "0", "false", "no", "off"}:
            raise IntegrationError(f"AMP supplied invalid boolean for {expected}: {value!r}; choose a supported true/false value")


def state_path(root: Path) -> Path:
    return root / STATE_FILE


def atomic_json(path: Path, value: dict, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def process_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


@contextmanager
def operation_lock(root: Path):
    """Serialize the server lifetime and all mutating update operations per instance."""
    root.mkdir(parents=True, exist_ok=True)
    path = root / UPDATE_LOCK_FILE
    token = uuid.uuid4().hex
    payload = {"pid": os.getpid(), "host": socket.gethostname(), "token": token, "started": int(time.time())}
    def create_lock_exclusively() -> None:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(payload, stream)
                stream.flush()
                os.fsync(stream.fileno())
        except Exception:
            # Leave no malformed lock if this process failed before writing it.
            try:
                path.unlink()
            except OSError:
                pass
            raise

    try:
        try:
            # Exclusive creation works on supported Linux filesystems without
            # depending on hard-link support. A racing process that sees the
            # short write window rejects the incomplete lock safely.
            create_lock_exclusively()
        except FileExistsError as exc:
            try:
                existing = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(existing, dict) or not isinstance(existing.get("pid"), int) or not isinstance(existing.get("token"), str):
                    raise ValueError("malformed lock")
                stale = existing.get("host") == socket.gethostname() and not process_is_alive(existing["pid"])
            except (OSError, ValueError, json.JSONDecodeError):
                stale = False
                existing = {}
            if not stale:
                reason = f"PID {existing['pid']}" if isinstance(existing.get("pid"), int) else "another or unknown process"
                raise IntegrationError(f"Another ArcaneMP start/update operation is active ({reason}); malformed locks must be inspected manually") from exc
            try:
                latest = json.loads(path.read_text(encoding="utf-8"))
                if latest.get("token") != existing["token"]:
                    raise IntegrationError("Instance lock changed while stale-lock recovery was in progress; retry after the active operation finishes") from exc
                path.unlink()
                create_lock_exclusively()
            except (OSError, FileExistsError) as stale_exc:
                raise IntegrationError("Could not safely reclaim a stale instance lock; inspect it and confirm no server/update process is active") from stale_exc
    except FileExistsError as exc:
        raise IntegrationError("Another ArcaneMP start/update operation created the instance lock; retry after it finishes") from exc
    try:
        yield
    finally:
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
            if current.get("token") == token:
                path.unlink(missing_ok=True)
        except (OSError, json.JSONDecodeError):
            pass


def require_server_stopped(root: Path) -> None:
    binary = root / "ArcaneMPServer"
    if not Path("/proc").is_dir():
        return
    target = str(binary.resolve(strict=False))
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            executable = os.readlink(entry / "exe").removesuffix(" (deleted)")
            if executable == target:
                raise IntegrationError(f"ArcaneMP is still running as PID {entry.name}; stop the AMP instance before installing or rolling back server/framework files")
        except (FileNotFoundError, PermissionError, ProcessLookupError, OSError):
            continue


def update_journal_path(root: Path) -> Path:
    return root / UPDATE_JOURNAL_FILE


def recover_interrupted_update(root: Path) -> None:
    """Restore a runtime transaction interrupted before its committed marker."""
    path = update_journal_path(root)
    if not path.exists():
        return
    try:
        journal = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IntegrationError(f"Update recovery journal is unreadable: {exc}; no automated cleanup was attempted") from exc
    if not isinstance(journal, dict):
        raise IntegrationError("Update recovery journal must contain a JSON object; no automated cleanup was attempted")
    if journal.get("kind") == "academy":
        if journal.get("phase") == "committed":
            path.unlink(missing_ok=True)
            print("Recovered completed Academy update transaction marker.")
            return
        relative = Path(str(journal.get("snapshot", "")))
        candidate = root / relative
        snapshot = candidate.resolve(strict=True)
        if relative.is_absolute() or ".." in relative.parts or candidate.is_symlink() or root.resolve() not in snapshot.parents:
            raise IntegrationError("Interrupted Academy update has a missing or unsafe rollback snapshot; no automatic deletion was attempted")
        restore_academy_snapshot(root, snapshot, preserve_from=snapshot)
        path.unlink(missing_ok=True)
        print("Recovered interrupted Academy update from its per-instance resource-code snapshot; data/configuration files were preserved.")
        return
    if journal.get("kind") == "foundations":
        if journal.get("phase") == "committed":
            path.unlink(missing_ok=True)
            print("Recovered completed Foundations update transaction marker.")
            return
        relative = Path(str(journal.get("backup", "")))
        candidate = root / relative
        backup = candidate.resolve()
        if relative.is_absolute() or ".." in relative.parts or candidate.is_symlink() or root.resolve() not in backup.parents or not backup.is_dir():
            raise IntegrationError("Foundations update was interrupted, but its rollback directory is missing or unsafe")
        entries = journal.get("entries", [])
        if not isinstance(entries, list) or not isinstance(journal.get("state_before", {}), dict):
            raise IntegrationError("Foundations recovery journal has invalid transaction data")
        for location in (root / "resources", root / "foundations-disabled"):
            if location.is_symlink():
                raise IntegrationError(f"Refusing recovery through a symlinked resource directory: {location}")
        for entry in reversed(entries):
            if not isinstance(entry, dict):
                raise IntegrationError("Foundations recovery journal contains an invalid resource entry")
            name, location = entry.get("name"), entry.get("location")
            if not isinstance(name, str) or name not in FOUNDATION_RESOURCES or location not in {"resources", "foundations-disabled"} or not isinstance(entry.get("had_old"), bool):
                raise IntegrationError("Foundations recovery journal contains an invalid resource path")
            destination = root / location / name
            saved = backup / name
            if entry.get("had_old") and not saved.exists() and not destination.exists():
                raise IntegrationError(f"Foundations rollback copy for {name} is missing and the original resource is absent")
            if not entry.get("had_old") and saved.exists():
                raise IntegrationError(f"Foundations recovery journal has unexpected backup content for {name}")
            if destination.is_symlink():
                raise IntegrationError(f"Refusing to replace symlink during Foundations recovery: {destination}")
            if destination.exists():
                if entry.get("had_old") and not saved.exists():
                    # The transaction journal is written before renames. An

                    # entry not reached before interruption still has its old
                    # code in place and must be left untouched.
                    continue
                shutil.rmtree(destination)
            if entry.get("had_old"):
                if not saved.is_dir() or saved.is_symlink():
                    raise IntegrationError(f"Foundations rollback copy for {name} is missing")
                temporary = destination.with_name(f".{name}.recovery-{uuid.uuid4().hex}")
                shutil.copytree(saved, temporary)
                os.replace(temporary, destination)
            elif saved.exists():
                raise IntegrationError(f"Foundations recovery journal has unexpected backup content for {name}")
        created_configs = journal.get("created_configs", [])
        if not isinstance(created_configs, list):
            raise IntegrationError("Foundations recovery journal contains an invalid configuration list")
        if (root / "data").is_symlink():
            raise IntegrationError("Refusing recovery through a symlinked instance data directory")
        for name in created_configs:
            if isinstance(name, str) and re.fullmatch(r"hmp-[a-z0-9-]+\.json", name):
                (root / "data" / name).unlink(missing_ok=True)
        write_state(root, journal.get("state_before", {}))
        path.unlink(missing_ok=True)
        shutil.rmtree(backup, ignore_errors=True)
        print("Recovered interrupted Foundations update; previous resources, selection state, and configs were restored.")
        return
    if journal.get("kind") != "arcane-runtime":
        raise IntegrationError(f"Unsupported interrupted transaction kind {journal.get('kind')!r}; preserve the journal and instance files for recovery")
    if journal.get("phase") == "committed":
        path.unlink(missing_ok=True)
        print("Recovered completed ArcaneMP runtime update transaction marker.")
        return
    relative = Path(str(journal.get("backup", "")))
    candidate = root / relative
    backup = candidate.resolve()
    if relative.is_absolute() or ".." in relative.parts or candidate.is_symlink() or root.resolve() not in backup.parents or not backup.is_dir():
        raise IntegrationError("ArcaneMP runtime update was interrupted, but its rollback directory is missing or unsafe")
    new_names = journal.get("new_files", [])
    old_names = journal.get("old_files", [])
    if not isinstance(new_names, list) or not isinstance(old_names, list) or not isinstance(journal.get("state_before", {}), dict) or any(not isinstance(name, str) or name not in SERVER_FILES and not re.fullmatch(r"libnode\.so\.\d+(?:\.\d+)*", name) for name in new_names + old_names):
        raise IntegrationError("ArcaneMP runtime update journal contains invalid file names")
    for name in new_names:
        (root / name).unlink(missing_ok=True)
    for name in old_names:
        source = backup / name
        if not source.is_file() or source.is_symlink():
            raise IntegrationError(f"ArcaneMP runtime rollback file {name} is missing")
        temporary = root / f".{name}.recovery-{uuid.uuid4().hex}"
        shutil.copy2(source, temporary)
        os.replace(temporary, root / name)
    write_state(root, journal.get("state_before", {}))
    path.unlink(missing_ok=True)
    print("Recovered interrupted ArcaneMP runtime update by restoring its previous executable and libraries.")


def check_disk_space(root: Path, required_bytes: int, purpose: str) -> None:
    free = shutil.disk_usage(root).free
    if required_bytes < 0 or free < required_bytes:
        raise IntegrationError(f"Insufficient free disk space for {purpose}: need about {max(required_bytes, 0) // (1024 * 1024)} MiB, have {free // (1024 * 1024)} MiB")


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
    for name in ("uploads", "resources", "data", "logs", "backups", "configuration", "resource-manager", "uploads/resources", "custom-resources-disabled"):
        directory = root / name
        if directory.is_symlink():
            raise IntegrationError(f"Refusing to use a symlinked instance directory: {directory}")
        directory.mkdir(exist_ok=True)
        if not directory.is_dir():
            raise IntegrationError(f"Instance path is not a directory: {directory}")
    safe_create_text(root / "HOW-TO-INSTALL.txt", INSTALL_INSTRUCTIONS)
    safe_create_text(root / "uploads" / "resources" / "README.txt", UPLOADED_RESOURCE_INSTRUCTIONS)
    manager = root / "resource-manager"
    safe_create_text(manager / "README.txt", RESOURCE_MANAGER_INSTRUCTIONS)
    safe_create_json(manager / "registry.json", {"schemaVersion": 1, "resources": []})
    safe_create_json(manager / "status.json", {"schemaVersion": 1, "lastChecked": None, "sources": [], "resources": []})
    safe_create_text(manager / "STATUS.md", "# ArcaneMP Resource Status\n\nNo status checks have been run. In AMP, select `Check versions and compatibility`, save, then run **Status → Update**.\n")


INSTALL_INSTRUCTIONS = """ArcaneMP Linux runtime installation

1. Open https://arcane.mp/ and use its official Join the Discord link.
2. Open the Releases channel and download the official compatible release ZIP.
3. Extract it locally. For Linux, make a ZIP containing the server-linux/ directory and its files (server-linux.zip). Do not include client/.
4. Upload the ZIP using this AMP instance's File Manager to uploads/.
5. In AMP configuration, set Uploaded ArcaneMP Linux ZIP path to uploads/server-linux.zip (or the full release ZIP path).
6. Save settings. Set Update operation to Install / Update ArcaneMP from uploaded ZIP.
7. Run Status > Update and inspect the console output. Then start the server.

The helper extracts only the Linux server executable and its required runtime library. It never executes an archive. No proprietary binaries are included with this template.
"""
UPLOADED_RESOURCE_INSTRUCTIONS = """Uploaded ArcaneMP resources

Place an archive under uploads/resources/. Register its exact relative archive path and resource name in ../resource-manager/registry.json, with sourceType=uploaded, approved=true, and enabled=true. The archive must contain a MafiaHub package.json for that resource at its root or under resources/<resource-name>/. Only that selected resource directory is staged. Scripts are executable code and require operator review before approved=true.

Use AMP Status > Update with the Custom resource registry action. The helper will not overwrite an unmanaged resource directory. No build or install scripts are executed. Disable/enable and code rollback are non-destructive; permanent deletion is manual and not performed by this helper.
"""
RESOURCE_MANAGER_INSTRUCTIONS = """Per-instance resource registry

Edit registry.json with AMP File Manager. Schema: {\"schemaVersion\":1,\"resources\":[{\"id\":\"resource-id\",\"displayName\":\"Resource\",\"sourceType\":\"uploaded\",\"archivePath\":\"uploads/resources/resource.zip\",\"resourceName\":\"safe-name\",\"enabled\":true,\"approved\":false,\"requiredFramework\":\"vanilla\",\"dependencies\":[],\"conflicts\":[],\"autoUpdate\":false}]}. Only uploaded archives are currently installable. GitHub repository URLs are recorded for review but remote custom-resource installation is not enabled. Never approve code you have not reviewed.
"""


def safe_create_text(path: Path, content: str) -> None:
    if path.is_symlink():
        raise IntegrationError(f"Managed helper file must not be a symlink: {path}")
    if not path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)


def safe_create_json(path: Path, content: dict) -> None:
    safe_create_text(path, json.dumps(content, indent=2) + "\n")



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
        if "\x00" in raw or "\\" in raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
            raise IntegrationError(f"Unsafe ZIP path: {raw!r}")
        raw_parts = raw.split("/")
        if info.is_dir() and raw_parts[-1] == "":
            raw_parts.pop()
        if not raw_parts or any(part in ("", "..", ".") for part in raw_parts):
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
    selected_root: str | None = None
    for info in infos:
        if info.is_dir():
            continue
        parts = PurePosixPath(info.filename).parts
        mode = info.external_attr >> 16
        executable = bool(mode & 0o111)
        linux_index = next((index for index, part in enumerate(parts[:-1]) if part == "server-linux"), None)
        if linux_index is not None and linux_index == len(parts) - 2:
            prefix = "/".join(parts[:linux_index])
            if selected_root is None:
                selected_root = prefix
            elif prefix != selected_root:
                raise IntegrationError("The full ArcaneMP ZIP contains ambiguous server-linux runtime roots")
            name = parts[-1]
        elif len(parts) == 1:
            name = parts[0]
        elif len(parts) == 2 and parts[0] == "server-linux":
            name = parts[1]
        elif "client" in parts or "server" in parts:
            # A complete publisher archive contains client assets and the
            # Windows server tree alongside server-linux. They are deliberately
            # ignored on this Linux-only Generic Module template.
            continue
        elif len(parts) == 1:
            name = parts[0]
        else:
            if executable:
                raise IntegrationError(f"Unexpected executable path in ArcaneMP runtime ZIP: {info.filename!r}")
            continue
        if name in SERVER_FILES or re.fullmatch(r"libnode\.so(?:\.\d+)+", name):
            if name in found:
                raise IntegrationError(f"The ZIP contains duplicate runtime file {name}")
            found[name] = info
        elif executable or re.fullmatch(r".*\.(?:so(?:\.\d+)*|dll|exe|bin)", name, re.IGNORECASE):
            raise IntegrationError(f"Unexpected executable or runtime library in ArcaneMP ZIP: {info.filename!r}")
    libraries = [name for name in found if name.startswith("libnode.so.")]
    if set(found) != SERVER_FILES | set(libraries) or len(libraries) != 1:
        raise IntegrationError("Expected exactly ArcaneMPServer, crashpad_handler, and one versioned libnode.so library under the prepared Linux ZIP or the full release's server-linux/ directory")
    for name, info in found.items():
        if info.file_size <= 0:
            raise IntegrationError(f"Runtime file is empty: {name}")
    return found


def install_server_archive(root: Path, archive_path: Path) -> None:
    root = root.resolve(strict=True)
    if not archive_path.is_file() or archive_path.is_symlink():
        raise IntegrationError(f"Manual server archive is missing or is a symlink: {archive_path}")
    try:
        archive_path.resolve(strict=True).relative_to(root)
    except ValueError as exc:
        raise IntegrationError("Manual server archive must be inside this AMP instance directory") from exc
    if archive_path.stat().st_size > MAX_SERVER_ZIP:
        raise IntegrationError("Manual server archive exceeds the 500 MiB limit")
    hasher = hashlib.sha256()
    with archive_path.open("rb") as archive_stream:
        for block in iter(lambda: archive_stream.read(1024 * 1024), b""):
            hasher.update(block)
    digest = hasher.hexdigest()
    expected_digest = os.environ.get("HMP_AMP_IMPORT_ARCHIVE_SHA256", "").strip().lower()
    if expected_digest and not re.fullmatch(r"[0-9a-f]{64}", expected_digest):
        raise IntegrationError("Uploaded ArcaneMP ZIP SHA-256 must be 64 hexadecimal characters")
    if expected_digest and digest != expected_digest:
        raise IntegrationError(f"Uploaded ArcaneMP ZIP SHA-256 mismatch (expected {expected_digest}, received {digest}); no runtime files were changed")
    if not expected_digest:
        print("No official ArcaneMP ZIP checksum was supplied; archive integrity checks passed, but publisher authenticity could not be independently verified.")
    state = read_state(root)
    previous_archive_digest = state.get("server_archive_sha256")
    if state.get("server_archive_sha256") == digest and (root / "ArcaneMPServer").exists():
        try:
            detected = detect_arcane_runtime(root)
            print(f"ArcaneMP archive already installed and runtime files validate ({', '.join(detected['runtime_version_candidates'])}; Node.js {detected['node_version']}); no files changed.")
            return
        except IntegrationError:
            print("Stored runtime checksum matches the uploaded ZIP but installed files fail validation; reinstalling from the uploaded archive.")
    prepare_directories(root)
    stage = Path(tempfile.mkdtemp(prefix=".arcanemp-server-stage-", dir=root))
    rollback: Path | None = None
    journal = update_journal_path(root)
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
        staged_info = detect_arcane_runtime(stage)
        staged_bytes = sum((stage / name).stat().st_size for name in members)
        old_names = [path.name for path in root.iterdir() if path.name in SERVER_FILES or re.fullmatch(r"libnode\.so\.\d+(?:\.\d+)*", path.name)]
        old_bytes = sum((root / name).stat().st_size for name in old_names if (root / name).is_file())
        if any((root / name).is_symlink() or not (root / name).is_file() for name in old_names):
            raise IntegrationError("An existing ArcaneMP runtime path is not a regular file; resolve it before updating")
        needed = staged_bytes + old_bytes + 16 * 1024 * 1024
        if shutil.disk_usage(root).free < needed:
            raise IntegrationError(f"Insufficient free space for a staged runtime install and rollback copy: need about {needed // (1024 * 1024)} MiB")
        backups = root / "backups" / "arcanemp-runtime"
        backups.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name != "nt":
            backups.chmod(0o700)
        rollback = backups / f"runtime-{time.time_ns()}-{digest[:12]}"
        rollback.mkdir(mode=0o700)
        for name in old_names:
            shutil.copy2(root / name, rollback / name)
        atomic_json(rollback / "runtime.json", {"archive_sha256": previous_archive_digest, "runtime_info": state.get("runtime_info"), "runtime_files": old_names, "state": state})
        transaction = {"kind": "arcane-runtime", "phase": "applying", "backup": str(rollback.relative_to(root)),
                       "new_files": sorted(members), "old_files": old_names, "state_before": state}
        atomic_json(journal, transaction)
        for name in old_names:
            (root / name).unlink()
        for name in members:
            os.replace(stage / name, root / name)
        state["server_archive_sha256"] = digest
        state["server_runtime_files"] = sorted(members)
        if old_names:
            state["server_runtime_history"] = (state.get("server_runtime_history", []) + [{
                "backup": str(rollback.relative_to(root)), "archive_sha256": previous_archive_digest,
                "runtime_info": state.get("runtime_info"), "runtime_files": old_names,
            }])[-5:]
        state.pop("runtime_info", None)
        state.pop("compatibility_runtime_sha256", None)
        write_state(root, state)
        transaction["phase"] = "committed"
        atomic_json(journal, transaction)
        journal.unlink(missing_ok=True)
        retained = f"; previous executable/libraries retained at {rollback.relative_to(root)}" if old_names else ""
        print(f"Installed ArcaneMP runtime candidate {staged_info.get('arcane_version') or ', '.join(staged_info['runtime_version_candidates'])}; embedded Node.js {staged_info['node_version']}{retained}")
    except Exception:
        if journal.exists():
            recover_interrupted_update(root)
        elif rollback and rollback.exists():
            shutil.rmtree(rollback, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def rollback_server_runtime(root: Path) -> None:
    state = read_state(root)
    history = list(state.get("server_runtime_history", []))
    if not history:
        raise IntegrationError("No previous ArcaneMP executable/library backup is available")
    entry = history[-1]
    backup = (root / str(entry.get("backup", ""))).resolve()
    if root.resolve() not in backup.parents or not backup.is_dir() or backup.is_symlink():
        raise IntegrationError("The retained ArcaneMP runtime rollback directory is missing or unsafe")
    try:
        metadata = json.loads((backup / "runtime.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IntegrationError(f"The ArcaneMP runtime rollback manifest is unreadable: {exc}") from exc
    old_names = metadata.get("runtime_files", [])
    if not old_names or any(name not in SERVER_FILES and not re.fullmatch(r"libnode\.so\.\d+(?:\.\d+)*", str(name)) for name in old_names):
        raise IntegrationError("The retained ArcaneMP runtime backup has no valid executable/library set")
    stage = Path(tempfile.mkdtemp(prefix=".arcanemp-runtime-rollback-stage-", dir=root))
    journal = update_journal_path(root)
    current_backup: Path | None = None
    try:
        for name in old_names:
            source = backup / name
            if not source.is_file() or source.is_symlink():
                raise IntegrationError(f"The retained ArcaneMP runtime backup is missing {name}")
            shutil.copy2(source, stage / name)
        detected = detect_arcane_runtime(stage)
        current_names = [path.name for path in root.iterdir() if path.name in SERVER_FILES or re.fullmatch(r"libnode\.so\.\d+(?:\.\d+)*", path.name)]
        current_backup = root / "backups" / "arcanemp-runtime" / f"rollback-{time.time_ns()}-{uuid.uuid4().hex[:8]}"
        current_backup.mkdir(parents=True, mode=0o700)
        for name in current_names:
            if (root / name).is_symlink() or not (root / name).is_file():
                raise IntegrationError(f"Cannot roll back while current runtime path {name} is not a regular file")
            shutil.copy2(root / name, current_backup / name)
        current_meta = {"archive_sha256": state.get("server_archive_sha256"), "runtime_info": state.get("runtime_info"), "runtime_files": current_names, "state": state}
        atomic_json(current_backup / "runtime.json", current_meta)
        transaction = {"kind": "arcane-runtime", "phase": "applying", "backup": str(current_backup.relative_to(root)),
                       "new_files": old_names, "old_files": current_names, "state_before": state}
        atomic_json(journal, transaction)
        for name in current_names:
            (root / name).unlink()

        for name in old_names:
            os.replace(stage / name, root / name)
        restored_state = metadata.get("state")
        if not isinstance(restored_state, dict):
            restored_state = dict(state)
            restored_state["server_archive_sha256"] = metadata.get("archive_sha256")
            restored_state["runtime_info"] = metadata.get("runtime_info")
        restored_history = list(state.get("server_runtime_history", []))[:-1]
        restored_history.append({"backup": str(current_backup.relative_to(root)), "archive_sha256": state.get("server_archive_sha256"), "runtime_info": state.get("runtime_info"), "runtime_files": current_names})
        restored_state["server_runtime_history"] = restored_history[-5:]
        write_state(root, restored_state)
        transaction["phase"] = "committed"
        atomic_json(journal, transaction)
        journal.unlink(missing_ok=True)
        print(f"Restored ArcaneMP runtime candidate {', '.join(detected['runtime_version_candidates'])}, embedded Node.js {detected['node_version']}; the replaced runtime was retained for another rollback.")
    except Exception:
        if journal.exists():
            recover_interrupted_update(root)
        elif current_backup and current_backup.exists():
            shutil.rmtree(current_backup, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def resolve_db_host(host: str) -> None:
    if not host or len(host) > 253 or any(ch.isspace() for ch in host) or any(ch in host for ch in ";/\\"):
        raise IntegrationError("Database hostname is empty or malformed")
    try:
        addresses = {ipaddress.ip_address(host.strip("[]"))}
    except ValueError:
        try:
            addresses = {ipaddress.ip_address(item[4][0]) for item in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
        except (OSError, ValueError) as exc:
            raise IntegrationError(f"Could not resolve database host {host!r}: {exc}") from exc
    if not addresses:
        raise IntegrationError("Database host did not resolve to an address")
    if any(not (address.is_private or address.is_loopback or address.is_link_local) for address in addresses):
        raise IntegrationError("Database host resolves to a public address; use a loopback or private network database endpoint")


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
        raise IntegrationError("Database port must be an integer from 1 to 65535") from exc
    if not 1 <= port <= 65535:
        raise IntegrationError("Database port must be an integer from 1 to 65535")
    values["port"] = str(port)
    for key in ("database", "user"):
        if not re.fullmatch(r"[A-Za-z0-9_$-]{1,64}", values[key]):
            raise IntegrationError(f"Database {key} contains unsupported characters")
    if not values["password"]:
        raise IntegrationError("Database use is enabled but the database password is empty")
    resolve_db_host(values["host"])
    return values


def check_database() -> dict[str, str]:
    cfg = validate_db_settings()
    mysql = shutil.which("mysql")
    if not mysql:
        raise IntegrationError("Database use is enabled, but the 'mysql' client is not installed; install mysql-client on the AMP host for authenticated connection validation")
    env = os.environ.copy()
    env["MYSQL_PWD"] = cfg["password"]
    command = [mysql, "--protocol=TCP", f"--host={cfg['host']}", f"--port={cfg['port']}", f"--user={cfg['user']}", f"--database={cfg['database']}", "--connect-timeout=5", "--batch", "--skip-column-names", "--execute=SELECT 1"]
    result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=10, check=False)
    if result.returncode or result.stdout.strip() != "1":
        message = (result.stderr or result.stdout).strip().splitlines()
        reason = message[-1] if message else f"mysql exited with code {result.returncode}"
        raise IntegrationError(f"Database authentication/connectivity check failed for {cfg['user']}@{cfg['host']}:{cfg['port']}/{cfg['database']}: {reason}")
    print(f"Database connection verified at {cfg['host']}:{cfg['port']}/{cfg['database']}.")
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


def sync_academy_state(root: Path, enabled: bool, selected: set[str] | None = None) -> None:
    """Park modular Academy resources without deleting source, config, or data."""
    known = set(academy_resource_map())
    selected = selected or set()
    state = read_state(root)
    managed = set(state.get("academy_managed_resources", [])) & known
    live, parked = root / "resources", root / "academy-disabled"
    if live.is_symlink() or parked.is_symlink():
        raise IntegrationError("Academy resource paths must not be symlinks")
    moves: list[tuple[Path, Path, str]] = []
    if enabled:
        for name in sorted(managed):
            active, inactive = live / name, parked / name
            if active.exists() and inactive.exists():
                raise IntegrationError(f"Cannot reconcile Academy: both active and parked copies of {name} exist")
            if name in selected and inactive.exists():
                moves.append((inactive, active, name))
            elif name not in selected and active.exists():
                moves.append((active, inactive, name))
        unowned = sorted(name for name in set(selected) - managed if (live / name).exists() or (parked / name).exists())
        if unowned:
            raise IntegrationError("Refusing to take ownership of untracked Academy directories: " + ", ".join(unowned) + "; use Install / Update Academy after backing up or moving them")
    else:
        for name in sorted(managed):
            source, destination = live / name, parked / name
            if source.exists() and destination.exists():
                raise IntegrationError(f"Cannot disable Academy: both active and parked copies of {name} exist")
            if source.exists():
                moves.append((source, destination, name))
    if moves:
        (parked if not enabled else live).mkdir(exist_ok=True)
    moved = []
    try:
        for source, destination, _name in moves:
            os.replace(source, destination)
            moved.append((source, destination))
        if enabled:
            state["academy_managed_resources"] = sorted(managed | (set(selected) & set(resource_dirs(root))))
            state["academy_source_commit"] = academy_catalog()["sourceCommit"]
            write_state(root, state)
        elif managed or moves:
            state["academy_managed_resources"] = sorted(managed | {name for _src, _dst, name in moves})
            write_state(root, state)
    except Exception:
        for source, destination in reversed(moved):
            if destination.exists() and not source.exists():
                os.replace(destination, source)
        raise


def academy_archive_resources(archive: zipfile.ZipFile, selected: set[str], stage: Path) -> set[str]:
    catalog = academy_catalog()
    prefix = f"Eternal-Academy-RP-{catalog['sourceCommit']}"
    infos = safe_zip_members(archive, ACADEMY_ARCHIVE_LIMIT)
    found: set[str] = set()
    forbidden = re.compile(r"(?:^|[._-])(secret|token|credential|password|private)(?:[._-]|$)", re.IGNORECASE)
    for info in infos:
        if info.is_dir():
            continue
        parts = PurePosixPath(info.filename).parts
        if len(parts) < 4 or parts[0] != prefix or parts[1:3] != ("resources", parts[2]):
            continue
        name = parts[2]
        if name not in academy_resource_map() or name not in selected:
            continue
        relative = PurePosixPath(*parts[3:])
        lowered = [part.lower() for part in relative.parts]
        if any(part in {"data", "backups", ".git", "node_modules"} for part in lowered):
            continue
        if any(part.startswith(".") or forbidden.search(part) for part in relative.parts):
            raise IntegrationError(f"Academy source contains a hidden or secret-like path and was rejected: {info.filename}")
        if info.external_attr >> 16 & 0o111:
            raise IntegrationError(f"Academy source contains an executable file; refusing to install it: {info.filename}")
        if relative.is_absolute() or any(part in {".", ".."} for part in relative.parts):
            raise IntegrationError(f"Unsafe Academy resource path: {info.filename}")
        destination = stage / name / Path(*relative.parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(info) as source, destination.open("xb") as target:
            shutil.copyfileobj(source, target)
        found.add(name)
    if found != selected:
        raise IntegrationError("Pinned Academy archive did not contain every selected resource: " + ", ".join(sorted(selected - found)))
    for name in sorted(selected):
        manifest = load_manifest(stage / name)
        validate_manifest_runtime_files(name, stage / name, manifest)
    return found


def snapshot_academy_resources(root: Path) -> Path:
    live, parked = root / "resources", root / "academy-disabled"
    snapshot = root / "backups" / f"academy-code-{time.time_ns()}"
    snapshot.mkdir(parents=True, mode=0o700)
    locations: dict[str, str] = {}
    for name in academy_resource_map():
        active, inactive = live / name, parked / name
        if active.exists() and inactive.exists():
            raise IntegrationError(f"Academy resource {name} exists in active and parked locations")
        source = active if active.exists() else inactive if inactive.exists() else None
        if source:
            if source.is_symlink():
                raise IntegrationError(f"Cannot back up symlinked Academy resource {name}")
            if any(item.is_symlink() for item in source.rglob("*")):
                raise IntegrationError(f"Cannot back up Academy resource {name} because it contains a symlink")
            locations[name] = "resources" if source == active else "academy-disabled"
            shutil.copytree(source, snapshot / name)
    atomic_json(snapshot / "academy-state.json", {"locations": locations, "state": read_state(root), "source_commit": academy_catalog()["sourceCommit"]})
    return snapshot


def install_academy(root: Path) -> None:
    if not academy_enabled():
        raise IntegrationError("Enable Eternal Academy RP before selecting Install / Update Academy")
    validate_framework_selection()
    selected = requested_academy_resources()
    replacements = academy_replacement_sources(root, selected)
    official_selected = selected - set(replacements)
    installed = state_path(root).exists() and read_state(root).get("academy_source_commit") == academy_catalog()["sourceCommit"]
    if installed:
        for name in selected:
            if name in read_state(root).get("academy_managed_resources", []):
                continue
            target = root / "resources" / name
            if target.exists() and name not in read_state(root).get("academy_managed_resources", []):
                raise IntegrationError(f"Refusing to overwrite unowned resource directory {name}; move or back it up manually first")
    if not (root / "ArcaneMPServer").is_file():
        raise IntegrationError("Import the official ArcaneMP Linux runtime before installing Academy")
    prepare_directories(root)
    check_disk_space(root, 32 * 1024 * 1024, "Academy staging and rollback")
    catalog = academy_catalog()
    if os.environ.get("HMP_AMP_ACADEMY_VERSION", catalog["sourceCommit"]).strip() != catalog["sourceCommit"]:
        raise IntegrationError("Academy version does not match the reviewed immutable source pin; arbitrary main-branch updates are refused")
    archive_path = root / f".academy-{catalog['sourceCommit']}.zip"
    stage: Path | None = None
    try:
        if archive_path.is_symlink():
            raise IntegrationError("Refusing to use a symlink as the temporary Academy source archive")
        if official_selected:
            download(catalog["sourceUrl"], archive_path, ACADEMY_ARCHIVE_LIMIT)
        stage = Path(tempfile.mkdtemp(prefix=".academy-stage-", dir=root))
        try:
            if official_selected:
                with zipfile.ZipFile(archive_path) as archive:
                    academy_archive_resources(archive, official_selected, stage)
            for name, source in replacements.items():
                shutil.copytree(source, stage / name)
            live, parked = root / "resources", root / "academy-disabled"
            managed = set(read_state(root).get("academy_managed_resources", [])) & set(academy_resource_map())
            snapshot = snapshot_academy_resources(root)
            transaction = update_journal_path(root)
            atomic_json(transaction, {"kind": "academy", "phase": "applying", "snapshot": str(snapshot.relative_to(root))})
            for name in selected:
                active, inactive = live / name, parked / name
                if active.exists() and inactive.exists():
                    raise IntegrationError(f"Cannot update Academy: duplicate active and parked copies of {name}")
                old = active if active.exists() else inactive if inactive.exists() else None
                if old and name not in managed:
                    raise IntegrationError(f"Refusing to replace unowned resource {name}")
                target = stage / name
                if old:
                    # Preserve user-owned persistence and configuration. Upstream
                    # data directories are never copied from the public source ZIP.
                    for existing in old.rglob("*"):
                        if existing.is_symlink():
                            raise IntegrationError(f"Refusing to copy symlink in existing Academy resource: {existing}")
                        rel = existing.relative_to(old)
                        if existing.is_dir() and rel.parts[0] == "data":
                            dest = target / rel
                            if not dest.exists():
                                shutil.copytree(existing, dest)
                        elif existing.is_file() and existing.suffix.lower() == ".json" and existing.name != "package.json":
                            dest = target / rel
                            if not dest.exists():
                                dest.parent.mkdir(parents=True, exist_ok=True)
                                shutil.copy2(existing, dest)
                if old:
                    backup = root / "backups" / "academy" / f"{time.time_ns()}-{name}"
                    backup.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    os.replace(old, backup)
                active_target = live / name
                active_target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(target, active_target)
                if old and old.parent == parked:
                    # The new selected version is active; previous parked code is retained in backups.
                    pass
            state = read_state(root)
            state["academy_managed_resources"] = sorted(managed | selected)
            state["academy_source_commit"] = catalog["sourceCommit"]
            state["academy_resource_selection"] = sorted(selected)
            state["academy_resource_modes"] = {name: ("custom" if name in replacements else "official") for name in selected}
            state["academy_replacement_digests"] = {name: directory_digest(path) for name, path in replacements.items()}
            write_state(root, state)
            sync_academy_state(root, True, selected)
            validate_academy_resources(root, selected)
            transaction.unlink(missing_ok=True)
            validate_resources(root, False, flag("HMP_AMP_ENABLE_CUSTOM_RESOURCES", True))
            print(f"Installed selected Academy source resources from immutable commit {catalog['sourceCommit']}. Personal data and resource data from the source archive were excluded; current instance JSON/data was preserved. Runtime API compatibility remains unverified.")
        except Exception:
            transaction = update_journal_path(root)
            if transaction.exists():
                try:
                    journal = json.loads(transaction.read_text(encoding="utf-8"))
                    restore_academy_snapshot(root, root / journal["snapshot"], preserve_from=root / journal["snapshot"])
                    transaction.unlink(missing_ok=True)
                except Exception as recovery_error:
                    raise IntegrationError(f"Academy installation failed and automatic recovery also failed: {recovery_error}; preserve {transaction} and inspect manually")
            raise
        finally:
            if stage is not None:
                shutil.rmtree(stage, ignore_errors=True)
    finally:
        archive_path.unlink(missing_ok=True)


def rollback_academy(root: Path) -> None:
    snapshots = sorted((root / "backups").glob("academy-code-*"))
    snapshots = [path for path in snapshots if path.is_dir() and not path.is_symlink()]
    if not snapshots:
        raise IntegrationError("No Academy resource code backup is available for rollback")
    backup = snapshots[-1]
    current = snapshot_academy_resources(root)
    journal = update_journal_path(root)
    atomic_json(journal, {"kind": "academy", "phase": "applying", "snapshot": str(current.relative_to(root))})
    try:
        restore_academy_snapshot(root, backup, preserve_from=current)
        journal.unlink(missing_ok=True)
    except Exception:
        restore_academy_snapshot(root, current, preserve_from=current)
        journal.unlink(missing_ok=True)
        raise
    print(f"Restored Academy resource code from {backup.relative_to(root)}. Existing resource data and JSON configuration were preserved where present; database contents were not changed.")


def restore_academy_snapshot(root: Path, backup: Path, preserve_from: Path | None = None) -> None:
    backup = backup.resolve(strict=True)
    if root.resolve() not in backup.parents or backup.is_symlink():
        raise IntegrationError("Academy snapshot path is missing or outside this instance")
    metadata = json.loads((backup / "academy-state.json").read_text(encoding="utf-8"))
    locations = metadata.get("locations", {})
    saved_state = metadata.get("state")
    if (not isinstance(locations, dict) or not isinstance(saved_state, dict)
            or any(name not in academy_resource_map() or location not in {"resources", "academy-disabled"}
                   for name, location in locations.items())):
        raise IntegrationError("Academy rollback manifest is invalid")
    if any(not (backup / name).is_dir() or (backup / name).is_symlink() for name in locations):
        raise IntegrationError("Academy rollback snapshot is missing a declared resource directory")
    preserved: dict[str, Path] = {}
    for name in academy_resource_map():
        for folder in (root / "resources", root / "academy-disabled"):
            path = folder / name
            if path.exists():
                if path.is_symlink():
                    raise IntegrationError(f"Refusing to replace symlinked Academy resource {name}")
                if name not in preserved:
                    preserved[name] = path
                else:
                    raise IntegrationError(f"Duplicate live and parked Academy resource {name}; inspect before rollback")
    for name in academy_resource_map():
        for folder in (root / "resources", root / "academy-disabled"):
            path = folder / name
            if path.exists():
                shutil.rmtree(path)
    saved_current = preserve_from.resolve(strict=True) if preserve_from else None
    for name, location in locations.items():
        if name not in academy_resource_map() or location not in {"resources", "academy-disabled"}:
            raise IntegrationError("Academy rollback manifest contains an unsafe resource path")
        target = root / location / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(backup / name, target)
        prior = saved_current / name if saved_current and (saved_current / name).exists() else preserved.get(name)
        if prior and prior.exists():
            for item in prior.rglob("*"):
                rel = item.relative_to(prior)
                if item.is_symlink():
                    raise IntegrationError(f"Refusing to restore through a live Academy symlink: {item}")
                if item.is_dir() and rel.parts and rel.parts[0] == "data":
                    dest = target / rel
                    if dest.exists():
                        shutil.rmtree(dest)
                    shutil.copytree(item, dest)
                elif item.is_file() and item.suffix.lower() == ".json" and item.name != "package.json":
                    dest = target / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, dest)
    write_state(root, saved_state)
    print(f"Restored Academy resource code from {backup.relative_to(root)}. Existing resource data and JSON configuration were preserved where present; database contents were not changed.")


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
                if isinstance(dep, dict) and dep.get("optional") is True:
                    continue
                raise IntegrationError(f"Resource {name} depends on missing resource {dependency_name}; enable/install it or disable {name}")
            dependency = dep["name"]
            wanted = str(dep.get("version", ""))
            actual = str(manifests[dependency].get("version", ""))
            if wanted and not resource_version_satisfies(actual, wanted):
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


def resource_version_satisfies(actual: str, requirement: str) -> bool:
    """Support exact manifest pins and simple numeric semver comparators."""
    if requirement == actual:
        return True
    match = re.fullmatch(r"(>=|<=|>|<|==|=)?\s*(\d+(?:\.\d+){1,3})", requirement)
    actual_match = re.fullmatch(r"v?(\d+(?:\.\d+){1,3})", actual)
    if not match or not actual_match:
        return False
    wanted = tuple(int(value) for value in match.group(2).split("."))
    current = tuple(int(value) for value in actual_match.group(1).split("."))
    width = max(len(wanted), len(current))
    wanted += (0,) * (width - len(wanted))
    current += (0,) * (width - len(current))
    operator = match.group(1) or "=="
    return {">=": current >= wanted, "<=": current <= wanted, ">": current > wanted, "<": current < wanted, "==": current == wanted, "=": current == wanted}[operator]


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


def validate_resource_metadata(name: str, path: Path, manifest: dict) -> None:
    metadata_path = path / "arcanemp-amp.json"
    if not metadata_path.exists():
        return
    if metadata_path.is_symlink():
        raise IntegrationError(f"Resource {name} metadata must not be a symlink")
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IntegrationError(f"Invalid optional ArcaneMP AMP metadata for {name}: {exc}") from exc
    allowed = {"schemaVersion", "resourceName", "displayName", "version", "description", "author", "license", "supportedArcaneMP", "frameworks", "category", "administrationResource", "dependencies", "optionalDependencies", "conflicts", "configuration", "restartRequired", "updateCompatibility"}
    if not isinstance(metadata, dict) or set(metadata) - allowed or metadata.get("schemaVersion") != 1:
        raise IntegrationError(f"{name}: optional metadata contains unsupported keys or schemaVersion")
    if metadata.get("resourceName") != name or manifest.get("name") != name:
        raise IntegrationError(f"{name}: metadata resourceName must match package.json")
    if not isinstance(metadata.get("frameworks"), list) or set(metadata["frameworks"]) - {"vanilla", "foundations", "academy"}:
        raise IntegrationError(f"{name}: metadata frameworks must use the supported framework identifiers")
    for relation in ("dependencies", "optionalDependencies", "conflicts"):
        values = metadata.get(relation, [])
        if not isinstance(values, list) or any(not isinstance(item, dict) or set(item) - {"resourceName", "version"} or not isinstance(item.get("resourceName"), str) for item in values):
            raise IntegrationError(f"{name}: metadata {relation} entries must be declarative resource references")
    configs = metadata.get("configuration", [])
    if not isinstance(configs, list):
        raise IntegrationError(f"{name}: metadata configuration must be an array")
    for config in configs:
        if not isinstance(config, dict) or set(config) - {"path", "fields"} or not isinstance(config.get("path"), str) or not isinstance(config.get("fields"), list):
            raise IntegrationError(f"{name}: malformed configuration file metadata")
        relative = PurePosixPath(config["path"])
        if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts) or relative.parts[0] in {"data", "backups", "resources"}:
            raise IntegrationError(f"{name}: metadata configuration path must be a resource-local configuration file")
        for field in config["fields"]:
            if not isinstance(field, dict) or set(field) - {"name", "type", "description", "default", "sensitive", "restartRequired", "minimum", "maximum", "enumValues", "pattern"} or field.get("type") not in {"boolean", "string", "integer", "number", "enum", "password", "path"}:
                raise IntegrationError(f"{name}: malformed or executable configuration field metadata")


def validate_resources(root: Path, foundations_enabled: bool, custom_enabled: bool) -> None:
    dirs = resource_dirs(root)
    manifests: dict[str, dict] = {}
    for name, path in dirs.items():
        if not RESOURCE_NAME.fullmatch(name):
            raise IntegrationError(f"Invalid resource directory name {name!r}")
        manifests[name] = load_manifest(path)
        validate_manifest_runtime_files(name, path, manifests[name])
        validate_resource_metadata(name, path, manifests[name])
    state = read_state(root)
    official = {name for name in dirs if name.startswith("hmp-")}
    custom = set(dirs) - official - set(academy_resource_map())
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


def validate_academy_resources(root: Path, selected: set[str]) -> None:
    catalog = academy_catalog()
    state = read_state(root)
    if state.get("academy_source_commit") != catalog["sourceCommit"]:
        raise IntegrationError("Installed Academy resources do not match the reviewed immutable source pin; select Install / Update Academy")
    dirs = resource_dirs(root)
    active = {name for name in academy_resource_map() if name in dirs}
    if active != selected:
        missing, extra = sorted(selected - active), sorted(active - selected)
        details = []
        if missing:
            details.append("selected but missing: " + ", ".join(missing))
        if extra:
            details.append("active while disabled: " + ", ".join(extra))
        raise IntegrationError("Academy active resources do not match the requested selection (" + "; ".join(details) + "); run Install / Update Academy while the server is stopped")
    manifests = {}
    replacements = academy_replacement_sources(root, selected)
    modes = state.get("academy_resource_modes", {})
    recorded_digests = state.get("academy_replacement_digests", {})
    for name, source in replacements.items():
        if modes.get(name) != "custom" or recorded_digests.get(name) != directory_digest(source):
            raise IntegrationError(f"{name} custom replacement changed since reconciliation; run Validate / reconcile settings to revalidate it")
    for name in selected - set(replacements):
        if modes.get(name) == "custom":
            raise IntegrationError(f"{name} replacement path was cleared while a custom implementation remains recorded; restore its path or reinstall the official module")
    for name in sorted(active):
        path = dirs[name]
        manifest = load_manifest(path)
        validate_manifest_runtime_files(name, path, manifest)
        if str(manifest.get("version", "")) not in {"0.1.0", "1.0.0", "1.1.0"}:
            raise IntegrationError(f"{name} has an unreviewed manifest version {manifest.get('version')!r}")
        manifests[name] = manifest
    validate_dependency_order(manifests)
    if any(name.startswith("hmp-") for name in dirs):
        raise IntegrationError("Academy and Foundations resources cannot coexist in the active resources directory")
    if "hogwarts-rp" in dirs:
        raise IntegrationError("Legacy monolithic hogwarts-rp overlaps the modular Academy resources; move it outside resources/ before starting")
    print("Academy manifest paths and client assets validated. ArcaneMP scripting API compatibility has not been established by upstream documentation or a live runtime test.")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def api_json(url: str) -> dict:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != "api.github.com" or parsed.port not in (None, 443):
        raise IntegrationError("GitHub API requests must use the official api.github.com HTTPS endpoint")
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "ArcaneMP-AMP/1.0"})
    try:
        opener = urllib.request.build_opener(_NoRedirect)
        with opener.open(request, timeout=30) as response:
            final = urlparse(response.geturl())
            if final.scheme != "https" or final.hostname != "api.github.com":
                raise IntegrationError("GitHub API redirected outside api.github.com; the request was refused")
            return json.loads(response.read(4 * 1024 * 1024).decode("utf-8"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        raise IntegrationError(f"Could not read official Foundations release metadata: {exc}") from exc


def download(url: str, destination: Path, limit: int) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_symlink():
        raise IntegrationError(f"Refusing to download through a symlink: {destination}")
    fd, temporary_name = tempfile.mkstemp(prefix=f".{destination.name}-", dir=destination.parent)
    temporary = Path(temporary_name)
    request = urllib.request.Request(url, headers={"User-Agent": "ArcaneMP-AMP/1.0"})
    try:
        with os.fdopen(fd, "wb") as output, urllib.request.urlopen(request, timeout=60) as response:
            total = 0
            while True:
                block = response.read(1024 * 1024)
                if not block:
                    break
                total += len(block)
                if total > limit:
                    raise IntegrationError(f"Downloaded archive exceeds the {limit // (1024 * 1024)} MiB safety limit")
                output.write(block)
            output.flush()
            os.fsync(output.fileno())
        if destination.exists() and destination.is_symlink():
            raise IntegrationError(f"Refusing to replace a symlinked download target: {destination}")
        os.chmod(temporary, 0o600)
        os.replace(temporary, destination)
    except (OSError, urllib.error.URLError) as exc:
        raise IntegrationError(f"Could not download pinned release asset: {exc}") from exc
    finally:
        temporary.unlink(missing_ok=True)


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
        def validate_elf(data: bytes, filename: str) -> None:
            if len(data) < 20 or data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1 or int.from_bytes(data[18:20], "little") != 62:
                raise IntegrationError(f"{filename} is not a little-endian Linux x86-64 ELF binary")
        validate_elf(binary_data, "ArcaneMPServer")
        runtime_matches = list(RUNTIME_BUILD_MARKER.finditer(binary_data))
        if not runtime_matches:
            raise IntegrationError("ArcaneMPServer does not contain an embedded version/build marker; Foundations compatibility cannot be verified safely")
        node_data = library_matches[0].read_bytes()
        validate_elf(node_data, library_matches[0].name)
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
    if update and all(((live / name).is_dir() or (parked / name).is_dir())
                      and load_manifest(live / name if (live / name).is_dir() else parked / name).get("version") == version
                      for name in selected):
        print(f"Selected official Foundations gamemodes already match pinned {normalized}; no files changed.")
        return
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


def backup_before_update(root: Path, cfg: dict[str, str], force: bool = False) -> None:
    if not force and not flag("HMP_AMP_BACKUP_DATABASE", True):
        print("Automatic database backup before framework updates is disabled in Database Setup.")
        return
    executable = shutil.which("mysqldump")
    if not executable:
        raise IntegrationError("Database backup is enabled but mysqldump is unavailable; install mysql-client or disable the backup option explicitly")
    directory = root / "backups"
    directory.mkdir(mode=0o700, exist_ok=True)
    if os.name != "nt":
        directory.chmod(0o700)
    timestamp = __import__('datetime').datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    target = directory / f"database-{cfg['database']}-{timestamp}.sql"
    env = os.environ.copy()
    env["MYSQL_PWD"] = cfg["password"]
    command = [executable, f"--host={cfg['host']}", f"--port={cfg['port']}", f"--user={cfg['user']}", "--single-transaction", "--routines", "--triggers", "--databases", cfg["database"]]
    with target.open("xb") as output:
        os.chmod(target, 0o600)
        result = subprocess.run(command, env=env, stdout=output, stderr=subprocess.PIPE, timeout=300, check=False)
    if result.returncode or target.stat().st_size == 0:
        target.unlink(missing_ok=True)
        raise IntegrationError(f"mysqldump failed before database backup completed: {result.stderr.decode('utf-8', 'replace').strip() or result.returncode}")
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
    current_bytes = sum(file.stat().st_size for resource in (installed | parked_existing)
                        for file in ((root / "resources" / resource) if (root / "resources" / resource).exists() else (parked / resource)).rglob("*")
                        if file.is_file() and not file.is_symlink())
    archive_size = int(asset.get("size", 0))
    check_disk_space(root, archive_size * 4 + current_bytes + 32 * 1024 * 1024, "staging and retaining the Foundations resource pack")
    temp = Path(tempfile.mkdtemp(prefix=".arcanemp-foundations-download-", dir=root))
    stage = Path(tempfile.mkdtemp(prefix=".arcanemp-foundations-stage-", dir=root))
    backup_root = root / "backups"
    backup_root.mkdir(mode=0o700, exist_ok=True)
    old = backup_root / f"foundations-code-{time.time_ns()}-{uuid.uuid4().hex[:8]}"
    old.mkdir(mode=0o700)
    journal = update_journal_path(root)
    transaction_started = False
    retained = None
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
        # Back up the database and all operator resource config before mutating
        # the code pack. The migration may run at next server start.
        if installed or parked_existing:
            if flag("HMP_AMP_BACKUP_DATABASE", True):
                cfg = check_database()
                backup_before_update(root, cfg)
        custom_names = {name for name, variant in state.get("resource_modes", {}).items() if variant.get("mode") == "custom"}
        entries = []
        for name in sorted(names):
            active, parked_resource = root / "resources" / name, parked / name
            if active.exists() and parked_resource.exists():
                raise IntegrationError(f"Both active and parked copies exist for {name}; resolve the collision before updating")
            if name in custom_names:
                # Keep the operator's selected replacement byte-for-byte. The
                # complete official update remains pinned and is validated on
                # next AMP Update; never replace custom code with upstream code.
                continue
            location = "foundations-disabled" if parked_resource.exists() else "resources"
            existing = parked_resource if location == "foundations-disabled" else active
            entries.append({"name": name, "location": location, "had_old": existing.exists()})
        locations = {name: ("foundations-disabled" if (parked / name).exists() else "resources") for name in names}
        if any(item["had_old"] for item in entries):
            atomic_json(old / "adapter-state.json", {"state": state, "locations": locations})
        created_configs = sorted(example.name for example in (stage / ".amp-config-seed").glob("hmp-*.json")
                                 if not (root / "data" / example.name).exists())
        transaction = {"kind": "foundations", "phase": "applying", "backup": str(old.relative_to(root)),
                       "entries": entries, "created_configs": created_configs, "state_before": state}
        atomic_json(journal, transaction)
        transaction_started = True
        for entry in entries:
            name, location = entry["name"], entry["location"]
            existing = root / location / name
            destination = root / location / name
            if existing.exists():
                os.replace(existing, old / name)
            os.replace(stage / name, destination)
        state["managed_resources"] = sorted(names)
        state["foundations_version"] = target_tag
        state["foundations_release_url"] = release.get("html_url")
        state["compatibility_foundations_version"] = normalized_tag
        state["compatibility_runtime_sha256"] = runtime["runtime_sha256"]
        state["compatibility_arcane_version"] = runtime["arcane_version"]
        state["compatibility_framework_version"] = runtime["mafiahub_framework_version"]
        state["compatibility_node_version"] = runtime["node_version"]
        seed_data = stage / ".amp-config-seed"
        target_data = root / "data"
        target_data.mkdir(exist_ok=True)
        for example in seed_data.glob("hmp-*.json") if seed_data.exists() else []:
            destination = target_data / example.name
            if not destination.exists():
                with example.open("rb") as source, destination.open("xb") as target:
                    shutil.copyfileobj(source, target)
                os.chmod(destination, 0o600)
        if any(old.iterdir()):
            retained = old
            history = state.get("foundations_code_backups", [])
            history.append({"version": previous_version, "path": str(retained.relative_to(root))})
            state["foundations_code_backups"] = history[-5:]
        else:
            shutil.rmtree(old, ignore_errors=True)

        write_state(root, state)
        transaction["phase"] = "committed"
        atomic_json(journal, transaction)
        journal.unlink(missing_ok=True)
        print(f"Installed official Foundations {target_tag} ({len(names)} resources). Previous code retained at {retained or 'not applicable'}; custom resources were preserved.")
    except Exception:
        if transaction_started and journal.exists():
            recover_interrupted_update(root)
        elif old.exists():
            shutil.rmtree(old, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(temp, ignore_errors=True)
        shutil.rmtree(stage, ignore_errors=True)


def rollback_foundations_code(root: Path) -> None:
    state = read_state(root)
    history = list(state.get("foundations_code_backups", []))
    if not history:
        raise IntegrationError("No retained Foundations code backup is available")
    entry = history[-1]
    relative = Path(str(entry.get("path", "")))
    backup = (root / relative).resolve()
    if root.resolve() not in backup.parents or not backup.is_dir() or backup.is_symlink():
        raise IntegrationError("The retained Foundations code backup path is missing or outside this instance")
    restored = {path.name for path in backup.iterdir() if path.is_dir() and path.name in FOUNDATION_RESOURCES}
    if not restored:
        raise IntegrationError("The retained Foundations code backup contains no resource directories")
    try:
        metadata = json.loads((backup / "adapter-state.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        metadata = {}
    except (OSError, json.JSONDecodeError) as exc:
        raise IntegrationError(f"Foundations rollback metadata is invalid: {exc}") from exc
    previous_state = metadata.get("state", {}) if isinstance(metadata, dict) else {}
    previous_locations = metadata.get("locations", {}) if isinstance(metadata, dict) else {}
    live, parked = root / "resources", root / "foundations-disabled"
    current_locations = {}
    for name in FOUNDATION_RESOURCES:
        active, inactive = live / name, parked / name
        if active.exists() and inactive.exists():
            raise IntegrationError(f"Cannot roll back Foundations while both active and parked copies of {name} exist")
        if active.exists():
            current_locations[name] = "resources"
        elif inactive.exists():
            current_locations[name] = "foundations-disabled"
    custom_names = {name for name, variant in state.get("resource_modes", {}).items() if variant.get("mode") == "custom"}
    touched = (restored | set(current_locations)) - custom_names
    current_version = state.get("foundations_version")
    current = root / "backups" / f"foundations-code-before-rollback-{time.time_ns()}"
    current.mkdir(parents=True, mode=0o700)
    journal = update_journal_path(root)
    entries = []
    for name in sorted(touched):
        location = current_locations.get(name, previous_locations.get(name, "resources"))
        if location not in {"resources", "foundations-disabled"}:
            raise IntegrationError(f"Rollback metadata has an unsafe resource location for {name}")
        entries.append({"name": name, "location": location, "had_old": name in current_locations})
        if name in current_locations:
            source = root / location / name
            if source.is_symlink():
                raise IntegrationError(f"Refusing to roll back a symlinked resource: {name}")
            shutil.copytree(source, current / name)
    state_before = state
    atomic_json(current / "adapter-state.json", {"state": state_before, "locations": current_locations})
    transaction = {"kind": "foundations", "phase": "applying", "backup": str(current.relative_to(root)),
                   "entries": entries, "created_configs": [], "state_before": state_before}
    atomic_json(journal, transaction)
    try:
        for name in sorted(touched):
            location = current_locations.get(name, previous_locations.get(name, "resources"))
            destination = root / location / name
            if destination.exists():
                shutil.rmtree(destination)
            if name in restored:
                staged_parent = Path(tempfile.mkdtemp(prefix=f".amp-{name}-restore-", dir=root))
                staged = staged_parent / name
                try:
                    shutil.copytree(backup / name, staged)
                    validate_manifest_runtime_files(name, staged, load_manifest(staged))
                    destination.parent.mkdir(exist_ok=True)
                    os.replace(staged, destination)
                finally:
                    shutil.rmtree(staged_parent, ignore_errors=True)
        restored_state = dict(previous_state) if isinstance(previous_state, dict) else dict(state)
        for key in ("selected_resources", "framework_mode", "resource_modes", "selected_gamemodes", "managed_gamemodes"):
            if key in state:
                restored_state[key] = state[key]
        restored_state["managed_resources"] = sorted(set(state.get("managed_resources", [])))
        for key in ("runtime_info", "compatibility_runtime_sha256", "compatibility_arcane_version", "compatibility_framework_version", "compatibility_node_version"):
            if key in state:
                restored_state[key] = state[key]
        restored_state["foundations_version"] = entry.get("version")
        restored_state["foundations_code_backups"] = history[:-1] + [{"version": current_version, "path": str(current.relative_to(root)), "locations": current_locations}]
        atomic_json(current / "adapter-state.json", {"state": state, "locations": current_locations})
        write_state(root, restored_state)
        transaction["phase"] = "committed"
        atomic_json(journal, transaction)
        journal.unlink(missing_ok=True)

    except Exception:
        if journal.exists():
            recover_interrupted_update(root)
        else:
            shutil.rmtree(current, ignore_errors=True)
        raise
    print(f"Restored Foundations code {restored_state['foundations_version'] or '(previous version unknown)'}. Resource selections/custom replacements were retained. Code rollback does not reverse database migrations; restore the matching SQL backup if needed.")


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
    defaults = {"host": "0.0.0.0", "map": "", "maxplayers": 32, "server-token": "", "password": "", "package-secret": ""}
    for key, value in defaults.items():
        config.setdefault(key, value)
    for key in ("host", "map", "server-token", "password", "package-secret"):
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
    if flag("HMP_AMP_APPLY_SERVER_SETTINGS"):
        host = os.environ.get("HMP_AMP_SERVER_HOST", "0.0.0.0").strip()
        try:
            ipaddress.ip_address(host)
        except ValueError as exc:
            raise IntegrationError("ArcaneMP bind address must be an IPv4 or IPv6 address") from exc
        max_players_raw = os.environ.get("HMP_AMP_MAX_PLAYERS", "32").strip()
        if not re.fullmatch(r"\d{1,3}", max_players_raw) or not 1 <= int(max_players_raw) <= 128:
            raise IntegrationError("Maximum players must be an integer from 1 through 128")
        token = os.environ.get("HMP_AMP_SERVER_TOKEN", "")
        password = os.environ.get("HMP_AMP_JOIN_PASSWORD", "")
        # Empty means preserve an operator-created secret; a supplied value is
        # an explicit AMP setting. Never synthesize or regenerate credentials.
        package_secret = os.environ.get("HMP_AMP_PACKAGE_SECRET", "") or config.get("package-secret", "")
        if any("\x00" in value or "\n" in value or "\r" in value for value in (token, password, package_secret)):
            raise IntegrationError("ArcaneMP secrets/passwords cannot contain newlines or NUL characters")
        if password and (len(password.encode("ascii", errors="ignore")) != len(password) or len(password) > 64 or password.strip() != password):
            raise IntegrationError("ArcaneMP join password must be at most 64 plain ASCII characters with no surrounding spaces")
        if len(token) > 1024 or len(package_secret) > 1024:
            raise IntegrationError("ArcaneMP token/package secret exceeds the 1024-character limit")
        config.update({"host": host, "maxplayers": int(max_players_raw), "server-token": token,
                       "password": password, "package-secret": package_secret})
    temp = config_path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    os.chmod(temp, 0o600)
    os.replace(temp, config_path)


UPDATE_ACTIONS = {"reconcile", "check-updates", "install-update-server", "rollback-server", "update-foundations", "rollback-foundations", "check-database", "backup-database", "check-academy", "install-academy", "rollback-academy", "check-custom-resources", "install-uploaded-resources", "reconcile-custom-resources"}


def uploaded_server_archive(root: Path) -> Path:
    raw = os.environ.get("HMP_AMP_IMPORT_ARCHIVE", "").strip()
    if not raw:
        raise IntegrationError("Upload the official Linux server ZIP (or complete official release ZIP) through this AMP instance's File Manager, set its instance-relative Uploaded ArcaneMP ZIP path, then choose Install / Update ArcaneMP.")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = root / path
    if path.is_symlink():
        raise IntegrationError("Uploaded ArcaneMP ZIP path must not be a symlink")
    resolved = path.resolve(strict=True)
    try:
        resolved.relative_to(root.resolve())
    except ValueError as exc:
        raise IntegrationError("Uploaded ArcaneMP ZIP must be inside this AMP instance directory") from exc
    if not resolved.is_file():
        raise IntegrationError("Uploaded ArcaneMP ZIP path is not a regular file")
    return resolved


def resource_registry(root: Path) -> dict:
    path = root / "resource-manager" / "registry.json"
    if path.is_symlink():
        raise IntegrationError("Resource registry must not be a symlink")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IntegrationError(f"Could not read resource registry {path}: {exc}") from exc
    if not isinstance(value, dict) or value.get("schemaVersion") != 1 or not isinstance(value.get("resources"), list):
        raise IntegrationError("Resource registry must have schemaVersion=1 and a resources array")
    identifiers, names = set(), set()
    for item in value["resources"]:
        if not isinstance(item, dict):
            raise IntegrationError("Every resource registry entry must be an object")
        identifier, resource_name = item.get("id"), item.get("resourceName")
        if not isinstance(identifier, str) or not RESOURCE_NAME.fullmatch(identifier):
            raise IntegrationError("Resource registry id must use letters, digits, dot, underscore, or hyphen")
        if identifier in identifiers:
            raise IntegrationError(f"Duplicate resource registry id: {identifier}")
        identifiers.add(identifier)
        if not isinstance(resource_name, str) or not RESOURCE_NAME.fullmatch(resource_name):
            raise IntegrationError(f"{identifier}: resourceName must be a valid resource directory name")
        if resource_name in names:
            raise IntegrationError(f"Duplicate resource ownership for {resource_name}")
        names.add(resource_name)
        if item.get("sourceType") not in {"uploaded", "github"}:
            raise IntegrationError(f"{identifier}: sourceType must be uploaded or github")
        if item.get("sourceType") == "uploaded":
            archive_path = item.get("archivePath")
            if not isinstance(archive_path, str) or not archive_path or "\x00" in archive_path:
                raise IntegrationError(f"{identifier}: archivePath is required for uploaded resources")
            rel = Path(archive_path)
            if rel.is_absolute() or any(part in {".", ".."} for part in rel.parts):
                raise IntegrationError(f"{identifier}: archivePath must be instance-relative without dot segments")
        else:
            url = item.get("repositoryUrl", "")
            match = re.fullmatch(r"https://github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?", str(url))
            if not match:
                raise IntegrationError(f"{identifier}: GitHub repository URL must be https://github.com/owner/repository")
            ref = str(item.get("ref", ""))
            if ref and (not re.fullmatch(r"[A-Za-z0-9._/-]{1,120}", ref) or ref.startswith("/") or ref.endswith(("/", ".")) or ".." in ref or "//" in ref or "@{" in ref):
                raise IntegrationError(f"{identifier}: GitHub ref contains unsupported characters")
        for key in ("enabled", "approved", "autoUpdate"):
            if key in item and not isinstance(item[key], bool):
                raise IntegrationError(f"{identifier}: {key} must be a JSON boolean")
        if item.get("requiredFramework", "vanilla") not in {"vanilla", "foundations", "academy", "custom"}:
            raise IntegrationError(f"{identifier}: unsupported requiredFramework value")
        for key in ("dependencies", "conflicts"):
            values = item.get(key, [])
            if not isinstance(values, list) or any(not isinstance(dep, str) or not RESOURCE_NAME.fullmatch(dep) for dep in values):
                raise IntegrationError(f"{identifier}: {key} must be an array of safe resource names")
    return value


def atomic_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp_name, 0o600)
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def recover_custom_resource_install(root: Path) -> None:
    journal = root / CUSTOM_RESOURCE_JOURNAL_FILE
    if not journal.exists():
        return
    if journal.is_symlink():
        raise IntegrationError("Custom resource recovery journal is a symlink; inspect it manually")
    try:
        record = json.loads(journal.read_text(encoding="utf-8"))
        name = record["resourceName"]
        staged = root / record["staged"]
        target = root / record["target"]
        owner = record["owner"]
        if not RESOURCE_NAME.fullmatch(name) or not isinstance(owner, dict):
            raise ValueError("invalid identity")
        for candidate in (staged, target):
            candidate.resolve(strict=False).relative_to(root.resolve())
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise IntegrationError("Custom resource recovery journal is invalid; keep the server stopped and inspect it manually") from exc
    if target.exists() and staged.exists():
        raise IntegrationError(f"Both staged and target paths exist for interrupted custom resource {name}; resolve manually without deleting either")
    if not target.exists():
        if not staged.is_dir() or staged.is_symlink():
            raise IntegrationError(f"Interrupted custom resource {name} has no valid staged or installed directory; inspect {journal}")
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(staged, target)
    state = read_state(root)
    owners = state.get("custom_resource_owners", {})
    owners[name] = owner
    state["custom_resource_owners"] = owners
    write_state(root, state)
    journal.unlink()
    print(f"Recovered interrupted uploaded resource activation for {name}.")


def update_custom_resources(root: Path, *, install: bool) -> None:
    recover_custom_resource_install(root)
    registry = resource_registry(root)
    installable = [item for item in registry["resources"] if item.get("sourceType") == "uploaded" and item.get("approved") is True]
    if install and len(installable) > 1:
        raise IntegrationError("Install one approved uploaded resource per operation so each staged install can be reviewed and rolled back independently")
    live, parked = root / "resources", root / "custom-resources-disabled"
    live.mkdir(exist_ok=True)
    parked.mkdir(exist_ok=True)
    state = read_state(root)
    owners = state.get("custom_resource_owners", {})
    records = registry["resources"]
    # Verify all declared edges before moving anything. Registry dependencies
    # are explicit hard dependencies; event-based integrations belong in docs.
    declared = {item["resourceName"]: item for item in records}
    for item in records:
        missing = sorted(dep for dep in set(item.get("dependencies", []))
                          if dep not in declared and not (root / "resources" / dep).is_dir())
        if missing and item.get("enabled", False):
            raise IntegrationError(f"{item['id']} depends on unregistered resources: {', '.join(missing)}")
        disabled = sorted(dep for dep in set(item.get("dependencies", []))
                          if dep in declared and not declared[dep].get("enabled", False))
        if disabled and item.get("enabled", False):
            raise IntegrationError(f"{item['id']} depends on disabled registry resources: {', '.join(disabled)}")
        conflicts = sorted(set(item.get("conflicts", [])) & {name for name, entry in declared.items() if entry.get("enabled", False)})
        if conflicts and item.get("enabled", False):
            raise IntegrationError(f"{item['id']} conflicts with enabled resources: {', '.join(conflicts)}")
    visiting: set[str] = set()
    visited: set[str] = set()
    def visit(name: str) -> None:
        if name in visiting:
            raise IntegrationError(f"Custom resource dependency cycle includes {name}")
        if name in visited or name not in declared:
            return
        visiting.add(name)
        for dependency in declared[name].get("dependencies", []):
            visit(dependency)
        visiting.remove(name)
        visited.add(name)
    for item in records:
        if item.get("enabled", False):
            visit(item["resourceName"])
    for item in records:
        name = item["resourceName"]
        if name.startswith(("hmp-", "academy-")) or name == "hogwarts-rp":
            raise IntegrationError(f"{name} is reserved for a framework and cannot be independently managed")
        active, inactive = live / name, parked / name
        owner = owners.get(name)
        if install and item.get("sourceType") == "uploaded" and item.get("approved") is True and not owner:
            if active.exists() or inactive.exists():
                raise IntegrationError(f"Refusing to take ownership of existing resource {name}; move/backup it or use a reviewed adoption procedure")
            archive_path = (root / item["archivePath"]).resolve(strict=True)
            try:
                archive_path.relative_to(root.resolve())
            except ValueError as exc:
                raise IntegrationError(f"{item['id']}: uploaded archive resolves outside this instance") from exc
            if archive_path.is_symlink() or not archive_path.is_file() or archive_path.stat().st_size > MAX_CUSTOM_RESOURCE_ZIP:
                raise IntegrationError(f"{item['id']}: archive is missing, symlinked, or exceeds the 100 MiB limit")
            stage_root = Path(tempfile.mkdtemp(prefix=".amp-custom-stage-", dir=root))
            staged = stage_root / name
            staged.mkdir()
            try:
                with zipfile.ZipFile(archive_path) as archive:
                    infos = safe_zip_members(archive, MAX_CUSTOM_RESOURCE_ZIP)
                    candidates = []
                    for info in infos:
                        if info.is_dir() or PurePosixPath(info.filename).name != "package.json":
                            continue
                        try:
                            manifest = json.loads(archive.read(info).decode("utf-8"))
                        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                            raise IntegrationError(f"{item['id']}: invalid package.json in uploaded archive") from exc
                        if isinstance(manifest, dict) and manifest.get("name") == name:
                            candidates.append((info.filename.rsplit("/", 1)[0] if "/" in info.filename else "", info.filename))
                    if len(candidates) != 1:
                        raise IntegrationError(f"{item['id']}: expected exactly one package.json for resource {name}, found {len(candidates)}")
                    source_prefix = candidates[0][0]
                    if not source_prefix:
                        nested_manifests = [info.filename for info in infos if not info.is_dir() and PurePosixPath(info.filename).name == "package.json" and info.filename != candidates[0][1]]
                        if nested_manifests:
                            raise IntegrationError(f"{item['id']}: root resource archive also contains other package manifests; select the resource subdirectory explicitly")
                    for info in infos:
                        if info.is_dir():
                            continue
                        mode = info.external_attr >> 16
                        if mode & 0o111:
                            raise IntegrationError(f"Uploaded resource archive contains an executable-mode file: {info.filename}")
                        parts = PurePosixPath(info.filename).parts
                        prefix_parts = PurePosixPath(source_prefix).parts if source_prefix else ()
                        if parts[:len(prefix_parts)] != prefix_parts:
                            continue
                        relative = parts[len(prefix_parts):]
                        if not relative:
                            continue
                        target = staged.joinpath(*relative)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with archive.open(info) as source, target.open("xb") as destination:
                            shutil.copyfileobj(source, destination)
                manifest = load_manifest(staged)
                validate_manifest_runtime_files(name, staged, manifest)
                validate_resource_metadata(name, staged, manifest)
                active_manifests = {existing_name: load_manifest(existing_path) for existing_name, existing_path in resource_dirs(root).items()}
                if name in active_manifests:
                    raise IntegrationError(f"Refusing duplicate active resource {name}")
                active_manifests[name] = manifest
                validate_dependency_order(active_manifests)
                if not item.get("enabled", False):
                    target = inactive
                else:
                    target = active
                owner_record = {"id": item["id"], "sourceType": "uploaded", "archivePath": item["archivePath"], "archiveSha256": hashlib.sha256(archive_path.read_bytes()).hexdigest(), "version": str(manifest.get("version", "")), "installedAt": int(time.time())}
                atomic_json(root / CUSTOM_RESOURCE_JOURNAL_FILE, {"resourceName": name, "staged": str(staged.relative_to(root)), "target": str(target.relative_to(root)), "owner": owner_record})
                os.replace(staged, target)
                owners[name] = owner_record
                atomic_json(root / CUSTOM_RESOURCE_JOURNAL_FILE, {"resourceName": name, "staged": str(staged.relative_to(root)), "target": str(target.relative_to(root)), "owner": owner_record})
                state["custom_resource_owners"] = owners
                write_state(root, state)
                (root / CUSTOM_RESOURCE_JOURNAL_FILE).unlink(missing_ok=True)
                print(f"Installed reviewed uploaded resource {name} ({manifest.get('version', 'unversioned')}).")
            except zipfile.BadZipFile as exc:
                raise IntegrationError(f"{item['id']}: uploaded resource is not a valid ZIP") from exc
            finally:
                shutil.rmtree(stage_root, ignore_errors=True)
            owner = owners.get(name)
        elif item.get("sourceType") == "github" and install and item.get("approved") is True:
            raise IntegrationError("GitHub custom resource installation is intentionally not enabled yet; register the repository for review and use a manually reviewed archive")
        if owner:
            if item.get("enabled", False):
                if inactive.exists() and not active.exists():
                    os.replace(inactive, active)
                elif active.exists() and inactive.exists():
                    raise IntegrationError(f"Both active and parked copies of managed resource {name} exist; resolve manually without deleting either")
            else:
                if active.exists() and not inactive.exists():
                    os.replace(active, inactive)
                elif active.exists() and inactive.exists():
                    raise IntegrationError(f"Both active and parked copies of managed resource {name} exist; resolve manually without deleting either")
    state["custom_resource_owners"] = owners
    write_state(root, state)
    print(f"Custom resource registry validated; {len(records)} resource registration(s), {len(owners)} managed resource(s).")


def write_status_report(root: Path, rows: list[dict]) -> None:
    payload = {"schemaVersion": 1, "lastChecked": int(time.time()), "sources": rows,
               "resources": [{"name": name, **value} for name, value in sorted(read_state(root).get("custom_resource_owners", {}).items())]}
    atomic_json(root / "resource-manager" / "status.json", payload)
    lines = ["# ArcaneMP Resource Status", "", f"Last checked: {payload['lastChecked']}", "", "| Source | Installed | Available | Status |", "|---|---|---|---|"]
    lines.extend(f"| {row.get('name', 'unknown')} | {row.get('installed', 'unknown')} | {row.get('available', 'unknown')} | {row.get('status', 'unknown')} |" for row in rows)
    lines += ["", "Credentials and tokens are not included in this report.", ""]
    atomic_text(root / "resource-manager" / "STATUS.md", "\n".join(lines))


def report_update_status(root: Path) -> None:
    status_rows: list[dict] = []
    state = read_state(root)
    try:
        runtime = detect_arcane_runtime(root)
        detected = state.get("runtime_info", {})
        version = detected.get("arcane_version") if detected.get("runtime_sha256") == runtime["runtime_sha256"] else None
        print(f"ArcaneMP installed runtime: {version or ', '.join(runtime['runtime_version_candidates'])}; embedded Node.js {runtime['node_version']}; build SHA-256 {runtime['runtime_sha256']}.")
        status_rows.append({"name": "ArcaneMP runtime", "installed": version or ", ".join(runtime["runtime_version_candidates"]), "available": "manual release check required", "status": "manual update required", "source": "official ArcaneMP Discord"})
    except IntegrationError as exc:
        print(f"ArcaneMP installed runtime status: not detected ({exc}).")
        status_rows.append({"name": "ArcaneMP runtime", "installed": "not detected", "available": "manual release check required", "status": "not installed", "source": "official ArcaneMP Discord"})
    installed_foundations = state.get("foundations_version") or "not installed"
    print(f"Foundations installed version: {installed_foundations}.")
    status_rows.append({"name": "HMP Foundations", "installed": installed_foundations, "available": "v" + foundations_catalog()["foundationsVersion"], "status": "pinned version" if installed_foundations != "not installed" else "not installed", "source": FOUNDATIONS_REPO})
    academy = academy_catalog()
    academy_state = read_state(root)
    print(f"Academy source pin: {academy['sourceCommit']}; installed source: {academy_state.get('academy_source_commit', 'not installed')}; published upstream releases: none; runtime compatibility: unverified.")
    status_rows.append({"name": "Eternal Academy RP", "installed": academy_state.get("academy_source_commit", "not installed"), "available": "no published releases", "status": "manual update review required", "source": ACADEMY_REPO})
    for resource_name, framework_name, pinned in (
        ("hmp-admin", "Foundations administration", "v" + foundations_catalog()["foundationsVersion"]),
        ("academy-admin", "Academy administration", academy["sourceCommit"]),
    ):
        resource_path = root / "resources" / resource_name
        if not resource_path.is_dir():
            resource_path = root / "foundations-disabled" / resource_name if resource_name.startswith("hmp-") else root / "academy-disabled" / resource_name
        installed = "not installed"
        if resource_path.is_dir():
            try:
                installed = str(load_manifest(resource_path).get("version", "version unknown"))
            except IntegrationError:
                installed = "manifest invalid"
        status_rows.append({"name": framework_name + " (" + resource_name + ")", "installed": installed, "available": pinned, "status": "framework compatibility still requires live validation", "source": "pinned framework source"})
    print("Academy source has no LICENSE file; installation requires separate operator authorization. The legacy hogwarts-rp resource is excluded; academy-management is blocked by its hard-coded administrator and missing whitelist dependencies.")
    catalog_version = foundations_catalog()["foundationsVersion"]
    try:
        release_list = api_json(f"https://api.github.com/repos/{FOUNDATIONS_REPO}/releases?per_page=100")
        released = {item.get("tag_name") for item in release_list if isinstance(item, dict) and not item.get("draft") and not item.get("prerelease")}
        supported = "v" + catalog_version
        if supported in released:
            foundations_release(supported)
            runtime_info = compatible_runtime_info(root)
            validate_foundations_compatibility(supported, runtime_info)
            print(f"Available verified Foundations release: {supported} (catalog and runtime checks pass; live API behavior remains unverified).")
        else:
            print(f"Available verified Foundations releases: none; the pinned catalog supports {supported}, which is not currently published as a stable release.")
        unsupported = sorted(tag for tag in released if isinstance(tag, str) and tag.startswith("v") and tag != supported)
        if unsupported:
            print("Other upstream tags are not offered because this template has no verified catalog for them: " + ", ".join(unsupported[:10]))
    except IntegrationError as exc:
        print(f"Foundations release status unavailable or incompatible: {exc}")
    print("ArcaneMP binaries are distributed by the official ArcaneMP Discord; this template does not download or redistribute them. Upload the official ZIP through AMP to install/update.")
    try:
        registry = resource_registry(root)
        registry_status = []
        for item in registry["resources"]:
            if item.get("sourceType") == "github":
                base = item["repositoryUrl"].rstrip("/").removesuffix(".git")
                owner_repo = base.removeprefix("https://github.com/")
                try:
                    repo_info = api_json(f"https://api.github.com/repos/{owner_repo}")
                    ref = item.get("ref") or repo_info.get("default_branch")
                    branch = api_json(f"https://api.github.com/repos/{owner_repo}/commits/{ref}")
                    try:
                        release = api_json(f"https://api.github.com/repos/{owner_repo}/releases/latest")
                        available = release.get("tag_name") or branch.get("sha", "unknown")
                        status = "release available for review; installation disabled"
                    except IntegrationError:
                        available = branch.get("sha", "unknown")
                        status = "newest selected-branch commit available for review; installation disabled"
                    installed = state.get("custom_resource_owners", {}).get(item["resourceName"], {}).get("installedCommit", "not installed")
                    print(f"Custom GitHub source {item['id']}: installed {installed}; latest release/selected ref {available}; {status}.")
                    registry_status.append({"name": item["id"], "installed": installed, "available": available, "status": status, "source": owner_repo, "latestCommit": branch.get("sha", "")})
                except IntegrationError as exc:
                    print(f"Custom GitHub source {item['id']}: update check failed ({exc}); remote install remains disabled.")
                    registry_status.append({"name": item["id"], "installed": "unknown", "available": "unknown", "status": "update check failed", "source": owner_repo})
            elif item.get("sourceType") == "uploaded":
                print(f"Custom uploaded source {item['id']}: installed source version is {state.get('custom_resource_owners', {}).get(item['resourceName'], {}).get('version', 'not installed')}; manual update check required.")
                registry_status.append({"name": item["id"], "installed": state.get("custom_resource_owners", {}).get(item["resourceName"], {}).get("version", "not installed"), "available": "manual check required", "status": "manual update required", "source": item.get("archivePath", "uploaded")})
        status_rows.extend(registry_status)
        write_status_report(root, status_rows)
    except IntegrationError as exc:
        print(f"Custom resource status unavailable: {exc}")


def update_action(root: Path, action: str) -> None:

    if action not in UPDATE_ACTIONS:
        raise IntegrationError(f"Unknown update operation {action!r}")
    prepare_directories(root)
    with operation_lock(root):
        recover_interrupted_update(root)
        require_server_stopped(root)
        if action in {"reconcile", "install-academy", "rollback-academy", "update-foundations", "rollback-foundations", "install-update-server", "rollback-server"}:
            validate_framework_selection()
        if action == "reconcile":
            reconcile(root)
        elif action == "check-updates":
            report_update_status(root)
        elif action == "check-database":
            cfg = check_database()
            print(f"Database validation completed for {cfg['database']} at {cfg['host']}:{cfg['port']}.")
        elif action == "backup-database":
            cfg = check_database()
            backup_before_update(root, cfg, force=True)
        elif action in {"check-custom-resources", "reconcile-custom-resources"}:
            registry = resource_registry(root)
            update_custom_resources(root, install=False)
            print(f"Custom resource registry check completed for {len(registry['resources'])} registration(s). Remote GitHub install/update is not enabled.")
        elif action == "install-uploaded-resources":
            if not flag("HMP_AMP_ENABLE_CUSTOM_RESOURCES", True):
                raise IntegrationError("Enable custom resources before installing an uploaded resource")
            if not flag("HMP_AMP_CUSTOM_RESOURCE_CODE_REVIEWED"):
                raise IntegrationError("Review the uploaded resource source and enable the AMP code-review confirmation before installing third-party code")
            update_custom_resources(root, install=True)
        elif action == "install-update-server":
            if flag("HMP_AMP_ENABLE_FOUNDATIONS") or academy_enabled():
                raise IntegrationError("Disable Foundations and Eternal Academy RP before replacing ArcaneMP. After import, start vanilla once to refresh runtime/API detection before re-enabling a framework.")
            archive = uploaded_server_archive(root)
            install_server_archive(root, archive)
        elif action == "rollback-server":
            if flag("HMP_AMP_ENABLE_FOUNDATIONS") or academy_enabled():
                raise IntegrationError("Disable Foundations and Eternal Academy RP before rolling back ArcaneMP; start vanilla once after rollback to refresh detected compatibility metadata.")
            rollback_server_runtime(root)
        elif action == "update-foundations":
            if not flag("HMP_AMP_ENABLE_FOUNDATIONS"):
                raise IntegrationError("Enable Foundations before choosing Update Foundations; the default vanilla mode has no framework update or database requirement.")
            runtime = compatible_runtime_info(root)
            tag = resolve_foundations_version(os.environ.get("HMP_AMP_FOUNDATIONS_VERSION", "auto"), runtime)
            # An update is a privileged framework operation even when no code
            # is currently installed (or SQL backup is disabled). Validate the
            # database first so AMP reports connectivity failures before any
            # pack files are changed.
            check_database()
            old_version = read_state(root).get("foundations_version")
            install_foundations(root, tag, update=True)
            gamemodes = requested_gamemode_resources()
            if gamemodes:
                install_gamemodes(root, tag, set(gamemodes), update=True)
            mode, selected = requested_foundation_resources()
            reconcile_resource_selection(root, mode, selected)
            reconcile_gamemode_selection(root, gamemodes)
            validate_resources(root, True, flag("HMP_AMP_ENABLE_CUSTOM_RESOURCES", True))
            print(f"Foundations update action completed: {old_version or 'unrecorded'} -> {tag}; resource selections and custom replacements were revalidated.")
        elif action == "rollback-foundations":
            rollback_foundations_code(root)
            validate_resources(root, True, flag("HMP_AMP_ENABLE_CUSTOM_RESOURCES", True))
            print("Foundations code rollback completed. Database migrations were not reversed; restore the matching SQL backup if required.")
        elif action == "check-academy":
            catalog = academy_catalog()
            selected = sorted(name for name in catalog["resources"] if flag(academy_env_name(name["name"])))
            print(f"Academy pin {catalog['sourceCommit']}; selected modules: {', '.join(item['name'] for item in selected) or 'none'}; runtime API compatibility is unverified and the upstream repository has no license or release metadata.")
            if flag("HMP_AMP_ENABLE_ACADEMY"):
                validate_framework_selection()
                requested_academy_resources()
        elif action == "install-academy":
            install_academy(root)
        elif action == "rollback-academy":
            rollback_academy(root)
            validate_resources(root, False, flag("HMP_AMP_ENABLE_CUSTOM_RESOURCES", True))


def reconcile(root: Path) -> None:
    prepare_directories(root)
    framework = validate_framework_selection()
    foundations_enabled = flag("HMP_AMP_ENABLE_FOUNDATIONS")
    academy_is_enabled = academy_enabled()
    archive = os.environ.get("HMP_AMP_IMPORT_ARCHIVE", "").strip()
    if archive:
        if foundations_enabled:
            raise IntegrationError("Disable Foundations before replacing ArcaneMP. After import, start vanilla once to refresh detected compatibility metadata, then re-enable Foundations.")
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
        print("Instance preparation completed: upload the official ArcaneMP server ZIP to uploads/ and set its instance-relative path in AMP before selecting Install / Update ArcaneMP. No runtime or resource files were changed.")
        return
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
    if academy_is_enabled:
        selected_academy = requested_academy_resources()
        sync_academy_state(root, True, selected_academy)
        validate_academy_resources(root, selected_academy)
        print(f"Academy status: {len(selected_academy)} selected module(s) from pinned commit {academy_catalog()['sourceCommit']}; static dependencies checked, ArcaneMP runtime compatibility remains unverified.")
    else:
        sync_academy_state(root, False)
        if framework == "academy":
            print("Academy selected but disabled; no Academy resources are activated. Enable Eternal Academy RP only after installation and validation.")
    validate_resources(root, foundations_enabled, flag("HMP_AMP_ENABLE_CUSTOM_RESOURCES", True))
    print("AMP ArcaneMP update reconciliation complete.")


def _run_server_process(root: Path) -> None:
    prepare_directories(root)
    binary = root / "ArcaneMPServer"
    if not binary.is_file() or binary.is_symlink():
        raise IntegrationError("ArcaneMPServer is missing. Upload and import the official Linux server archive with AMP Update.")
    if os.geteuid() == 0:
        raise IntegrationError("Refusing to run ArcaneMP as root. Run this AMP instance under its unprivileged instance account.")
    framework = validate_framework_selection()
    enabled = flag("HMP_AMP_ENABLE_FOUNDATIONS")
    custom_enabled = flag("HMP_AMP_ENABLE_CUSTOM_RESOURCES", True)
    sync_foundations_state(root, enabled)
    if academy_enabled():
        selected_academy = requested_academy_resources()
        sync_academy_state(root, True, selected_academy)
        validate_academy_resources(root, selected_academy)
    else:
        sync_academy_state(root, False)
    validate_resources(root, enabled, custom_enabled)
    database_enabled = enabled or flag("HMP_AMP_ENABLE_DATABASE_FOR_CUSTOM_RESOURCES")
    if database_enabled:
        state = read_state(root)
        if enabled:
            runtime = compatible_runtime_info(root)
            tag = cached_foundations_version(os.environ.get("HMP_AMP_FOUNDATIONS_VERSION", "auto"), runtime, state)
            print(f"Compatibility status: validated ArcaneMP {runtime['arcane_version']}, Foundations {tag}, MafiaHub Framework {runtime['mafiahub_framework_version']}, embedded Node.js {runtime['node_version']}.", flush=True)
        else:
            print("Database access for standalone custom resources is enabled; validating the private database endpoint.", flush=True)
        cfg = check_database()
        pending_backup = state.get("database_backup_pending") if enabled else None
        if pending_backup:
            backup_before_update(root, cfg)
            state["database_backup_pending"] = None
            state["last_database_backup_for_update"] = pending_backup
            write_state(root, state)
    update_server_config(root)
    os.chdir(root)
    env = os.environ.copy()
    if not database_enabled:
        for key in ("HMP_MYSQL_HOST", "HMP_MYSQL_PORT", "HMP_MYSQL_DATABASE", "HMP_MYSQL_USER", "HMP_MYSQL_PASSWORD", "HMP_ADMIN_BOOTSTRAP_SECRET"):
            env.pop(key, None)
    elif enabled:
        _mode, selected = requested_all_foundation_resources()
        validate_admin_bootstrap(selected)
        if "hmp-admin" not in selected:
            env.pop("HMP_ADMIN_BOOTSTRAP_SECRET", None)
        # Safe defaults from the upstream installation guidance. Operators can
        # still tighten policy in their dedicated resource configuration.
        env.setdefault("HMP_ADMIN_REQUIRE_VERIFIED", "true")
        env.setdefault("HMP_ADMIN_UNSAFE_ASSERTED_BANS", "false")
    else:
        env.pop("HMP_ADMIN_BOOTSTRAP_SECRET", None)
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


def run_server(root: Path) -> None:
    prepare_directories(root)
    with operation_lock(root):
        recover_interrupted_update(root)
        _run_server_process(root)


def require_unprivileged() -> None:
    """Reject all instance mutations and runtime launches when running as root."""
    if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
        raise IntegrationError("ArcaneMP AMP helper must run as the owning unprivileged AMP instance account, never as root")


def main() -> int:
    parser = argparse.ArgumentParser(description="ArcaneMP AMP Generic Module helper")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in ("reconcile", "run", "rollback"):
        sub = subparsers.add_parser(name)
        sub.add_argument("--root", required=True, type=Path)
        sub.add_argument("--setting", action="append", default=[], metavar="NAME=VALUE",
                         help="AMP update-time non-secret setting; only an explicit allowlist is accepted")
    update = subparsers.add_parser("update")
    update.add_argument("--root", required=True, type=Path)
    update.add_argument("--action", required=True, help="AMP UpdateAction value; validated after unresolved-token checks")
    update.add_argument("--setting", action="append", default=[], metavar="NAME=VALUE",
                        help="AMP update-time non-secret setting; only an explicit allowlist is accepted")
    args = parser.parse_args()
    try:
        require_unprivileged()
        validate_amp_substitutions(getattr(args, "action", None), args.setting)
        allowed = update_setting_allowlist()
        for pair in args.setting:
            name, separator, value = pair.partition("=")
            if not separator or name not in allowed:
                raise IntegrationError(f"Unsupported update setting {name!r}; secrets are never accepted as command-line settings")
            if len(value) > 4096 or "\x00" in value:
                raise IntegrationError(f"Update setting {name} is too long or contains a NUL byte")
            os.environ[name] = value
        validate_amp_substitutions(getattr(args, "action", None), args.setting)
        root = args.root.expanduser().resolve(strict=False)
        if args.command == "reconcile":
            update_action(root, "reconcile")
        elif args.command == "rollback":
            with operation_lock(root):
                recover_interrupted_update(root)
                require_server_stopped(root)
                rollback_foundations_code(root)
        elif args.command == "update":
            update_action(root, args.action)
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


