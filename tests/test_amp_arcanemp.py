import json
import hashlib
import os
import re
import stat
import subprocess
import shutil
import tempfile
import unittest
import zipfile
from io import BytesIO, StringIO
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import amp_arcanemp as amp


class ArchiveTests(unittest.TestCase):
    def fake_x64_elf(self, payload: bytes) -> bytes:
        return b"\x7fELF\x02\x01\x01" + (b"\x00" * 11) + b"\x3e\x00" + payload

    def make_server_zip(self, path: Path, names=None, version="1.15.1", commit="abcdef1", node_version="26.12.1"):
        names = names or ["server-linux/ArcaneMPServer", "server-linux/crashpad_handler", "server-linux/libnode.so.147"]
        with zipfile.ZipFile(path, "w") as archive:
            for name in names:
                base = Path(name).name
                payload = b"runtime"
                if base == "ArcaneMPServer":
                    payload = self.fake_x64_elf(f"prefix\x00{version}\x00{commit}\x00middle\x0044.1.1\x006cca59a3\x00".encode())
                elif base.startswith("libnode.so."):
                    payload = self.fake_x64_elf(f"v{node_version}\x00".encode())
                archive.writestr(name, payload)

    def test_imports_only_validated_linux_runtime_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "instance"
            root.mkdir()
            archive = root / "server.zip"
            self.make_server_zip(archive)
            amp.install_server_archive(root, archive)
            self.assertTrue((root / "ArcaneMPServer").is_file())
            self.assertTrue((root / "libnode.so.147").is_file())
            if os.name != "nt":
                self.assertEqual(0o700, (root / "ArcaneMPServer").stat().st_mode & 0o777)
                self.assertEqual(0o600, (root / "libnode.so.147").stat().st_mode & 0o777)
            amp.install_server_archive(root, archive)
            self.assertEqual("ArcaneMPServer", amp.read_state(root)["server_runtime_files"][0])

    def test_uploaded_runtime_checksum_is_enforced_when_supplied(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "instance"
            root.mkdir()
            archive = root / "server.zip"
            self.make_server_zip(archive)
            with patch.dict(os.environ, {"HMP_AMP_IMPORT_ARCHIVE_SHA256": "0" * 64}, clear=False):
                with self.assertRaisesRegex(amp.IntegrationError, "SHA-256 mismatch"):
                    amp.install_server_archive(root, archive)
            self.assertFalse((root / "ArcaneMPServer").exists())
            with patch.dict(os.environ, {"HMP_AMP_IMPORT_ARCHIVE_SHA256": hashlib.sha256(archive.read_bytes()).hexdigest()}, clear=False):
                amp.install_server_archive(root, archive)
            self.assertTrue((root / "ArcaneMPServer").is_file())

    def test_rejects_traversal_and_symlink_members(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "unsafe.zip"
            with zipfile.ZipFile(path, "w") as archive:
                for name in ["../escape", "server-linux/ArcaneMPServer", "server-linux/crashpad_handler", "server-linux/libnode.so.147"]:
                    archive.writestr(name, b"x")
                link = zipfile.ZipInfo("server-linux/linked")
                link.create_system = 3
                link.external_attr = (stat.S_IFLNK | 0o777) << 16
                archive.writestr(link, "../../outside")
            with zipfile.ZipFile(path) as archive:
                with self.assertRaises(amp.IntegrationError):
                    amp.server_archive_members(archive)

    def test_rejects_incomplete_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "partial.zip"
            self.make_server_zip(path, ["server-linux/ArcaneMPServer"])
            with zipfile.ZipFile(path) as archive:
                with self.assertRaises(amp.IntegrationError):
                    amp.server_archive_members(archive)

    def test_rejects_unexpected_executable_archive_members(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "unexpected.zip"
            with zipfile.ZipFile(path, "w") as archive:
                for name in ["server-linux/ArcaneMPServer", "server-linux/crashpad_handler", "server-linux/libnode.so.147"]:
                    archive.writestr(name, b"x")
                executable = zipfile.ZipInfo("server-linux/installer")
                executable.create_system = 3
                executable.external_attr = (stat.S_IFREG | 0o755) << 16
                archive.writestr(executable, b"do not execute")
            with zipfile.ZipFile(path) as archive:
                with self.assertRaisesRegex(amp.IntegrationError, "Unexpected executable"):
                    amp.server_archive_members(archive)

    def test_runtime_detection_crosschecks_api_candidate_and_embedded_node_version(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)

            (root / "ArcaneMPServer").write_bytes(self.fake_x64_elf(b"prefix\x001.15.1\x00b8ce055\x00middle\x0044.1.1\x006cca59a3\x00"))
            (root / "libnode.so.147").write_bytes(self.fake_x64_elf(b"v20.19.0\x00v26.12.1\x00"))
            detected = amp.detect_arcane_runtime(root)
            self.assertEqual(["1.15.1", "44.1.1"], detected["runtime_version_candidates"])
            self.assertEqual([{"version": "1.15.1", "commit": "b8ce055"}, {"version": "44.1.1", "commit": "6cca59a3"}], detected["runtime_builds"])
            self.assertEqual("26.12.1", detected["node_version"])

    def test_failed_import_keeps_preexisting_runtime(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "instance"
            root.mkdir()
            archive = root / "broken.zip"
            (root / "ArcaneMPServer").write_bytes(b"known-good")
            self.make_server_zip(archive)
            with patch("amp_arcanemp.shutil.copyfileobj", side_effect=OSError("fixture read failure")):
                with self.assertRaises(OSError):
                    amp.install_server_archive(root, archive)
            self.assertEqual(b"known-good", (root / "ArcaneMPServer").read_bytes())

    def test_runtime_install_failure_restores_previous_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "instance"
            root.mkdir()
            old_archive, new_archive = root / "old.zip", root / "new.zip"
            self.make_server_zip(old_archive, version="1.15.1")
            self.make_server_zip(new_archive, version="1.16.0", commit="defabcd", node_version="26.12.2")
            amp.install_server_archive(root, old_archive)
            old_hash = amp.detect_arcane_runtime(root)["runtime_sha256"]
            real_replace = amp.os.replace

            def fail_second_runtime_move(source, destination):
                if Path(source).name == "crashpad_handler" and Path(source).parent.name.startswith(".arcanemp-server-stage-"):
                    raise OSError("simulated interrupted executable swap")
                return real_replace(source, destination)

            with patch("amp_arcanemp.os.replace", side_effect=fail_second_runtime_move):
                with self.assertRaisesRegex(OSError, "simulated interrupted"):
                    amp.install_server_archive(root, new_archive)
            self.assertEqual(old_hash, amp.detect_arcane_runtime(root)["runtime_sha256"])
            self.assertFalse(amp.update_journal_path(root).exists())

    def test_runtime_rollback_and_repeated_import_preserve_prior_build(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "instance"
            root.mkdir()
            first, second = root / "first.zip", root / "second.zip"
            self.make_server_zip(first, version="1.15.1")
            self.make_server_zip(second, version="1.16.0", commit="defabcd", node_version="26.12.2")
            amp.install_server_archive(root, first)
            original = amp.detect_arcane_runtime(root)["runtime_sha256"]
            backup_count = len(list((root / "backups" / "arcanemp-runtime").iterdir()))
            amp.install_server_archive(root, first)
            self.assertEqual(backup_count, len(list((root / "backups" / "arcanemp-runtime").iterdir())))
            amp.install_server_archive(root, second)
            self.assertNotEqual(original, amp.detect_arcane_runtime(root)["runtime_sha256"])
            amp.rollback_server_runtime(root)
            self.assertEqual(original, amp.detect_arcane_runtime(root)["runtime_sha256"])

    def test_interrupted_runtime_install_recovers_previous_build(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "instance"
            root.mkdir()
            archive = root / "old.zip"
            self.make_server_zip(archive)
            amp.install_server_archive(root, archive)
            state = amp.read_state(root)
            backup = root / "backups" / "arcanemp-runtime" / "interrupted"
            backup.mkdir(parents=True)
            for name in state["server_runtime_files"]:
                (backup / name).write_bytes((root / name).read_bytes())
            for name in state["server_runtime_files"]:
                (root / name).write_bytes(b"partially installed")
            (root / "ArcaneMPServer").chmod(0o700)
            amp.atomic_json(amp.update_journal_path(root), {"kind": "arcane-runtime", "phase": "applying", "backup": str(backup.relative_to(root)), "new_files": state["server_runtime_files"], "old_files": state["server_runtime_files"], "state_before": state})
            amp.recover_interrupted_update(root)
            self.assertEqual("1.15.1", amp.detect_arcane_runtime(root)["runtime_version_candidates"][0])
            self.assertFalse(amp.update_journal_path(root).exists())

    def test_instance_operation_lock_rejects_concurrent_update(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with amp.operation_lock(root):
                with self.assertRaisesRegex(amp.IntegrationError, "operation is active"):
                    with amp.operation_lock(root):
                        pass

    def test_uploaded_archive_install_action_is_instance_scoped(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "instance"
            root.mkdir()
            archive = root / "uploads" / "server-linux.zip"
            archive.parent.mkdir()
            self.make_server_zip(archive)
            with patch.dict(os.environ, {"HMP_AMP_IMPORT_ARCHIVE": "uploads/server-linux.zip", "HMP_AMP_ENABLE_FOUNDATIONS": "0"}, clear=False):
                amp.update_action(root, "install-update-server")
            self.assertEqual("1.15.1", amp.detect_arcane_runtime(root)["runtime_version_candidates"][0])

    def test_uploaded_archive_action_rejects_path_outside_instance(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "instance"

            root.mkdir()
            outside_archive = Path(temp) / "server.zip"
            outside_archive.write_bytes(b"outside")
            with patch.dict(os.environ, {"HMP_AMP_IMPORT_ARCHIVE": "../server.zip", "HMP_AMP_ENABLE_FOUNDATIONS": "0"}, clear=False):
                with self.assertRaisesRegex(amp.IntegrationError, "inside this AMP instance"):
                    amp.update_action(root, "install-update-server")

    def test_reconcile_rejects_archive_path_outside_instance(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "instance"
            root.mkdir()
            with patch.dict(os.environ, {"HMP_AMP_IMPORT_ARCHIVE": "../outside.zip"}, clear=False):
                with self.assertRaisesRegex(amp.IntegrationError, "inside this AMP instance"):
                    amp.reconcile(root)


class ResourceAndConfigTests(unittest.TestCase):
    def write_resource(self, root: Path, name: str, deps=None):
        resource = root / "resources" / name
        resource.mkdir(parents=True)
        (resource / "package.json").write_text(json.dumps({
            "name": name,
            "version": "1.0.0",
            "mafiahub": {"serverScripts": [], "resourceDependencies": deps or []},
        }), encoding="utf-8")

    def test_vanilla_standalone_resource_needs_no_database(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_resource(root, "my-resource")
            amp.validate_resources(root, foundations_enabled=False, custom_enabled=True)

    def test_custom_resource_dependency_is_checked(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_resource(root, "my-resource", [{"name": "missing"}])
            with self.assertRaisesRegex(amp.IntegrationError, "missing resource"):
                amp.validate_resources(root, foundations_enabled=False, custom_enabled=True)

    def test_foundations_custom_mode_requires_core_and_checks_transitive_graph(self):
        catalog = amp.foundations_catalog()
        by_name = {resource["name"]: resource for resource in catalog["resources"]}
        with self.assertRaisesRegex(amp.IntegrationError, "requires the core resources"):
            amp.validate_catalog_selection({"hmp-admin": "official"}, by_name)
        with self.assertRaisesRegex(amp.IntegrationError, "depends on disabled resource"):
            amp.validate_catalog_selection({"hmp-mysql": "official", "hmp-lib": "official", "hmp-core": "official", "hmp-admin": "official"}, by_name)
        cyclic = json.loads(json.dumps(catalog))
        by_name = {resource["name"]: resource for resource in cyclic["resources"]}
        by_name["hmp-lib"]["dependencies"].append({"name": "hmp-core", "version": "0.12.0"})
        full = {name: "official" for name in by_name}
        with self.assertRaisesRegex(amp.IntegrationError, "dependency cycle"):
            amp.validate_catalog_selection(full, by_name)

    def test_custom_replacement_requires_instance_relative_source_and_contract(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            resource = root / "custom-replacements" / "hmp-lib"
            resource.mkdir(parents=True)
            official = amp.foundation_resource_map()["hmp-lib"]
            (resource / "package.json").write_text(json.dumps({"name": "hmp-lib", "version": "custom", "mafiahub": {"exports": official["exports"], "resourceDependencies": [], "serverScripts": [], "clientScripts": [], "files": []}}))
            values = {amp.selection_env_name(name): "1" for name in ("hmp-mysql", "hmp-lib", "hmp-core")}
            values["HMP_AMP_ENABLE_FOUNDATIONS"] = "1"
            values["HMP_AMP_FOUNDATIONS_MODE"] = "custom"
            values[amp.selection_env_name("hmp-lib", "REPLACEMENT")] = "custom-replacements/hmp-lib"
            with patch.dict(os.environ, values, clear=False):
                self.assertEqual({"hmp-lib"}, set(amp.replacement_sources(root)))
                values[amp.selection_env_name("hmp-lib", "REPLACEMENT")] = "../outside/hmp-lib"
            with patch.dict(os.environ, values, clear=False):
                with self.assertRaisesRegex(amp.IntegrationError, "instance-relative"):
                    amp.replacement_sources(root)

    def test_individual_resource_disable_and_reenable_preserves_resource_and_player_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            active = root / "resources"
            active.mkdir()
            self.populate_foundations(root, "0.12.0")
            (active / "hmp-admin" / "resource-data.json").write_text("keep-source")
            (root / "data").mkdir()
            (root / "data" / "player.sqlite").write_text("keep-player-data")
            selected = {name: "official" for name in ("hmp-mysql", "hmp-lib", "hmp-core")}
            amp.reconcile_resource_selection(root, "custom", selected)
            self.assertFalse((active / "hmp-admin").exists())
            self.assertEqual("keep-source", (root / "foundations-disabled" / "hmp-admin" / "resource-data.json").read_text())
            selected["hmp-admin"] = "official"
            amp.reconcile_resource_selection(root, "custom", selected)
            self.assertEqual("keep-source", (active / "hmp-admin" / "resource-data.json").read_text())
            self.assertEqual("keep-player-data", (root / "data" / "player.sqlite").read_text())

    def test_optional_gamemode_disable_and_reenable_preserves_code_and_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            resource = root / "resources" / "hmp-gauntlet"
            resource.mkdir(parents=True)
            (resource / "package.json").write_text(json.dumps({"name": "hmp-gauntlet", "version": "0.12.0", "mafiahub": {"serverScripts": [], "clientScripts": [], "resourceDependencies": []}}), encoding="utf-8")
            (resource / "sentinel").write_text("preserve-code", encoding="utf-8")
            (root / "data").mkdir()
            (root / "data" / "hmp-gauntlet.json").write_text("preserve-config", encoding="utf-8")
            amp.reconcile_gamemode_selection(root, {})
            self.assertEqual("preserve-code", (root / "foundations-disabled" / "hmp-gauntlet" / "sentinel").read_text())

            selected = {"hmp-gauntlet": "gamemode"}
            amp.write_state(root, {"managed_gamemodes": ["hmp-gauntlet"]})
            amp.reconcile_gamemode_selection(root, selected)
            self.assertEqual("preserve-code", (root / "resources" / "hmp-gauntlet" / "sentinel").read_text())
            self.assertEqual("preserve-config", (root / "data" / "hmp-gauntlet.json").read_text())

    def test_optional_gamemode_selection_checks_every_core_dependency(self):
        selected = {name: "official" for name in ("hmp-mysql", "hmp-lib", "hmp-core")}
        selected["hmp-gauntlet"] = "gamemode"
        with self.assertRaisesRegex(amp.IntegrationError, "depends on disabled resource hmp-activities"):
            amp.validate_catalog_selection(selected, amp.all_foundation_resource_map())

    def test_optional_gamemode_installer_refuses_unowned_resource(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "resources" / "hmp-gauntlet").mkdir(parents=True)
            (root / "resources" / "hmp-gauntlet" / "sentinel").write_text("keep")
            with self.assertRaisesRegex(amp.IntegrationError, "unowned gamemode"):
                amp.install_gamemodes(root, "v0.12.0", {"hmp-gauntlet"}, update=True)
            self.assertEqual("keep", (root / "resources" / "hmp-gauntlet" / "sentinel").read_text())

    def test_core_selection_does_not_corrupt_gamemode_ownership(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            resource = root / "resources" / "hmp-core"
            resource.mkdir(parents=True)
            (resource / "package.json").write_text(json.dumps({"name": "hmp-core", "version": "0.12.0", "mafiahub": {}}), encoding="utf-8")
            amp.write_state(root, {"managed_resources": ["hmp-core"], "managed_gamemodes": ["hmp-gauntlet"]})
            amp.reconcile_resource_selection(root, "custom", {"hmp-core": "official"})
            state = amp.read_state(root)
            self.assertEqual(["hmp-core"], state["managed_resources"])
            self.assertEqual(["hmp-gauntlet"], state["managed_gamemodes"])

    def test_database_validation_rejects_public_addresses_and_bad_values(self):
        values = {
            "HMP_MYSQL_HOST": "8.8.8.8",
            "HMP_MYSQL_PORT": "3306",
            "HMP_MYSQL_DATABASE": "hogwartsmp",
            "HMP_MYSQL_USER": "hogwartsmp",
            "HMP_MYSQL_PASSWORD": "secret",
        }
        with patch.dict(os.environ, values, clear=False):
            with self.assertRaisesRegex(amp.IntegrationError, "public address"):
                amp.validate_db_settings()
        values["HMP_MYSQL_HOST"] = "127.0.0.1"
        values["HMP_MYSQL_PORT"] = "70000"
        with patch.dict(os.environ, values, clear=False):
            with self.assertRaisesRegex(amp.IntegrationError, "port"):
                amp.validate_db_settings()

    def test_disabling_framework_parks_code_without_deleting_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "resources").mkdir()
            (root / "resources" / "hmp-mysql").mkdir()
            (root / "resources" / "hmp-core").mkdir()
            (root / "resources" / "hmp-mysql" / "sentinel").write_text("keep")
            (root / "data").mkdir()
            (root / "data" / "player.json").write_text("player")
            amp.write_state(root, {"managed_resources": ["hmp-mysql", "hmp-core"], "foundations_version": "v0.12.0"})
            amp.sync_foundations_state(root, enabled=False)
            self.assertFalse((root / "resources" / "hmp-mysql").exists())
            self.assertEqual("keep", (root / "foundations-disabled" / "hmp-mysql" / "sentinel").read_text())
            self.assertEqual("player", (root / "data" / "player.json").read_text())
            with patch.dict(os.environ, {"HMP_AMP_ENABLE_FOUNDATIONS": "1", "HMP_AMP_FOUNDATIONS_MODE": "custom"}, clear=False):
                amp.sync_foundations_state(root, enabled=True)
            self.assertEqual("keep", (root / "resources" / "hmp-mysql" / "sentinel").read_text())

    def test_disabling_foundations_parks_partial_manual_pack_and_reenables_it(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "resources" / "hmp-core").mkdir(parents=True)
            (root / "resources" / "hmp-core" / "sentinel").write_text("manual")
            (root / "resources" / "custom-one").mkdir()
            amp.sync_foundations_state(root, enabled=False)
            self.assertFalse((root / "resources" / "hmp-core").exists())
            self.assertEqual("manual", (root / "foundations-disabled" / "hmp-core" / "sentinel").read_text())
            self.assertTrue((root / "resources" / "custom-one").is_dir())
            with patch.dict(os.environ, {"HMP_AMP_ENABLE_FOUNDATIONS": "1", "HMP_AMP_FOUNDATIONS_MODE": "custom", amp.selection_env_name("hmp-core"): "1", amp.selection_env_name("hmp-mysql"): "1", amp.selection_env_name("hmp-lib"): "1"}, clear=False):
                amp.sync_foundations_state(root, enabled=True)
            self.assertEqual("manual", (root / "resources" / "hmp-core" / "sentinel").read_text())

    def test_foundations_toggle_collision_makes_no_partial_moves(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "resources" / "hmp-core").mkdir(parents=True)
            (root / "resources" / "hmp-mysql").mkdir()
            (root / "resources" / "hmp-core" / "sentinel").write_text("active")
            (root / "foundations-disabled" / "hmp-mysql").mkdir(parents=True)
            with self.assertRaisesRegex(amp.IntegrationError, "both active and parked copies"):
                amp.sync_foundations_state(root, enabled=False)
            self.assertTrue((root / "resources" / "hmp-core").is_dir())
            self.assertTrue((root / "resources" / "hmp-mysql").is_dir())

    def test_compatibility_check_reads_release_matrix_and_rejects_old_host(self):
        matrix = b"| HogwartsMP scripting host | `1.11` or newer | Supported |\n| MafiaHub Framework | `16.2.0` or newer | Supported |\n"
        runtime = {"arcane_version": "1.15.1", "mafiahub_framework_version": "16.2.0", "node_version": "26.12.1"}
        response = BytesIO(matrix)
        with patch("amp_arcanemp.urllib.request.urlopen", return_value=response):
            self.assertEqual("v0.12.0", amp.validate_foundations_compatibility("v0.12.0", runtime))

        response = BytesIO(matrix)
        runtime["arcane_version"] = "1.10.9"
        with patch("amp_arcanemp.urllib.request.urlopen", return_value=response):
            with self.assertRaisesRegex(amp.IntegrationError, "not listed as compatible"):
                amp.validate_foundations_compatibility("v0.12.0", runtime)

    def make_foundations_zip(self, version: str) -> bytes:
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            catalog = amp.foundations_catalog()
            for item in catalog["resources"]:
                name = item["name"]
                manifest = {"name": name, "version": version, "mafiahub": {
                    "priority": item["priority"], "exports": item["exports"],
                    "resourceDependencies": [{"name": dep["name"], "version": version} for dep in item["dependencies"]],
                    "serverScripts": item["serverScripts"], "clientScripts": item["clientScripts"],
                    "sharedScripts": item.get("sharedScripts", []), "files": item["files"],
                }}
                archive.writestr(f"hmp-foundations/resources/{name}/package.json", json.dumps(manifest))
                paths = set(item["serverScripts"] + item["clientScripts"] + item.get("sharedScripts", []))
                for pattern in item["files"]:
                    if "**" in pattern:
                        paths.add(pattern.replace("**", "fixture.bin"))
                    elif "*" in pattern:
                        paths.add(pattern.replace("*", "fixture.bin"))
                    else:
                        paths.add(pattern)
                for relative in paths:
                    archive.writestr(f"hmp-foundations/resources/{name}/{relative}", b"fixture")
            archive.writestr("hmp-foundations/examples/config/data/hmp-core.json", "{}")
        return buffer.getvalue()

    def populate_foundations(self, root: Path, version: str) -> None:
        for item in amp.foundations_catalog()["resources"]:
            name = item["name"]
            resource = root / "resources" / name
            resource.mkdir(parents=True, exist_ok=True)
            metadata = {"priority": item["priority"], "exports": item["exports"],
                        "resourceDependencies": [{"name": dep["name"], "version": version} for dep in item["dependencies"]],
                        "serverScripts": item["serverScripts"], "clientScripts": item["clientScripts"],
                        "sharedScripts": item.get("sharedScripts", []), "files": item["files"]}
            (resource / "package.json").write_text(json.dumps({"name": name, "version": version, "mafiahub": metadata}), encoding="utf-8")
            for relative in metadata["serverScripts"] + metadata["clientScripts"] + metadata["sharedScripts"]:
                path = resource / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("fixture", encoding="utf-8")
            for pattern in metadata["files"]:
                relative = pattern.replace("**", "fixture.bin").replace("*", "fixture.bin")
                path = resource / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("fixture", encoding="utf-8")

    def make_gamemode_zip(self, version: str = "0.12.0") -> bytes:
        buffer = BytesIO()
        catalog = amp.foundations_catalog()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("hmp-gamemodes/gamemodes.json", json.dumps({
                "schemaVersion": 1, "name": "hmp-gamemodes", "version": version,
                "requires": {"hogwarts-mp-foundations": version},
                "resources": [{"name": item["name"], "version": version} for item in catalog["gamemodes"]],
            }))
            for item in catalog["gamemodes"]:
                name = item["name"]
                manifest = {"name": name, "version": version, "mafiahub": {
                    "priority": item["priority"], "exports": item["exports"],
                    "resourceDependencies": item["dependencies"],
                    "serverScripts": item["serverScripts"], "clientScripts": item["clientScripts"],
                    "sharedScripts": item.get("sharedScripts", []), "files": item["files"],
                }}
                archive.writestr(f"hmp-gamemodes/resources/{name}/package.json", json.dumps(manifest))
                paths = set(item["serverScripts"] + item["clientScripts"] + item.get("sharedScripts", []))
                for pattern in item["files"]:
                    paths.add(pattern.replace("**", "fixture.bin").replace("*", "fixture.bin"))
                for relative in paths:
                    archive.writestr(f"hmp-gamemodes/resources/{name}/{relative}", b"fixture")
        return buffer.getvalue()

    def test_official_optional_gamemode_archive_is_manifest_and_version_checked(self):
        payload = self.make_gamemode_zip()
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp)
            with zipfile.ZipFile(BytesIO(payload)) as archive:
                self.assertEqual({"hmp-gauntlet", "hmp-quidditch"}, amp.extract_gamemode_pack(archive, stage, "v0.12.0"))
            self.assertTrue((stage / "hmp-gauntlet" / "dist" / "client.js").is_file())
            self.assertTrue((stage / "hmp-quidditch" / "dist" / "server.js").is_file())
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp)
            with zipfile.ZipFile(BytesIO(payload)) as archive:
                with self.assertRaisesRegex(amp.IntegrationError, "does not match"):
                    amp.extract_gamemode_pack(archive, stage, "v0.11.0")

    def test_foundations_update_preserves_custom_resource_and_code_rollback(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.populate_foundations(root, "0.11.0")
            (root / "resources" / "hmp-gauntlet").mkdir()
            (root / "resources" / "hmp-gauntlet" / "custom-sentinel").write_text("custom game code")
            self.write_resource(root, "custom-one")
            (root / "resources" / "custom-one" / "player-data.json").write_text("keep")
            amp.write_state(root, {"managed_resources": sorted(amp.FOUNDATION_RESOURCES), "foundations_version": "v0.11.0"})

            payload = self.make_foundations_zip("0.12.0")
            catalog = amp.foundations_catalog()
            import hashlib
            catalog["compatibility"]["releaseSha256"] = hashlib.sha256(payload).hexdigest()

            def fake_download(_url, destination, _limit):
                destination.write_bytes(payload)

            runtime = {"arcane_version":"1.15.1", "runtime_commit":"abcdef1", "runtime_sha256":"123", "node_version":"26.12.1", "mafiahub_framework_version":"16.2.0"}
            with patch.dict(os.environ, {"HMP_AMP_BACKUP_DATABASE": "0"}, clear=False), \
                 patch("amp_arcanemp.foundations_catalog", return_value=catalog), \
                 patch("amp_arcanemp.compatible_runtime_info", return_value=runtime), \
                 patch("amp_arcanemp.resolve_foundations_version", return_value="v0.12.0"), \
                 patch("amp_arcanemp.foundations_release", return_value=({"html_url": "https://example.invalid/release"}, {"browser_download_url": "https://example.invalid/pack.zip"})), \
                 patch("amp_arcanemp.check_database", return_value={"database": "hogwartsmp", "password": "secret", "host": "127.0.0.1", "port": "3306", "user": "hogwartsmp"}), \
                 patch("amp_arcanemp.backup_before_update"), patch("amp_arcanemp.download", side_effect=fake_download):
                amp.install_foundations(root, "v0.12.0", update=True)
            backups_after_first_update = len(amp.read_state(root)["foundations_code_backups"])
            amp.install_foundations(root, "v0.12.0", update=True)
            self.assertEqual(backups_after_first_update, len(amp.read_state(root)["foundations_code_backups"]), "repeated update must be idempotent")

            self.assertEqual("0.12.0", json.loads((root / "resources" / "hmp-core" / "package.json").read_text())["version"])
            self.assertEqual("{}", (root / "data" / "hmp-core.json").read_text())
            self.assertEqual("keep", (root / "resources" / "custom-one" / "player-data.json").read_text())
            self.assertEqual("custom game code", (root / "resources" / "hmp-gauntlet" / "custom-sentinel").read_text())
            amp.rollback_foundations_code(root)
            self.assertEqual("0.11.0", json.loads((root / "resources" / "hmp-core" / "package.json").read_text())["version"])
            self.assertEqual("v0.11.0", amp.read_state(root)["foundations_version"])
            self.assertEqual("keep", (root / "resources" / "custom-one" / "player-data.json").read_text())
            self.assertTrue(amp.read_state(root)["foundations_code_backups"])

    def test_foundations_update_preserves_disabled_selection_and_custom_replacement(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.populate_foundations(root, "0.11.0")
            parked_admin = root / "foundations-disabled" / "hmp-admin"
            parked_admin.parent.mkdir()
            (root / "resources" / "hmp-admin").rename(parked_admin)
            custom = root / "resources" / "hmp-inventory"
            manifest_path = custom / "package.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["version"] = "0.12.0"
            for dependency in manifest["mafiahub"]["resourceDependencies"]:
                dependency["version"] = "0.12.0"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            (custom / "operator-sentinel").write_text("keep custom code", encoding="utf-8")
            amp.write_state(root, {"managed_resources": sorted(amp.FOUNDATION_RESOURCES), "foundations_version": "v0.11.0",
                                   "selected_resources": ["hmp-core", "hmp-inventory"],
                                   "resource_modes": {"hmp-inventory": {"mode": "custom", "source": "custom-replacements/hmp-inventory"}}})
            payload = self.make_foundations_zip("0.12.0")
            catalog = amp.foundations_catalog()
            import hashlib
            catalog["compatibility"]["releaseSha256"] = hashlib.sha256(payload).hexdigest()

            def fake_download(_url, destination, _limit):
                destination.write_bytes(payload)

            runtime = {"arcane_version": "1.15.1", "runtime_commit": "abcdef1", "runtime_sha256": "123", "node_version": "26.12.1", "mafiahub_framework_version": "16.2.0"}
            with patch.dict(os.environ, {"HMP_AMP_BACKUP_DATABASE": "0"}, clear=False), \
                 patch("amp_arcanemp.foundations_catalog", return_value=catalog), \
                 patch("amp_arcanemp.compatible_runtime_info", return_value=runtime), \
                 patch("amp_arcanemp.resolve_foundations_version", return_value="v0.12.0"), \
                 patch("amp_arcanemp.foundations_release", return_value=({"html_url": "https://example.invalid/release"}, {"browser_download_url": "https://example.invalid/pack.zip", "size": len(payload)})), \
                 patch("amp_arcanemp.download", side_effect=fake_download):
                amp.install_foundations(root, "v0.12.0", update=True)
            self.assertEqual("0.12.0", json.loads((parked_admin / "package.json").read_text())["version"])
            self.assertEqual("keep custom code", (custom / "operator-sentinel").read_text())
            state = amp.read_state(root)
            self.assertEqual(["hmp-core", "hmp-inventory"], state["selected_resources"])
            self.assertEqual("custom", state["resource_modes"]["hmp-inventory"]["mode"])

    def test_foundations_database_backup_failure_leaves_resources_unchanged(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.populate_foundations(root, "0.11.0")
            amp.write_state(root, {"managed_resources": sorted(amp.FOUNDATION_RESOURCES), "foundations_version": "v0.11.0"})
            old_manifest = (root / "resources" / "hmp-core" / "package.json").read_bytes()
            payload = self.make_foundations_zip("0.12.0")
            catalog = amp.foundations_catalog()
            import hashlib
            catalog["compatibility"]["releaseSha256"] = hashlib.sha256(payload).hexdigest()

            def fake_download(_url, destination, _limit):
                destination.write_bytes(payload)

            runtime = {"arcane_version": "1.15.1", "runtime_commit": "abcdef1", "runtime_sha256": "123", "node_version": "26.12.1", "mafiahub_framework_version": "16.2.0"}
            with patch.dict(os.environ, {"HMP_AMP_BACKUP_DATABASE": "1"}, clear=False), \
                 patch("amp_arcanemp.shutil.which", return_value="/usr/bin/mysqldump"), \
                 patch("amp_arcanemp.foundations_catalog", return_value=catalog), \
                 patch("amp_arcanemp.compatible_runtime_info", return_value=runtime), \
                 patch("amp_arcanemp.resolve_foundations_version", return_value="v0.12.0"), \
                 patch("amp_arcanemp.foundations_release", return_value=({"html_url": "https://example.invalid/release"}, {"browser_download_url": "https://example.invalid/pack.zip", "size": len(payload)})), \
                 patch("amp_arcanemp.check_database", return_value={"database": "hogwartsmp", "password": "secret", "host": "127.0.0.1", "port": "3306", "user": "hogwartsmp"}), \
                 patch("amp_arcanemp.backup_before_update", side_effect=amp.IntegrationError("simulated SQL backup failure")), \
                 patch("amp_arcanemp.download", side_effect=fake_download):
                with self.assertRaisesRegex(amp.IntegrationError, "SQL backup failure"):
                    amp.install_foundations(root, "v0.12.0", update=True)
            self.assertEqual(old_manifest, (root / "resources" / "hmp-core" / "package.json").read_bytes())
            self.assertFalse(amp.update_journal_path(root).exists())


    def test_foundations_resource_swap_failure_recovers_previous_pack(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.populate_foundations(root, "0.11.0")
            amp.write_state(root, {"managed_resources": sorted(amp.FOUNDATION_RESOURCES), "foundations_version": "v0.11.0"})
            original = (root / "resources" / "hmp-core" / "package.json").read_bytes()
            payload = self.make_foundations_zip("0.12.0")
            catalog = amp.foundations_catalog()
            import hashlib
            catalog["compatibility"]["releaseSha256"] = hashlib.sha256(payload).hexdigest()

            def fake_download(_url, destination, _limit):
                destination.write_bytes(payload)

            runtime = {"arcane_version": "1.15.1", "runtime_commit": "abcdef1", "runtime_sha256": "123", "node_version": "26.12.1", "mafiahub_framework_version": "16.2.0"}
            real_replace = amp.os.replace

            def fail_after_old_code_is_backed_up(source, destination):
                if Path(source).parent.name.startswith("foundations-stage-") and Path(source).name == "hmp-core":
                    raise OSError("simulated resource swap failure")
                return real_replace(source, destination)

            with patch.dict(os.environ, {"HMP_AMP_BACKUP_DATABASE": "0"}, clear=False), \
                 patch("amp_arcanemp.foundations_catalog", return_value=catalog), \
                 patch("amp_arcanemp.compatible_runtime_info", return_value=runtime), \
                 patch("amp_arcanemp.resolve_foundations_version", return_value="v0.12.0"), \
                 patch("amp_arcanemp.foundations_release", return_value=({"html_url": "https://example.invalid/release"}, {"browser_download_url": "https://example.invalid/pack.zip", "size": len(payload)})), \
                 patch("amp_arcanemp.download", side_effect=fake_download), \
                 patch("amp_arcanemp.os.replace", side_effect=fail_after_old_code_is_backed_up):
                with self.assertRaisesRegex(OSError, "resource swap failure"):
                    amp.install_foundations(root, "v0.12.0", update=True)
            self.assertEqual(original, (root / "resources" / "hmp-core" / "package.json").read_bytes())
            self.assertEqual("v0.11.0", amp.read_state(root)["foundations_version"])
            self.assertFalse(amp.update_journal_path(root).exists())

    def test_update_foundations_action_refuses_unverified_runtime_version(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.dict(os.environ, {"HMP_AMP_ENABLE_FOUNDATIONS": "1", "HMP_AMP_FRAMEWORK_SELECTION": "foundations"}, clear=False), \
                 patch("amp_arcanemp.compatible_runtime_info", return_value={"arcane_version": "1.15.1", "runtime_sha256": "cached"}), \
                 patch("amp_arcanemp.resolve_foundations_version", side_effect=amp.IntegrationError("ArcaneMP host version is not supported")), \
                 patch("amp_arcanemp.install_foundations") as install:
                with self.assertRaisesRegex(amp.IntegrationError, "not supported"):
                    amp.update_action(root, "update-foundations")
                install.assert_not_called()

    def test_update_foundations_checks_database_before_mutating_resources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            runtime = {"arcane_version": "1.15.1", "runtime_sha256": "cached"}
            with patch.dict(os.environ, {"HMP_AMP_ENABLE_FOUNDATIONS": "1", "HMP_AMP_FRAMEWORK_SELECTION": "foundations"}, clear=False), \
                 patch("amp_arcanemp.compatible_runtime_info", return_value=runtime), \
                 patch("amp_arcanemp.resolve_foundations_version", return_value="v0.12.0"), \
                 patch("amp_arcanemp.check_database", side_effect=amp.IntegrationError("database unavailable")) as check_db, \
                 patch("amp_arcanemp.install_foundations") as install:
                with self.assertRaisesRegex(amp.IntegrationError, "database unavailable"):
                    amp.update_action(root, "update-foundations")
                check_db.assert_called_once_with()
                install.assert_not_called()

    def test_root_execution_is_rejected_for_instance_operations(self):
        with patch("amp_arcanemp.os.name", "posix"), \
             patch("amp_arcanemp.os.geteuid", return_value=0, create=True):
            with self.assertRaisesRegex(amp.IntegrationError, "never as root"):
                amp.require_unprivileged()

    def test_foundations_interrupted_swap_recovers_previous_resource_tree(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.populate_foundations(root, "0.11.0")
            original = (root / "resources" / "hmp-core" / "package.json").read_bytes()
            backup = root / "backups" / "interrupted-foundations"
            backup.mkdir(parents=True)
            shutil = __import__("shutil")
            shutil.copytree(root / "resources" / "hmp-core", backup / "hmp-core")
            (root / "resources" / "hmp-core" / "package.json").write_text("half-written")
            state = {"managed_resources": ["hmp-core"], "foundations_version": "v0.11.0"}
            amp.write_state(root, state)
            amp.atomic_json(amp.update_journal_path(root), {"kind": "foundations", "phase": "applying", "backup": str(backup.relative_to(root)),
                "entries": [{"name": "hmp-core", "location": "resources", "had_old": True}], "created_configs": [], "state_before": state})
            amp.recover_interrupted_update(root)
            self.assertEqual(original, (root / "resources" / "hmp-core" / "package.json").read_bytes())
            self.assertEqual("v0.11.0", amp.read_state(root)["foundations_version"])
            self.assertFalse(amp.update_journal_path(root).exists())


class TemplateTests(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "The published integration target is Linux; Windows subprocess auditing runs in Ubuntu CI.")
    def test_repository_does_not_track_runtime_binaries_or_private_data(self):
        tracked = subprocess.run(["git", "ls-files", "-z"], check=True, capture_output=True).stdout.split(b"\0")
        paths = [item.decode("utf-8", "strict") for item in tracked if item]
        prohibited_suffixes = {".zip", ".7z", ".tar", ".gz", ".exe", ".dll", ".so", ".sql", ".dump", ".bak"}
        prohibited_names = {".env", "server-linux.zip"}
        offenders = [path for path in paths if Path(path).name.lower() in prohibited_names
                     or Path(path).name.lower().startswith(".env.")
                     or Path(path).suffix.lower() in prohibited_suffixes]
        self.assertEqual([], offenders, f"Runtime archives, binaries, or private data must not be tracked: {offenders}")

    def test_every_repository_json_file_parses(self):
        files = sorted(Path(".").rglob("*.json"))
        self.assertTrue(files)

        for path in files:
            with self.subTest(path=str(path)):
                json.loads(path.read_text(encoding="utf-8"))

    def test_amp_manifests_are_valid_json_and_framework_is_off_by_default(self):
        repository = json.loads(Path("manifest.json").read_text(encoding="utf-8"))
        config = json.loads(Path("arcanempconfig.json").read_text(encoding="utf-8"))
        server = json.loads(Path("server.json").read_text(encoding="utf-8"))
        meta = json.loads(Path("arcanempmetaconfig.json").read_text(encoding="utf-8"))
        framework = [setting for setting in config if setting.get("FieldName") == "EnableFoundations"]
        self.assertTrue(framework)
        self.assertEqual("0", framework[0]["DefaultValue"])
        self.assertEqual("03 Framework", framework[0]["Category"])
        self.assertEqual("Foundation:extension:2", framework[0]["Subcategory"])
        categories = {setting.get("Category") for setting in config}
        self.assertEqual({"01 Getting Started", "02 Database", "03 Framework", "04 Arcane Admin", "05 Custom Resources"}, categories)
        self.assertEqual("01 Getting Started", next(setting["Category"] for setting in config))
        self.assertEqual("server.json", meta[0]["ConfigFile"])
        self.assertEqual("", repository["prefix"])
        self.assertEqual("f98d7fc7-0124-41b3-9884-04cdab15ad29", repository["id"])
        kvp = Path("arcanemp.kvp").read_text(encoding="utf-8")
        values = dict(line.split("=", 1) for line in kvp.splitlines() if "=" in line and not line.startswith("#"))
        self.assertEqual("Hogwarts Legacy MP", values["App.DisplayName"])
        self.assertEqual("Hogwarts Legacy MP", values["Meta.DisplayName"])
        self.assertEqual("489e2846-a995-4a2a-aed7-9aac1b1084b7", values["Meta.AppConfigId"])
        self.assertEqual("f98d7fc7-0124-41b3-9884-04cdab15ad29", repository["id"])
        self.assertEqual("Hogwarts Legacy MP", values["App.DisplayName"])
        self.assertEqual("Hogwarts Legacy MP", values["Meta.DisplayName"])
        for setting in config:
            param = setting.get("ParamFieldName")
            if param:
                self.assertIn(param, server)

    def test_foundation_latest_release_requires_a_compatible_catalog(self):
        runtime = {}
        with patch("amp_arcanemp.api_json", return_value={"tag_name": "v0.12.0"}) as api, \
             patch("amp_arcanemp.validate_foundations_compatibility") as validate:
            self.assertEqual("v0.12.0", amp.resolve_foundations_version("latest", runtime))
            api.assert_called_once_with("https://api.github.com/repos/arcane-mp/foundations/releases/latest")
            validate.assert_called_once_with("v0.12.0", runtime)
            api.return_value = {"tag_name": "v0.13.0"}
            with self.assertRaisesRegex(amp.IntegrationError, "requires a compatible resource catalog"):
                amp.resolve_foundations_version("latest", runtime)
            api.return_value = {"tag_name": "v0.12.0", "prerelease": True}
            with self.assertRaisesRegex(amp.IntegrationError, "no published stable"):
                amp.resolve_foundations_version("latest", runtime)

    def test_foundations_settings_use_one_framework_tab_and_preserve_controls(self):
        config = json.loads(Path("arcanempconfig.json").read_text(encoding="utf-8"))
        catalog = amp.foundations_catalog()
        foundation_settings = [setting for setting in config if setting["Category"] == "03 Framework" and setting.get("Subcategory", "").startswith("Foundation:")]
        self.assertTrue(foundation_settings)
        self.assertEqual({"Foundation:extension:2"}, {setting["Subcategory"] for setting in foundation_settings})
        master_toggle = next(setting for setting in foundation_settings if setting["FieldName"] == "EnableFoundations")
        self.assertEqual("Foundation:extension:2", master_toggle["Subcategory"])
        self.assertIs(master_toggle["Hidden"], True)
        self.assertEqual("0", master_toggle["DefaultValue"])

        expected_fields = {
            "EnableFoundations", "AutoInstallFoundations", "AutoUpdateFoundations",
            "FoundationsMode",
            "FoundationsVersion",
        }
        for resource in catalog["resources"]:
            slug = re.sub(r"[^A-Za-z0-9]", "_", resource["name"])
            expected_fields.update({f"Resource_{slug}_Enabled", f"Resource_{slug}_Replacement"})
        for gamemode in catalog["gamemodes"]:
            slug = re.sub(r"[^A-Za-z0-9]", "_", gamemode["name"])
            expected_fields.add(f"Gamemode_{slug}_Enabled")
        self.assertEqual(expected_fields, {setting["FieldName"] for setting in foundation_settings})

        for setting in foundation_settings:
            self.assertIsInstance(setting["Order"], int)
            self.assertNotIn("VisibleWhen", setting)
            self.assertNotIn("Collapsible", setting)

        by_name = {setting["FieldName"]: setting for setting in foundation_settings}
        expected_defaults = {
            "EnableFoundations": "0", "AutoInstallFoundations": "0", "AutoUpdateFoundations": "0",
            "FoundationsMode": "full",
            "FoundationsVersion": "auto",
        }
        for field_name, default_value in expected_defaults.items():
            self.assertEqual(default_value, by_name[field_name]["DefaultValue"], field_name)
        self.assertEqual("Foundation:extension:2", by_name["AutoUpdateFoundations"]["Subcategory"])
        self.assertEqual("Foundation:extension:2", by_name["FoundationsVersion"]["Subcategory"])
        by_all_names = {setting["FieldName"]: setting for setting in config}
        self.assertEqual("03 Framework", by_all_names["EnableCustomResources"]["Category"])
        self.assertEqual("0", by_all_names["EnableCustomResources"]["DefaultValue"])
        for setting in foundation_settings:
            if setting["FieldName"].endswith("_Replacement"):
                self.assertEqual("", setting["DefaultValue"], setting["FieldName"])

    def test_getting_started_fields_order_mappings_and_safe_migration(self):
        config = json.loads(Path("arcanempconfig.json").read_text(encoding="utf-8"))
        first_category = next(setting["Category"] for setting in config)
        self.assertEqual("01 Getting Started", first_category)
        fields = [item for item in config if item["Category"] == "01 Getting Started"]
        self.assertEqual({"ImportArchivePath", "ImportArchiveSHA256", "ServerHost", "MaxPlayers", "ServerToken", "JoinPassword", "ApplyServerSettings", "UpdateAction", "PackageSecret", "FactoryResetConfirmation"}, {item["FieldName"] for item in fields})
        self.assertEqual("vanilla", next(item["DefaultValue"] for item in config if item["FieldName"] == "FrameworkSelection"))
        for item in fields:
            self.assertEqual("General:settings:1", item["Subcategory"], item["FieldName"])
        self.assertEqual("uploads/server-linux.zip", next(item["DefaultValue"] for item in fields if item["FieldName"] == "ImportArchivePath"))
        self.assertEqual("MafiaHub Listing — Masterlist / Server Push Key", next(item["DisplayName"] for item in fields if item["FieldName"] == "ServerToken"))
        token = next(item for item in fields if item["FieldName"] == "ServerToken")
        self.assertIn("server-token", token["Description"])
        self.assertIn("package-secret", token["Description"])
        self.assertEqual("03 Framework", next(item["Category"] for item in config if item["FieldName"] == "EnableCustomResources"))
        self.assertEqual("1", next(item["DefaultValue"] for item in config if item["FieldName"] == "ApplyServerSettings"))
        self.assertEqual(len({item["FieldName"] for item in config}), len(config))

    def test_academy_catalog_controls_pin_and_audit_blocks(self):
        catalog = amp.academy_catalog()
        config = json.loads(Path("arcanempconfig.json").read_text(encoding="utf-8"))
        self.assertEqual(30, len(catalog["resources"]))
        self.assertRegex(catalog["sourceCommit"], r"^[0-9a-f]{40}$")
        self.assertRegex(catalog["licenseStatus"], r"(?i)no license")
        self.assertEqual(["hogwarts-rp"], catalog["legacyResources"])
        self.assertTrue(catalog["resources"])
        self.assertTrue(catalog["blockedResources"]["academy-management"])
        self.assertNotIn("hogwarts-rp", {item["name"] for item in catalog["resources"]})
        settings = {item["FieldName"]: item for item in config if item["Category"] == "03 Framework" and item.get("Subcategory", "").startswith("Academy:")}
        for resource in catalog["resources"]:
            slug = resource["name"].replace("-", "_")
            enabled = settings[f"AcademyResource_{slug}_Enabled"]
            replacement = settings[f"AcademyResource_{slug}_Replacement"]
            self.assertEqual("0", enabled["DefaultValue"])
            self.assertTrue(enabled["Description"])
            self.assertEqual("", replacement["DefaultValue"])
            self.assertEqual("03 Framework", enabled["Category"])
        update = next(item for item in config if item["FieldName"] == "UpdateAction")
        self.assertEqual("Academy — Install", update["EnumValues"]["install-academy"])
        self.assertEqual("Academy — Rollback", update["EnumValues"]["rollback-academy"])

    def test_academy_framework_selection_dependencies_and_legacy_conflicts_fail_closed(self):
        self.assertEqual("vanilla", amp.validate_framework_selection())
        with patch.dict(os.environ, {"HMP_AMP_ENABLE_FOUNDATIONS": "1"}, clear=True):
            with self.assertRaisesRegex(amp.IntegrationError, "Select that same framework"):
                amp.validate_framework_selection()
        with patch.dict(os.environ, {"HMP_AMP_ENABLE_FOUNDATIONS": "1", "HMP_AMP_FRAMEWORK_SELECTION": "foundations", "HMP_AMP_ENABLE_ACADEMY": "1"}, clear=True):
            with self.assertRaisesRegex(amp.IntegrationError, "Migration required"):
                amp.validate_framework_selection()
        with patch.dict(os.environ, {"HMP_AMP_ENABLE_ACADEMY": "1", "HMP_AMP_FRAMEWORK_SELECTION": "academy", "HMP_AMP_ACADEMY_SOURCE_AUTHORIZED": "0"}, clear=True):
            with self.assertRaisesRegex(amp.IntegrationError, "separate authorization"):
                amp.validate_framework_selection()
        values = {"HMP_AMP_ENABLE_ACADEMY": "1", "HMP_AMP_FRAMEWORK_SELECTION": "academy", "HMP_AMP_ACADEMY_SOURCE_AUTHORIZED": "1", amp.academy_env_name("academy-actions"): "1"}
        with patch.dict(os.environ, values, clear=True):
            with self.assertRaisesRegex(amp.IntegrationError, "depends on disabled Academy resources"):
                amp.requested_academy_resources()
        with patch.dict(os.environ, {**values, amp.academy_env_name("academy-management"): "1"}, clear=False):
            with self.assertRaisesRegex(amp.IntegrationError, "Unsafe upstream Academy"):
                amp.requested_academy_resources()

    def test_academy_archive_excludes_data_and_rejects_unsafe_paths(self):
        commit = amp.academy_catalog()["sourceCommit"]
        selected = {"academy-ui"}
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp)
            archive_data = BytesIO()
            with zipfile.ZipFile(archive_data, "w") as archive:
                prefix = f"ArcaneMP-Academy-{commit}/resources/academy-ui/"
                archive.writestr(prefix + "package.json", json.dumps({"name": "academy-ui", "version": "1.0.0", "mafiahub": {"clientScripts": ["client/main.js"], "files": ["ui/**"]}}))
                archive.writestr(prefix + "client/main.js", "// client")
                archive.writestr(prefix + "ui/index.html", "<body></body>")
                archive.writestr(prefix + "data/player.json", '{"private":true}')
                archive.writestr(f"ArcaneMP-Academy-{commit}/server/data/profile.json", '{"private":true}')
            archive_data.seek(0)
            with zipfile.ZipFile(archive_data) as archive:
                amp.academy_archive_resources(archive, selected, stage)
            self.assertTrue((stage / "academy-ui" / "client/main.js").is_file())
            self.assertFalse((stage / "academy-ui" / "data/player.json").exists())
            self.assertFalse((stage / "server/data/profile.json").exists())
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp)
            archive_data = BytesIO()
            with zipfile.ZipFile(archive_data, "w") as archive:
                archive.writestr(f"ArcaneMP-Academy-{commit}/resources/academy-ui/../../evil.js", "bad")
            archive_data.seek(0)
            with zipfile.ZipFile(archive_data) as archive, self.assertRaisesRegex(amp.IntegrationError, "Unsafe ZIP path"):
                amp.academy_archive_resources(archive, selected, stage)

    def test_academy_custom_replacement_must_be_scoped_and_declare_contract(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            replacement = root / "custom-replacements" / "academy-ui"
            (replacement / "client").mkdir(parents=True)
            (replacement / "ui").mkdir()
            (replacement / "client/main.js").write_text("// ui")
            (replacement / "ui/index.html").write_text("<body></body>")
            (replacement / "package.json").write_text(json.dumps({"name":"academy-ui", "version":"custom", "mafiahub":{"exports":["openUi"], "clientScripts":["client/main.js"], "files":["ui/**"], "resourceDependencies":[]}}))
            values={"HMP_AMP_ACADEMY_ACADEMY_UI_REPLACEMENT":"custom-replacements/academy-ui"}
            with patch.dict(os.environ, values, clear=False):
                self.assertEqual(replacement, amp.academy_replacement_sources(root, {"academy-ui"})["academy-ui"])
            with patch.dict(os.environ, {"HMP_AMP_ACADEMY_ACADEMY_UI_REPLACEMENT":"../outside"}, clear=False):
                with self.assertRaisesRegex(amp.IntegrationError, "instance-relative"):
                    amp.academy_replacement_sources(root, {"academy-ui"})
            (replacement / "package.json").write_text(json.dumps({"name":"academy-ui", "version":"custom", "mafiahub":{"clientScripts":["client/main.js"], "files":["ui/**"]}}))
            with patch.dict(os.environ, values, clear=False):
                with self.assertRaisesRegex(amp.IntegrationError, "mafiahub.exports"):
                    amp.academy_replacement_sources(root, {"academy-ui"})

    def test_academy_disable_and_rollback_keep_player_data_and_custom_json(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            resource = root / "resources" / "academy-ui"
            (resource / "data").mkdir(parents=True)
            (resource / "package.json").write_text(json.dumps({"name": "academy-ui", "version": "1.0.0", "mafiahub": {}}))
            (resource / "client.js").write_text("original code")
            (resource / "data" / "players.json").write_text("old players")
            (resource / "settings.json").write_text("old settings")
            amp.write_state(root, {"academy_managed_resources": ["academy-ui"], "academy_source_commit": amp.academy_catalog()["sourceCommit"], "academy_resource_selection": ["academy-ui"]})
            snapshot = amp.snapshot_academy_resources(root)
            (resource / "client.js").write_text("new code")
            (resource / "data" / "players.json").write_text("new players")
            (resource / "settings.json").write_text("new settings")
            amp.rollback_academy(root)
            restored = root / "resources" / "academy-ui"
            self.assertEqual("original code", (restored / "client.js").read_text())
            self.assertEqual("new players", (restored / "data" / "players.json").read_text())
            self.assertEqual("new settings", (restored / "settings.json").read_text())
            with patch.dict(os.environ, {}, clear=False):
                amp.sync_academy_state(root, False)
            self.assertFalse(restored.exists())
            parked = root / "academy-disabled" / "academy-ui"
            self.assertEqual("new players", (parked / "data" / "players.json").read_text())
            self.assertTrue(snapshot.is_dir())

    def test_academy_install_update_failure_restores_previous_resource_code_and_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            root.mkdir(exist_ok=True)
            (root / "ArcaneMPServer").write_bytes(b"server runtime fixture")
            values={"HMP_AMP_ENABLE_ACADEMY":"1", "HMP_AMP_FRAMEWORK_SELECTION":"academy", "HMP_AMP_ACADEMY_SOURCE_AUTHORIZED":"1", "HMP_AMP_ACADEMY_VERSION":amp.academy_catalog()["sourceCommit"], amp.academy_env_name("academy-ui"):"1"}
            def make_download(content):
                def fake_download(_url, destination, _limit):
                    with zipfile.ZipFile(destination, "w") as archive:
                        prefix=f"ArcaneMP-Academy-{amp.academy_catalog()['sourceCommit']}/resources/academy-ui/"
                        archive.writestr(prefix+"package.json", json.dumps({"name":"academy-ui", "version":"1.0.0", "mafiahub":{"clientScripts":["client/main.js"], "files":["ui/**"]}}))
                        archive.writestr(prefix+"client/main.js", content)
                        archive.writestr(prefix+"ui/index.html", "<body></body>")
                return fake_download
            with patch("amp_arcanemp.latest_academy_release", return_value=("V.0.0.1", amp.academy_catalog()["sourceCommit"])), patch.dict(os.environ, values, clear=False), patch("amp_arcanemp.check_disk_space"), patch("amp_arcanemp.download", side_effect=make_download("first")):
                amp.install_academy(root)
            resource=root / "resources" / "academy-ui"
            (resource / "data").mkdir()
            (resource / "data/player.json").write_text("player record")
            original=(resource / "client/main.js").read_text()
            real_replace=amp.os.replace
            with patch("amp_arcanemp.latest_academy_release", return_value=("V.0.0.1", amp.academy_catalog()["sourceCommit"])), patch.dict(os.environ, values, clear=False), patch("amp_arcanemp.download") as download_again:
                amp.install_academy(root)
            download_again.assert_not_called()
            self.assertEqual(original, (resource / "client/main.js").read_text())
            self.assertEqual("player record", (resource / "data/player.json").read_text())
            self.assertFalse(amp.update_journal_path(root).exists())
            self.assertFalse(any((root / "resource-manager/staging").glob("academy-stage-*")))

    def test_database_setup_category_preserves_database_identifiers_and_hmp_mysql_resource(self):
        config = json.loads(Path("arcanempconfig.json").read_text(encoding="utf-8"))
        db_settings = [item for item in config if item["Category"] == "02 Database"]
        self.assertEqual(1, len({item["Category"] for item in db_settings}))
        self.assertEqual({
            "DatabaseHost", "DatabasePort", "DatabaseName", "DatabaseUsername",
            "DatabasePassword", "BackupDatabaseBeforeUpdates", "EnableDatabaseForCustomResources",
        }, {item["FieldName"] for item in db_settings})
        by_name = {item["FieldName"]: item for item in config}
        self.assertEqual("127.0.0.1", by_name["DatabaseHost"]["DefaultValue"])
        self.assertEqual("3306", by_name["DatabasePort"]["DefaultValue"])
        self.assertEqual("hogwartsmp", by_name["DatabaseName"]["DefaultValue"])
        self.assertEqual("hogwartsmp", by_name["DatabaseUsername"]["DefaultValue"])
        self.assertEqual("", by_name["DatabasePassword"]["DefaultValue"])
        self.assertEqual("1", by_name["BackupDatabaseBeforeUpdates"]["DefaultValue"])
        self.assertEqual("0", by_name["EnableDatabaseForCustomResources"]["DefaultValue"])
        self.assertEqual("03 Framework", by_name["Resource_hmp_mysql_Enabled"]["Category"])
        self.assertEqual("Foundation:extension:2", by_name["Resource_hmp_mysql_Enabled"]["Subcategory"])

    def test_database_setup_controls_are_mapped_and_update_operation_is_available(self):
        config = json.loads(Path("arcanempconfig.json").read_text(encoding="utf-8"))
        update = next(item for item in config if item["FieldName"] == "UpdateAction")
        self.assertEqual("Database — Validate Connection", update["EnumValues"]["check-database"])
        self.assertEqual("Database — Back Up", update["EnumValues"]["backup-database"])
        self.assertIn("HMP_AMP_ENABLE_DATABASE_FOR_CUSTOM_RESOURCES", amp.update_setting_allowlist())
        self.assertEqual("EnableDatabaseForCustomResources", amp.amp_setting_field_map()["HMP_AMP_ENABLE_DATABASE_FOR_CUSTOM_RESOURCES"])

    def test_repository_refresh_metadata_is_internally_consistent(self):
        """Guard repository identity and the files AMP needs to refresh a template.

        This validates our published metadata only. AMP's internal existing-instance
        repository lookup is not part of this repository and cannot be simulated here.
        """
        repository = json.loads(Path("manifest.json").read_text(encoding="utf-8"))
        values = dict(
            line.split("=", 1)
            for line in Path("arcanemp.kvp").read_text(encoding="utf-8").splitlines()
            if "=" in line and not line.startswith("#")
        )

        self.assertEqual("f98d7fc7-0124-41b3-9884-04cdab15ad29", repository["id"])
        self.assertEqual("https://github.com/procoder-uk/ArcaneMP-AMP.git", repository["origin"])
        self.assertEqual("https://github.com/procoder-uk/ArcaneMP-AMP", repository["url"])
        self.assertEqual("", repository["prefix"])

        # The fetched cache name observed on AMP is owner-repo-branch. This
        # guards our expected source identity, not AMP's internal lookup code.
        repo_slug = repository["origin"].removeprefix("https://github.com/").removesuffix(".git").replace("/", "-")
        expected_source = f"{repo_slug}-main"
        self.assertEqual("procoder-uk-ArcaneMP-AMP-main", expected_source)
        self.assertNotIn("--main", expected_source)
        self.assertEqual("489e2846-a995-4a2a-aed7-9aac1b1084b7", values["Meta.AppConfigId"])
        self.assertEqual("arcanempconfig.json", values["Meta.ConfigManifest"])
        self.assertEqual("arcanempmetaconfig.json", values["Meta.MetaConfigManifest"])
        self.assertEqual("arcanemp.kvp", values["Meta.ConfigRoot"])
        for filename in (values["Meta.ConfigManifest"], values["Meta.MetaConfigManifest"], values["Meta.ConfigRoot"]):
            self.assertTrue(Path(filename).is_file(), f"AMP refresh source file is missing: {filename}")

    def test_foundations_resource_controls_match_all_upstream_catalog_entries(self):
        catalog = amp.foundations_catalog()
        config = json.loads(Path("arcanempconfig.json").read_text(encoding="utf-8"))
        kvp = Path("arcanemp.kvp").read_text(encoding="utf-8")
        values = dict(line.split("=", 1) for line in kvp.splitlines() if "=" in line and not line.startswith("#"))
        environment = json.loads(values["App.EnvironmentVariables"])
        self.assertEqual(30, len(catalog["resources"]))
        names = {entry["name"] for entry in catalog["resources"]}
        for name in names:
            slug = re.sub(r"[^A-Za-z0-9]", "_", name)
            toggle = next(setting for setting in config if setting["FieldName"] == f"Resource_{slug}_Enabled")
            replacement = next(setting for setting in config if setting["FieldName"] == f"Resource_{slug}_Replacement")
            self.assertTrue(toggle["Description"])
            self.assertTrue(replacement["Description"])
            self.assertIn(f"HMP_AMP_RESOURCE_{slug.upper()}_ENABLED", environment)
            self.assertIn(f"HMP_AMP_RESOURCE_{slug.upper()}_REPLACEMENT", environment)
        gamemodes = {entry["name"]: entry for entry in catalog["gamemodes"]}
        self.assertEqual({"hmp-gauntlet", "hmp-quidditch"}, set(gamemodes))
        for name, resource in gamemodes.items():
            slug = re.sub(r"[^A-Za-z0-9]", "_", name)
            toggle = next(setting for setting in config if setting["FieldName"] == f"Gamemode_{slug}_Enabled")
            self.assertTrue(resource["description"])
            self.assertEqual("0", toggle["DefaultValue"])
            self.assertIn(f"HMP_AMP_GAMEMODE_{slug.upper()}_ENABLED", environment)
        defaults = {setting["FieldName"]: setting["DefaultValue"] for setting in config if setting["FieldName"].endswith("_Enabled")}
        enabled_by_default = {key for key, value in defaults.items() if value == "1"}
        self.assertEqual({"Resource_hmp_mysql_Enabled", "Resource_hmp_lib_Enabled", "Resource_hmp_core_Enabled"}, enabled_by_default)

    def test_all_required_amp_metadata_is_present_and_valid(self):
        kvp = Path("arcanemp.kvp").read_text(encoding="utf-8")
        pairs = [line.split("=", 1) for line in kvp.splitlines() if "=" in line and not line.startswith("#")]
        values = dict(pairs)
        mandatory = {
            "Meta.DisplayName", "Meta.Description", "Meta.OS", "Meta.Author", "Meta.URL",
            "Meta.DisplayImageSource", "Meta.ConfigManifest", "Meta.MetaConfigManifest",
            "Meta.ConfigRoot", "Meta.AppConfigId",
        }
        self.assertTrue(mandatory <= values.keys(), f"Missing AMP metadata: {sorted(mandatory - values.keys())}")
        self.assertEqual("Linux", values["Meta.OS"])
        self.assertEqual("x86_64", values["Meta.Arch"])
        self.assertEqual("2.8.0.10", values["Meta.MinAMPVersion"])
        self.assertRegex(values["Meta.DisplayImageSource"], r"^(?:steam:\d+|url:https://\S+|none:)$")
        self.assertTrue(values["Meta.Description"].strip())
        self.assertRegex(values["Meta.AppConfigId"], r"^[0-9a-fA-F-]{36}$")

    def test_amp_settings_categories_and_field_ids_are_selector_safe_and_unique(self):
        config = json.loads(Path("arcanempconfig.json").read_text(encoding="utf-8"))
        categories = {setting.get("Category") for setting in config}
        self.assertNotIn(None, categories)
        for category in categories:
            with self.subTest(category=category):
                self.assertRegex(category, r"^[A-Za-z0-9 ]+$", "AMP category names must contain only ASCII letters, numbers, and spaces")
        category_ids = [re.sub(r"\s+", "", category) for category in categories]
        self.assertEqual(len(category_ids), len(set(category_ids)), "AMP category IDs collide after whitespace removal")
        field_names = [setting["FieldName"] for setting in config]
        self.assertEqual(len(field_names), len(set(field_names)), "AMP FieldName identifiers must be unique")
        for field_name in field_names:
            with self.subTest(field_name=field_name):
                self.assertRegex(field_name, r"^[A-Za-z0-9_]+$", "AMP FieldName identifiers must be safe for generated selectors")

    def test_embedded_amp_json_values_are_valid(self):
        kvp = Path("arcanemp.kvp").read_text(encoding="utf-8")
        pairs = [line.split("=", 1) for line in kvp.splitlines() if "=" in line and not line.startswith("#")]
        keys = [key for key, _value in pairs]
        self.assertEqual(len(keys), len(set(keys)), "KVP template must not repeat keys")
        values = dict(pairs)
        environment = json.loads(values["App.EnvironmentVariables"])
        ports = json.loads(Path("arcanempports.json").read_text(encoding="utf-8"))
        update_sources = json.loads(Path("arcanempupdates.json").read_text(encoding="utf-8"))
        self.assertIn("HMP_MYSQL_PASSWORD", environment)
        self.assertIn("HMP_AMP_IMPORT_ARCHIVE_SHA256", environment)
        self.assertEqual(5, len(update_sources))
        self.assertEqual("FetchURL", update_sources[0]["UpdateSource"])
        self.assertEqual("Both", ports[0]["Protocol"])
        self.assertEqual("ServerPort", ports[0]["Ref"])
        self.assertIn("{{$ServerPort}}", values["App.EnvironmentVariables"])
        self.assertEqual("arcanemp.kvp", values["Meta.ConfigRoot"])
        self.assertEqual("2.8.0.10", values["Meta.MinAMPVersion"])
        self.assertEqual(["FetchURL"] * 4, [entry["UpdateSource"] for entry in update_sources[:4]])
        source_refs = [entry["UpdateSourceData"].split("/")[-2] for entry in update_sources[:4]]
        self.assertEqual(1, len(set(source_refs)))
        self.assertRegex(source_refs[0], r"^[0-9a-f]{40}$")
        update_args = update_sources[-1]["UpdateSourceArgs"]
        self.assertIn("HMP_AMP_FOUNDATIONS_MODE", update_args)
        self.assertIn("HMP_AMP_RESOURCE_HMP_CORE_ENABLED", update_args)
        self.assertIn("HMP_AMP_ENABLE_DATABASE_FOR_CUSTOM_RESOURCES={{EnableDatabaseForCustomResources}}", update_args)

        self.assertIn("HMP_AMP_IMPORT_ARCHIVE_SHA256={{ImportArchiveSHA256}}", update_args)
        self.assertNotIn("HMP_MYSQL_PASSWORD", update_args)
        self.assertNotIn("HMP_ADMIN_BOOTSTRAP_SECRET", update_args)
        academy = json.loads(Path("academy-resources.json").read_text(encoding="utf-8"))
        academy_source = update_sources[3]["UpdateSourceData"]
        self.assertTrue(academy_source.endswith("/academy-resources.json"))
        self.assertIn("raw.githubusercontent.com/procoder-uk/ArcaneMP-AMP/", academy_source)
        self.assertTrue(academy["sourceUrl"].endswith(f"/{academy['sourceCommit']}.zip"))
        self.assertIn("HMP_AMP_ACADEMY_ACADEMY_UI_ENABLED={{AcademyResource_academy_ui_Enabled}}", update_args)
        self.assertIn("HMP_AMP_ACADEMY_ACADEMY_UI_REPLACEMENT={{AcademyResource_academy_ui_Replacement}}", update_args)

    def test_update_management_uses_supported_amp_update_task(self):
        config = json.loads(Path("arcanempconfig.json").read_text(encoding="utf-8"))
        action = next(setting for setting in config if setting["FieldName"] == "UpdateAction")
        self.assertEqual("01 Getting Started", action["Category"])
        self.assertEqual("reconcile", action["DefaultValue"])
        self.assertEqual(amp.UPDATE_ACTIONS, set(action["EnumValues"]))
        self.assertEqual("General — Apply Configuration", next(iter(action["EnumValues"].values())))
        groups = ["General", "ArcaneMP", "Frameworks", "Foundation", "Academy", "Custom Resources", "Database", "Recovery"]
        displayed_groups = [next(group for group in groups if label.startswith(group + " — ")) for label in action["EnumValues"].values()]
        self.assertEqual(sorted(displayed_groups, key=groups.index), displayed_groups)
        helper_source = Path("amp_arcanemp.py").read_text(encoding="utf-8").split("def _update_action_impl", 1)[1]
        self.assertTrue(all(f'"{operation}"' in helper_source for operation in action["EnumValues"]), "Every visible operation must be dispatched by the helper")
        self.assertIn("AMP Status", action["Description"])
        self.assertTrue(any(setting["FieldName"] == "ImportArchivePath" and setting["Category"] == "01 Getting Started" for setting in config))
        self.assertTrue(any(setting["FieldName"] == "ImportArchiveSHA256" and setting["Category"] == "01 Getting Started" for setting in config))
        self.assertTrue(any(setting["FieldName"] == "FoundationsVersion" and setting["Category"] == "03 Framework" for setting in config))
        update_sources = json.loads(Path("arcanempupdates.json").read_text(encoding="utf-8"))
        executable = update_sources[-1]
        self.assertEqual("Executable", executable["UpdateSource"])
        self.assertEqual("/usr/bin/python3", executable["UpdateSourceData"])
        self.assertIn('"{{$FullBaseDir}}amp_arcanemp.py" update --root "{{$FullBaseDir}}"', executable["UpdateSourceArgs"])
        self.assertIn('--action "{{UpdateAction}}"', executable["UpdateSourceArgs"])
        self.assertIn("HMP_AMP_IMPORT_ARCHIVE={{ImportArchivePath}}", executable["UpdateSourceArgs"])
        self.assertIn("HMP_AMP_ENABLE_DATABASE_FOR_CUSTOM_RESOURCES={{EnableDatabaseForCustomResources}}", executable["UpdateSourceArgs"])
        self.assertNotIn("HMP_MYSQL_PASSWORD", executable["UpdateSourceArgs"])
        self.assertNotIn("UpdateSourceWorkingDirectory", executable)

    def test_amp_custom_settings_use_double_braces_without_dollar(self):
        kvp = Path("arcanemp.kvp").read_text(encoding="utf-8")
        values = dict(line.split("=", 1) for line in kvp.splitlines() if "=" in line and not line.startswith("#"))
        environment = json.loads(values["App.EnvironmentVariables"])
        update = json.loads(Path("arcanempupdates.json").read_text(encoding="utf-8"))[-1]["UpdateSourceArgs"]
        config = json.loads(Path("arcanempconfig.json").read_text(encoding="utf-8"))
        custom_names = {setting["FieldName"] for setting in config}
        custom_names -= {"ServerPort", *(setting["FieldName"] for setting in config if setting.get("ParamFieldName"))}
        for name in custom_names:
            token = "{{" + name + "}}"
            self.assertTrue(any(value == token for value in environment.values()) or token in update,
                            f"AMP custom setting {name} is not propagated to startup/update")
        for setting in config:
            if setting["FieldName"].startswith("AcademyResource_"):
                self.assertIn("{{" + setting["FieldName"] + "}}", update,
                              f"Academy setting {setting['FieldName']} is missing from the Status > Update task")
        self.assertIn("{{$FullBaseDir}}", values["App.CommandLineArgs"])
        self.assertIn("{{$ServerPort}}", environment["HMP_AMP_SERVER_PORT"])
        self.assertIn('--action "{{UpdateAction}}"', update)
        for value in list(environment.values()) + [update]:
            self.assertNotRegex(value, r"\{\{\$(?!FullBaseDir|ServerPort)")

    def test_update_action_and_settings_are_propagated_with_spaces_and_empty_values(self):
        with tempfile.TemporaryDirectory(prefix="amp test ") as temp:
            root = Path(temp)
            captured_environment = {}
            argv = ["amp_arcanemp.py", "update", "--root", str(root), "--action", "check-updates",
                    "--setting", "HMP_AMP_ENABLE_FOUNDATIONS=0",
                    "--setting", "HMP_AMP_ENABLE_DATABASE_FOR_CUSTOM_RESOURCES=1",
                    "--setting", "HMP_AMP_IMPORT_ARCHIVE=uploads/server files.zip",
                    "--setting", "HMP_AMP_IMPORT_ARCHIVE_SHA256=",
                    "--setting", "HMP_AMP_RESOURCE_HMP_CORE_ENABLED=1",
                    "--setting", "HMP_AMP_RESOURCE_HMP_CORE_REPLACEMENT=custom resources/core impl"]
            with patch("amp_arcanemp.os.geteuid", return_value=1000, create=True), \
                 patch("amp_arcanemp.update_action", side_effect=lambda _root, _action: captured_environment.update(os.environ)) as update_action, \
                 patch("sys.argv", argv), patch.dict(os.environ, {}, clear=False):
                result = amp.main()
            self.assertEqual(0, result)
            update_action.assert_called_once_with(root.resolve(), "check-updates")
            self.assertEqual("0", captured_environment["HMP_AMP_ENABLE_FOUNDATIONS"])
            self.assertEqual("1", captured_environment["HMP_AMP_ENABLE_DATABASE_FOR_CUSTOM_RESOURCES"])
            self.assertEqual("uploads/server files.zip", captured_environment["HMP_AMP_IMPORT_ARCHIVE"])
            self.assertEqual("", captured_environment["HMP_AMP_IMPORT_ARCHIVE_SHA256"])
            self.assertEqual("1", captured_environment["HMP_AMP_RESOURCE_HMP_CORE_ENABLED"])
            self.assertEqual("custom resources/core impl", captured_environment["HMP_AMP_RESOURCE_HMP_CORE_REPLACEMENT"])

    def test_unresolved_custom_placeholders_fail_with_actionable_error(self):
        cases = [
            (["amp_arcanemp.py", "update", "--root", ".", "--action", "$UpdateAction"], "UpdateAction"),
            (["amp_arcanemp.py", "update", "--root", ".", "--action", "reconcile",
              "--setting", "HMP_AMP_ENABLE_FOUNDATIONS={{$EnableFoundations}}"], "EnableFoundations"),
        ]
        for argv, field in cases:
            with self.subTest(field=field), patch("amp_arcanemp.os.geteuid", return_value=1000, create=True), \
                 patch("sys.argv", argv), patch("sys.stderr", new_callable=StringIO) as stderr:
                self.assertEqual(2, amp.main())
                self.assertIn("did not substitute", stderr.getvalue())
                self.assertIn(field, stderr.getvalue())

    def test_environment_substitution_validates_booleans_but_keeps_password_literals(self):
        password = 'P@ss$word! \'quoted\' "x" \\ {{literal}} tail'
        with patch.dict(os.environ, {"HMP_AMP_FOUNDATIONS_MODE": "{{$FoundationsMode}}"}, clear=False):
            with self.assertRaisesRegex(amp.IntegrationError, "did not substitute"):
                amp.validate_amp_substitutions()
        with patch.dict(os.environ, {"HMP_AMP_ENABLE_FOUNDATIONS": "maybe", "HMP_MYSQL_PASSWORD": password}, clear=False):
            with self.assertRaisesRegex(amp.IntegrationError, "invalid boolean"):
                amp.validate_amp_substitutions()
        with patch.dict(os.environ, {
            "HMP_AMP_ENABLE_FOUNDATIONS": "0", "HMP_AMP_IMPORT_ARCHIVE": "", "HMP_MYSQL_PASSWORD": password,
        }, clear=False):
            amp.validate_amp_substitutions()

    def test_every_resource_and_gamemode_setting_has_helper_mapping(self):
        field_map = amp.amp_setting_field_map()
        catalog = amp.foundations_catalog()
        self.assertEqual(30, sum(key.startswith("HMP_AMP_RESOURCE_") and key.endswith("_ENABLED") for key in field_map))
        for resource in catalog["resources"]:
            name = resource["name"]
            self.assertIn(amp.selection_env_name(name), field_map)
            self.assertIn(amp.selection_env_name(name, "REPLACEMENT"), field_map)
        for gamemode in catalog["gamemodes"]:
            self.assertIn(amp.gamemode_env_name(gamemode["name"]), field_map)


    def test_invalid_update_action_is_reported_by_helper_not_argparse(self):
        with patch("amp_arcanemp.os.geteuid", return_value=1000, create=True), \
             patch("sys.argv", ["amp_arcanemp.py", "update", "--root", ".", "--action", "not-an-action"]), \
             patch("sys.stderr", new_callable=StringIO) as stderr:
            self.assertEqual(2, amp.main())
            self.assertIn("Unknown update operation", stderr.getvalue())

    def test_amp_root_target_and_executable_paths_resolve_to_one_application_directory(self):
        kvp = Path("arcanemp.kvp").read_text(encoding="utf-8")
        values = dict(line.split("=", 1) for line in kvp.splitlines() if "=" in line and not line.startswith("#"))
        self.assertEqual("./GenericApplication/", values["App.RootDir"])
        self.assertEqual("./GenericApplication/", values["App.BaseDirectory"])
        self.assertEqual(".", values["App.WorkingDir"])
        self.assertEqual("/usr/bin/python3", values["App.ExecutableLinux"])
        for field in ("App.RootDir", "App.BaseDirectory", "App.WorkingDir"):
            self.assertNotIn("{{", values[field], field)
            self.assertNotIn("}}", values[field], field)

        sources = json.loads(Path("arcanempupdates.json").read_text(encoding="utf-8"))[:3]
        expected_files = ["amp_arcanemp.py", "server.json", "foundations-resources.json"]
        self.assertEqual(3, len(sources))

        # Model the observed AMP path composition: RootDir is relative to the
        # instance root, UpdateSourceTarget (when present) is appended to it,
        # then AMP appends the URL basename. The target must stay absent when
        # downloads already belong in RootDir.
        with tempfile.TemporaryDirectory() as temp:
            instance_root = Path(temp).resolve()
            app_root = (instance_root / values["App.RootDir"]).resolve()
            self.assertEqual(instance_root / "GenericApplication", app_root)
            self.assertEqual(app_root, (instance_root / values["App.BaseDirectory"]).resolve())
            self.assertEqual(app_root, (app_root / values["App.WorkingDir"]).resolve())
            self.assertEqual(instance_root, app_root.parent)

            download_paths = []
            for source, filename in zip(sources, expected_files, strict=True):
                with self.subTest(filename=filename):
                    self.assertEqual("FetchURL", source["UpdateSource"])
                    self.assertTrue(source["UpdateSourceData"].endswith("/" + filename))
                    self.assertNotIn("UpdateSourceTarget", source)
                    self.assertNotIn("UpdateSourceArgs", source)
                    self.assertFalse(source["UpdateSourceData"].startswith("/"))
                    self.assertFalse(source["UpdateSourceData"].startswith("{{$"))

                    # AMP's FetchURL basename becomes the filename under
                    # RootDir; an explicit target would be appended beneath
                    # RootDir and could duplicate GenericApplication.
                    target = source.get("UpdateSourceTarget", "")
                    actual_path = (instance_root / values["App.RootDir"] / target /
                                   source["UpdateSourceData"].rsplit("/", 1)[-1]).resolve()
                    expected_path = app_root / filename
                    self.assertEqual(expected_path, actual_path)
                    self.assertEqual(1, actual_path.parts.count("GenericApplication"))
                    self.assertEqual(filename, actual_path.name)
                    self.assertEqual(1, actual_path.parts.count(filename))
                    self.assertEqual(instance_root, actual_path.parents[1])
                    download_paths.append(actual_path)

            self.assertEqual(app_root / "amp_arcanemp.py", download_paths[0])
            self.assertEqual(app_root / "server.json", download_paths[1])
            self.assertEqual(app_root / "foundations-resources.json", download_paths[2])

            # The live failure is reproduced by the old token root plus a
            # GenericApplication target. Another old failure appends a
            # filename as target and then appends the URL basename again.
            unresolved_root = "{{$FullBaseDir}}"
            literal_failure = (instance_root / unresolved_root / "GenericApplication" / "amp_arcanemp.py").resolve()
            duplicate_app_failure = (instance_root / values["App.RootDir"] / "GenericApplication" / "amp_arcanemp.py").resolve()
            duplicate_filename_failure = (app_root / "amp_arcanemp.py" / "amp_arcanemp.py").resolve()
            self.assertIn("{{$FullBaseDir}}", str(literal_failure))
            self.assertEqual(2, duplicate_app_failure.parts.count("GenericApplication"))
            self.assertEqual(2, duplicate_filename_failure.parts.count("amp_arcanemp.py"))

            full_base_dir = str(app_root) + "/"
            launch_args = values["App.CommandLineArgs"].replace("{{$FullBaseDir}}", full_base_dir)
            self.assertEqual(f'"{app_root}/amp_arcanemp.py" run --root "{full_base_dir}"', launch_args)
            update_executable = json.loads(Path("arcanempupdates.json").read_text(encoding="utf-8"))[-1]
            self.assertEqual("/usr/bin/python3", update_executable["UpdateSourceData"])
            self.assertNotIn("UpdateSourceWorkingDirectory", update_executable)
            update_args = update_executable["UpdateSourceArgs"].replace("{{$FullBaseDir}}", full_base_dir)
            expected_prefix = f'"{app_root}/amp_arcanemp.py" update --root "{full_base_dir}"'
            self.assertTrue(update_args.startswith(expected_prefix))
            self.assertEqual(app_root / "amp_arcanemp.py", download_paths[0])
            self.assertEqual(app_root, Path(full_base_dir.rstrip("/")).resolve())

        self.assertFalse(sources[1]["OverwriteExistingFiles"], "server.json downloads must preserve an operator's existing configuration")
        metaconfig = json.loads(Path("arcanempmetaconfig.json").read_text(encoding="utf-8"))
        self.assertEqual("server.json", metaconfig[0]["ConfigFile"])

    def test_server_config_port_update_preserves_other_schema(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "server.json"
            path.write_text(json.dumps({"host": "127.0.0.1", "port": 27015, "mod": {"enabled": True}}))
            with patch.dict(os.environ, {"HMP_AMP_SERVER_PORT": "28015"}, clear=False):
                amp.update_server_config(root)
            self.assertEqual({"host": "127.0.0.1", "port": 28015, "map": "", "maxplayers": 32, "server-token": "", "password": "", "package-secret": "", "mod": {"enabled": True}}, json.loads(path.read_text()))

    def test_amp_identity_settings_apply_without_exposing_tokens_and_preserve_package_secret(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "server.json"
            path.write_text(json.dumps({"host": "0.0.0.0", "port": 27015, "maxplayers": 32, "server-token": "old", "password": "", "package-secret": "preserve-this", "download-url": "https://cdn.example.test", "mod": {"curseforge": {"mods": []}}}))
            token = "masterlist-secret-!$\\\""
            password = "join-secret"
            values = {"HMP_AMP_APPLY_SERVER_SETTINGS": "1", "HMP_AMP_SERVER_HOST": "127.0.0.1", "HMP_AMP_MAX_PLAYERS": "42", "HMP_AMP_SERVER_TOKEN": token, "HMP_AMP_JOIN_PASSWORD": password, "HMP_AMP_SERVER_PORT": "28015"}
            with patch.dict(os.environ, values, clear=False):
                amp.update_server_config(root)
            result = json.loads(path.read_text())
            self.assertEqual("127.0.0.1", result["host"])
            self.assertEqual(28015, result["port"])
            self.assertEqual(42, result["maxplayers"])
            self.assertEqual(token, result["server-token"])
            self.assertEqual(password, result["password"])
            self.assertEqual("preserve-this", result["package-secret"])
            self.assertEqual("https://cdn.example.test", result["download-url"])
            self.assertIn("curseforge", result["mod"])
            self.assertNotIn(token, str(result))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "server.json"
            original = {"host":"0.0.0.0", "port":27015, "maxplayers":32, "server-token":"keep", "password":"", "package-secret":"keep"}
            path.write_text(json.dumps(original))
            with patch.dict(os.environ, {"HMP_AMP_APPLY_SERVER_SETTINGS":"1", "HMP_AMP_JOIN_PASSWORD":"bad\npassword"}, clear=False):
                with self.assertRaisesRegex(amp.IntegrationError, "newlines"):
                    amp.update_server_config(root)
            self.assertEqual(original, json.loads(path.read_text()))

    def test_vanilla_launch_does_not_check_database(self):

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "ArcaneMPServer").write_bytes(b"fixture")
            (root / "ArcaneMPServer").chmod(0o755)
            with patch.dict(os.environ, {"HMP_AMP_FRAMEWORK_SELECTION": "vanilla", "HMP_AMP_ENABLE_FOUNDATIONS": "0", "HMP_AMP_ENABLE_CUSTOM_RESOURCES": "0"}, clear=False), \
                 patch("amp_arcanemp.os.geteuid", return_value=1000, create=True), \
                  patch("amp_arcanemp.os.chdir"), patch("amp_arcanemp.subprocess.Popen") as execute, \
                 patch("amp_arcanemp.check_database") as check_database:
                child = execute.return_value
                child.stdout = StringIO("")
                child.wait.return_value = 0
                amp.run_server(root)
            check_database.assert_not_called()
            execute.assert_called_once()
            for name in ("HMP_MYSQL_HOST", "HMP_MYSQL_PORT", "HMP_MYSQL_DATABASE", "HMP_MYSQL_USER", "HMP_MYSQL_PASSWORD"):
                self.assertNotIn(name, execute.call_args.kwargs["env"])

    def test_standalone_custom_resources_can_opt_in_to_database_without_foundations(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "ArcaneMPServer").write_bytes(b"fixture")
            (root / "ArcaneMPServer").chmod(0o755)
            values = {
                "HMP_AMP_FRAMEWORK_SELECTION": "custom", "HMP_AMP_ENABLE_FOUNDATIONS": "0", "HMP_AMP_ENABLE_CUSTOM_RESOURCES": "1",
                "HMP_AMP_ENABLE_DATABASE_FOR_CUSTOM_RESOURCES": "1",
                "HMP_MYSQL_HOST": "127.0.0.1", "HMP_MYSQL_PORT": "3306",
                "HMP_MYSQL_DATABASE": "customdb", "HMP_MYSQL_USER": "customuser",
                "HMP_MYSQL_PASSWORD": "custom-secret",
            }
            with patch.dict(os.environ, values, clear=False), \
                 patch("amp_arcanemp.os.geteuid", return_value=1000, create=True), \
                 patch("amp_arcanemp.os.chdir"), patch("amp_arcanemp.subprocess.Popen") as execute, \
                 patch("amp_arcanemp.check_database", return_value={"host": "127.0.0.1", "port": "3306", "database": "customdb", "user": "customuser", "password": "custom-secret"}) as check_database:
                child = execute.return_value
                child.stdout = StringIO("")
                child.wait.return_value = 0
                amp.run_server(root)
            check_database.assert_called_once()
            env = execute.call_args.kwargs["env"]
            self.assertEqual("custom-secret", env["HMP_MYSQL_PASSWORD"])
            self.assertEqual("customdb", env["HMP_MYSQL_DATABASE"])

    @unittest.skipIf(os.name == "nt", "POSIX backup permission bits are verified in the Ubuntu CI environment.")
    def test_manual_database_backup_is_explicit_and_password_stays_out_of_argv(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cfg = {"host": "127.0.0.1", "port": "3306", "database": "hogwartsmp", "user": "hmpuser", "password": "special-secret"}
            captured = {}

            def fake_dump(command, *, env, stdout, **_kwargs):
                captured["command"] = command
                captured["env"] = env
                stdout.write(b"-- SQL backup fixture\n")
                return subprocess.CompletedProcess(command, 0)

            with patch.dict(os.environ, {"HMP_AMP_BACKUP_DATABASE": "0"}, clear=False), \
                 patch("amp_arcanemp.shutil.which", return_value="/usr/bin/mysqldump"), \
                 patch("amp_arcanemp.subprocess.run", side_effect=fake_dump):
                amp.backup_before_update(root, cfg, force=True)
            backups = list((root / "backups").glob("*.sql"))
            self.assertEqual(1, len(backups))
            self.assertEqual(0o600, stat.S_IMODE(backups[0].stat().st_mode))
            self.assertEqual("special-secret", captured["env"]["MYSQL_PWD"])
            self.assertNotIn("special-secret", " ".join(captured["command"]))

    def test_database_update_actions_validate_and_back_up_only_on_explicit_selection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            db = {"host": "127.0.0.1", "port": "3306", "database": "hogwartsmp", "user": "hmpuser", "password": "secret"}
            with patch("amp_arcanemp.require_server_stopped"), \
                 patch("amp_arcanemp.check_database", return_value=db) as check_database, \
                 patch("amp_arcanemp.backup_before_update") as backup:
                amp.update_action(root, "check-database")
                check_database.assert_called_once()
                backup.assert_not_called()
                check_database.reset_mock()
                amp.update_action(root, "backup-database")
                check_database.assert_called_once()
                backup.assert_called_once_with(root, db, force=True)

    def test_foundations_launch_fails_before_database_when_pack_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "ArcaneMPServer").write_bytes(b"fixture")
            (root / "ArcaneMPServer").chmod(0o755)
            with patch.dict(os.environ, {"HMP_AMP_ENABLE_FOUNDATIONS": "1", "HMP_AMP_FRAMEWORK_SELECTION": "foundations", "HMP_AMP_ENABLE_CUSTOM_RESOURCES": "0"}, clear=False), \
                 patch("amp_arcanemp.os.geteuid", return_value=1000, create=True), \
                 patch("amp_arcanemp.check_database") as check_database:
                with self.assertRaisesRegex(amp.IntegrationError, "selected but missing"):
                    amp.run_server(root)
            check_database.assert_not_called()

    def test_foundations_launch_validates_pack_then_checks_database(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "ArcaneMPServer").write_bytes(b"fixture")
            (root / "ArcaneMPServer").chmod(0o755)
            ResourceAndConfigTests.populate_foundations(self, root, "0.12.0")
            amp.write_state(root, {"managed_resources": sorted(amp.FOUNDATION_RESOURCES), "foundations_version": "v0.12.0", "compatible_server_version": "1.15.1", "compatibility_foundations_version": "v0.12.0"})
            runtime = {"arcane_version":"1.15.1", "runtime_commit":"abcdef1", "runtime_sha256":"123", "node_version":"26.12.1", "mafiahub_framework_version":"16.2.0"}
            state = amp.read_state(root)
            state.update({"managed_resources":sorted(amp.FOUNDATION_RESOURCES), "foundations_version":"v0.12.0", "compatibility_foundations_version":"v0.12.0", "compatibility_runtime_sha256":"123", "compatibility_arcane_version":"1.15.1", "compatibility_framework_version":"16.2.0", "compatibility_node_version":"26.12.1"})
            amp.write_state(root, state)
            environment = {"HMP_AMP_ENABLE_FOUNDATIONS": "1", "HMP_AMP_FRAMEWORK_SELECTION": "foundations", "HMP_AMP_ENABLE_CUSTOM_RESOURCES": "0", "HMP_AMP_FOUNDATIONS_MODE":"full", "HMP_AMP_FOUNDATIONS_VERSION":"v0.12.0"}
            with patch.dict(os.environ, environment, clear=False), \
                 patch("amp_arcanemp.os.geteuid", return_value=1000, create=True), \
                 patch("amp_arcanemp.os.chdir"), patch("amp_arcanemp.compatible_runtime_info", return_value=runtime), \
                 patch("amp_arcanemp.resolve_foundations_version", return_value="v0.12.0"), \
                 patch("amp_arcanemp.subprocess.Popen") as execute, \
                 patch("amp_arcanemp.check_database") as check_database:
                child=execute.return_value; child.stdout=StringIO("normal output\n"); child.wait.return_value=0; child.poll.return_value=0
                amp.run_server(root)
            check_database.assert_called_once()
            execute.assert_called_once()


class ConsolidationAndResourceManagerTests(unittest.TestCase):
    def test_reviewed_archive_path_rejects_symlink_components(self):
        with tempfile.TemporaryDirectory() as temp, tempfile.TemporaryDirectory() as outside:
            root = Path(temp)
            try:
                (root / "uploads").symlink_to(Path(outside), target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"Symlink creation is unavailable in this environment: {exc}")
            with self.assertRaisesRegex(amp.IntegrationError, "must not pass through a symlink"):
                amp.safe_instance_relative_path(root, "uploads/resource.zip", "Reviewed archive path")

    def test_academy_renamed_repository_keeps_verified_commit_and_checks_new_source(self):
        catalog = amp.academy_catalog()
        self.assertEqual("Reissmc/ArcaneMP-Academy", catalog["sourceRepository"])
        self.assertEqual("https://github.com/Reissmc/ArcaneMP-Academy/archive/1b8043d52ce7eb81a5568ab0241c260a25970756.zip", catalog["sourceUrl"])
        self.assertEqual("Reissmc/ArcaneMP-Academy", amp.ACADEMY_REPO)
        helper = Path("amp_arcanemp.py").read_text(encoding="utf-8")
        for path in ("README.md", "academy-resources.json", "amp_arcanemp.py", "docs/ACADEMY.md"):
            self.assertNotIn("Eternal-Academy-RP", Path(path).read_text(encoding="utf-8"), path)
        with tempfile.TemporaryDirectory() as temp:
            responses = [
                {"tag_name": "V.0.0.1", "draft": False, "prerelease": False},
                {"sha": "82e9e3314d59dcc8b8399c88eb78b6a369f408c9"},
            ]
            with patch("amp_arcanemp.api_json", side_effect=responses) as api:
                row = amp.academy_source_status(Path(temp))
            self.assertEqual("release available", row["status"])
            self.assertEqual("https://api.github.com/repos/Reissmc/ArcaneMP-Academy/releases/latest", api.call_args_list[0].args[0])
            self.assertEqual("82e9e3314d59dcc8b8399c88eb78b6a369f408c9", row["availableCommit"])

    def test_amp_has_exactly_five_categories_and_one_page_where_requested(self):
        config = json.loads(Path("arcanempconfig.json").read_text(encoding="utf-8"))
        categories = {item["Category"] for item in config}
        self.assertEqual({"01 Getting Started", "02 Database", "03 Framework", "04 Arcane Admin", "05 Custom Resources"}, categories)
        self.assertEqual(164, len(config), "The existing AMP settings must not be lost")
        self.assertEqual(164, len({item["FieldName"] for item in config}), "FieldName identifiers must remain unique")
        expected_single_tabs = {
            "01 Getting Started": ("General:settings:1", 10),
            "02 Database": ("Database Settings:database:1", 7),
            "04 Arcane Admin": ("Administration:admin_panel_settings:1", 1),
        }
        for category, (subcategory, expected_count) in expected_single_tabs.items():
            with self.subTest(category=category):
                fields = [item for item in config if item["Category"] == category]
                self.assertEqual(expected_count, len(fields))
                self.assertEqual({subcategory}, {item["Subcategory"] for item in fields})
        self.assertTrue(all(isinstance(item.get("Subcategory"), str) and item["Subcategory"].strip() for item in config))
        for item in config:
            with self.subTest(field=item["FieldName"]):
                self.assertRegex(item["Subcategory"], r"^[A-Za-z][A-Za-z0-9 _-]*:[a-z][a-z0-9_]*:[1-9][0-9]*$")
        unchanged_fields = [{key: value for key, value in item.items() if key != "Subcategory"} for item in config]
        unchanged_digest = hashlib.sha256(json.dumps(unchanged_fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
        self.assertEqual("vanilla", next(item["DefaultValue"] for item in config if item["FieldName"] == "FrameworkSelection"))
        framework_tabs = {item["Subcategory"].split(":", 1)[0] for item in config if item["Category"] == "03 Framework"}
        self.assertEqual({"Install", "Foundation", "Academy", "Custom"}, framework_tabs)
        custom_resource_tabs = {item["Subcategory"].split(":", 1)[0] for item in config if item["Category"] == "05 Custom Resources"}
        self.assertEqual({"General", "Registration", "Source"}, custom_resource_tabs)
        self.assertEqual("05 Custom Resources", next(item["Category"] for item in config if item["FieldName"] == "ReviewCustomResourceCode"))
        self.assertEqual("0", next(item["DefaultValue"] for item in config if item["FieldName"] == "ReviewCustomResourceCode"))
        self.assertEqual({"vanilla", "foundations", "academy", "custom", "mixed"}, set(next(item for item in config if item["FieldName"] == "FrameworkSelection")["EnumValues"]))
        self.assertEqual("04 Arcane Admin", next(item for item in config if item["FieldName"] == "AdminBootstrapSecret")["Category"])

    def test_default_archive_path_and_package_secret_are_safe_and_mapped(self):
        config = json.loads(Path("arcanempconfig.json").read_text(encoding="utf-8"))
        self.assertEqual("uploads/server-linux.zip", next(item["DefaultValue"] for item in config if item["FieldName"] == "ImportArchivePath"))
        self.assertEqual("", next(item["DefaultValue"] for item in config if item["FieldName"] == "PackageSecret"))
        values = dict(line.split("=", 1) for line in Path("arcanemp.kvp").read_text(encoding="utf-8").splitlines() if "=" in line and not line.startswith("#"))
        env = json.loads(values["App.EnvironmentVariables"])
        self.assertEqual("{{PackageSecret}}", env["HMP_AMP_PACKAGE_SECRET"])
        self.assertEqual("{{ReviewCustomResourceCode}}", env["HMP_AMP_CUSTOM_RESOURCE_CODE_REVIEWED"])
        self.assertEqual("ReviewCustomResourceCode", amp.amp_setting_field_map()["HMP_AMP_CUSTOM_RESOURCE_CODE_REVIEWED"])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "server.json").write_text(json.dumps({"host":"0.0.0.0","port":27015,"maxplayers":32,"server-token":"","password":"","package-secret":"existing-secret"}))
            with patch.dict(os.environ, {"HMP_AMP_APPLY_SERVER_SETTINGS":"1", "HMP_AMP_PACKAGE_SECRET":""}, clear=False):
                amp.update_server_config(root)
            self.assertEqual("existing-secret", json.loads((root / "server.json").read_text())["package-secret"])
            with patch.dict(os.environ, {"HMP_AMP_APPLY_SERVER_SETTINGS":"1", "HMP_AMP_PACKAGE_SECRET":"new-secret"}, clear=False):
                amp.update_server_config(root)
            self.assertEqual("new-secret", json.loads((root / "server.json").read_text())["package-secret"])

    def test_prepare_directories_is_idempotent_and_preserves_operator_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            amp.prepare_directories(root)
            instruction = root / "HOW-TO-INSTALL.txt"
            instruction.write_text("operator edits")
            registry = root / "resource-manager" / "registry.json"
            registry.write_text('{"schemaVersion":1,"resources":[{"id":"keep"}]}')
            amp.prepare_directories(root)
            for name in ("uploads", "resources", "data", "logs", "backups", "configuration", "resource-manager", "uploads/resources", "custom-resources-disabled"):
                self.assertTrue((root / name).is_dir(), name)
            self.assertEqual("operator edits", instruction.read_text())
            self.assertIn('"keep"', registry.read_text())
            self.assertTrue((root / "uploads/resources/README.txt").is_file())
            self.assertTrue((root / "resource-manager/STATUS.md").is_file())

    def test_full_official_release_archive_selects_only_linux_server_tree(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "ArcaneMP-1.15.1.zip"
            helper = ArchiveTests()
            with zipfile.ZipFile(path, "w") as archive:
                for file in ("ArcaneMPServer", "crashpad_handler", "libnode.so.147"):
                    archive.writestr("ArcaneMP-1.15.1/server-linux/" + file, helper.fake_x64_elf(b"fixture"))
                archive.writestr("ArcaneMP-1.15.1/client/client.exe", b"client")
                archive.writestr("ArcaneMP-1.15.1/server/ArcaneMPServer.exe", b"wrong platform")
            with zipfile.ZipFile(path) as archive:
                members = amp.server_archive_members(archive)
            self.assertEqual({"ArcaneMPServer", "crashpad_handler", "libnode.so.147"}, set(members))
            self.assertTrue(all("server-linux/" in item.filename for item in members.values()))

    def test_uploaded_resource_registry_install_disable_and_reenable_preserves_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            amp.prepare_directories(root)
            archive_path = root / "uploads/resources/sample.zip"
            archive_path.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("sample-status/package.json", json.dumps({"name":"sample-status","version":"1.0.0","mafiahub":{"serverScripts":["server/main.js"]}}))
                archive.writestr("sample-status/server/main.js", "// reviewed fixture")
            registry = {"schemaVersion":2,"resources":[{"id":"sample", "displayName":"Sample", "sourceType":"uploaded", "archivePath":"uploads/resources/sample.zip", "resourceName":"sample-status", "resourcePath":"", "enabled":True, "approved":False, "approvalCommit":"", "approvalArchiveSha256":"", "reviewArchivePath":"", "reviewedVersion":"", "requiredFramework":"vanilla", "dependencies":[], "conflicts":[], "autoUpdate":False}]}
            (root / "resource-manager/registry.json").write_text(json.dumps(registry))
            with patch.dict(os.environ, {"HMP_AMP_CUSTOM_RESOURCE_CODE_REVIEWED":"1"}, clear=False):
                amp.inspect_custom_resource(root, "sample")
                amp.approve_custom_resource(root, "sample")
                amp.install_approved_custom_resource(root, "sample")
            active = root / "resources/sample-status"
            self.assertTrue(active.is_dir())
            (active / "data").mkdir()
            (active / "data/player.json").write_text("player data")
            registry = json.loads((root / "resource-manager/registry.json").read_text())
            registry["resources"][0]["enabled"] = False
            (root / "resource-manager/registry.json").write_text(json.dumps(registry))
            amp.update_custom_resources(root, install=False)
            parked = root / "custom-resources-disabled/sample-status"
            self.assertTrue(parked.is_dir())
            self.assertEqual("player data", (parked / "data/player.json").read_text())
            registry["resources"][0]["enabled"] = True
            (root / "resource-manager/registry.json").write_text(json.dumps(registry))
            amp.update_custom_resources(root, install=False)
            self.assertEqual("player data", (active / "data/player.json").read_text())
            self.assertTrue(amp.read_state(root)["custom_resource_owners"]["sample-status"]["archiveSha256"])

    def test_registry_allows_many_valid_repositories_and_rejects_non_github_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            amp.prepare_directories(root)
            entries = [{"id":f"repo-{i}","resourceName":f"res-{i}","sourceType":"github","repositoryUrl":f"https://github.com/Example/Repo{i}","enabled":False,"approved":False,"dependencies":[],"conflicts":[]} for i in range(8)]
            path=root/"resource-manager/registry.json"; path.write_text(json.dumps({"schemaVersion":1,"resources":entries}))
            self.assertEqual(8, len(amp.resource_registry(root)["resources"]))
            entries[0]["repositoryUrl"]="http://127.0.0.1/internal"
            path.write_text(json.dumps({"schemaVersion":1,"resources":entries}))
            with self.assertRaisesRegex(amp.IntegrationError, "GitHub repository URL"):
                amp.resource_registry(root)

    def test_mixed_mode_allows_reviewed_pairings_and_names_specific_conflicts(self):
        selected = {
            "HMP_AMP_FRAMEWORK_SELECTION": "mixed",
            "HMP_AMP_INCLUDE_FOUNDATIONS_MIXED": "1",
            "HMP_AMP_INCLUDE_ACADEMY_MIXED": "1",
            "HMP_AMP_ACADEMY_SOURCE_AUTHORIZED": "1",
        }
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, selected, clear=True), \
             patch("amp_arcanemp.requested_all_foundation_resources", return_value=("full", {"hmp-inventory"})), \
             patch("amp_arcanemp.requested_academy_resources", return_value={"academy-characters"}):
            self.assertEqual("mixed", amp.validate_framework_selection(Path(temp)))
            amp.validate_mixed_framework_selection(Path(temp))
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, selected, clear=True), \
             patch("amp_arcanemp.requested_all_foundation_resources", return_value=("full", {"hmp-core"})), \
             patch("amp_arcanemp.requested_academy_resources", return_value={"academy-characters"}):
            with self.assertRaisesRegex(amp.IntegrationError, "academy-characters conflicts with hmp-core"):
                amp.validate_mixed_framework_selection(Path(temp))

    def test_custom_resource_review_confirmation_is_required_by_update_operation(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
            "HMP_AMP_ENABLE_CUSTOM_RESOURCES":"1", "HMP_AMP_CUSTOM_RESOURCE_CODE_REVIEWED":"0"
        }, clear=False), patch("amp_arcanemp.require_server_stopped"), patch("amp_arcanemp.recover_interrupted_update"), patch("amp_arcanemp.prepare_directories"), patch("amp_arcanemp.operation_lock") as lock:
            from contextlib import nullcontext
            lock.return_value = nullcontext()
            with self.assertRaisesRegex(amp.IntegrationError, "Review the uploaded resource source"):
                amp.update_action(Path(temp), "install-uploaded-resources")

    def test_manifest_dependencies_support_optional_edges_and_version_ranges(self):
        manifests = {
            "consumer": {"mafiahub":{"resourceDependencies":[{"name":"lib","version":">=1.2.0"},{"name":"not-installed","optional":True}]}},
            "lib": {"version":"1.3.0","mafiahub":{}},
        }
        amp.validate_dependency_order(manifests)
        manifests["lib"]["version"]="1.1.9"
        with self.assertRaisesRegex(amp.IntegrationError, "requires lib >=1.2.0"):
            amp.validate_dependency_order(manifests)
        manifests["lib"]["version"]="1.3.0"
        manifests["consumer"]["mafiahub"]["resourceDependencies"][1]["optional"]=False
        with self.assertRaisesRegex(amp.IntegrationError, "depends on missing resource not-installed"):
            amp.validate_dependency_order(manifests)

    def test_resource_loader_aliases_and_string_dependencies_match_official_arcane_contract(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            library = root / "lib-resource"
            consumer = root / "sample-resource"
            for path in (library, consumer):
                path.mkdir()
            (library / "package.json").write_text(json.dumps({"name":"lib-resource","version":"1.2.0","mafiahub":{"server":"server/main.js"}}))
            (library / "server").mkdir(); (library / "server/main.js").write_text("// server")
            (consumer / "package.json").write_text(json.dumps({"name":"sample-resource","mafiahub":{"server":"server/main.js","client":"client/main.js","clientFiles":["web/index.html"],"resourceDependencies":["lib-resource",{"name":"optional-missing","optional":True}]}}))
            (consumer / "server").mkdir(); (consumer / "server/main.js").write_text("// server")
            (consumer / "client").mkdir(); (consumer / "client/main.js").write_text("// client")
            (consumer / "web").mkdir(); (consumer / "web/index.html").write_text("<main></main>")
            lib_manifest=amp.load_manifest(library)
            consumer_manifest=amp.load_manifest(consumer)
            amp.validate_manifest_runtime_files("lib-resource", library, lib_manifest)
            amp.validate_manifest_runtime_files("sample-resource", consumer, consumer_manifest)
            amp.validate_dependency_order({"lib-resource":lib_manifest,"sample-resource":consumer_manifest})

    def test_academy_inferred_event_cycle_is_not_mistaken_for_loader_cycle(self):
        selected = {"HMP_AMP_ENABLE_ACADEMY":"1", "HMP_AMP_FRAMEWORK_SELECTION":"academy", "HMP_AMP_ACADEMY_SOURCE_AUTHORIZED":"1"}
        names = set(amp.academy_resource_map()) - {"academy-management"}
        for name in names:
            selected[amp.academy_env_name(name)]="1"
        with patch.dict(os.environ, selected, clear=False):
            self.assertEqual(len(names), len(amp.requested_academy_resources()))

    def test_metadata_example_is_declarative_and_validator_rejects_commands(self):
        example=json.loads(Path("examples/arcanemp-amp.json").read_text(encoding="utf-8"))
        self.assertEqual(1, example["schemaVersion"])
        with tempfile.TemporaryDirectory() as temp:
            resource=Path(temp)/"sample-status"; resource.mkdir()
            manifest={"name":"sample-status"}
            (resource/"arcanemp-amp.json").write_text(json.dumps(example))
            amp.validate_resource_metadata("sample-status", resource, manifest)
            example["postInstallCommand"]="curl attacker"
            (resource/"arcanemp-amp.json").write_text(json.dumps(example))
            with self.assertRaisesRegex(amp.IntegrationError, "unsupported keys"):
                amp.validate_resource_metadata("sample-status", resource, manifest)

    def test_custom_resource_fields_are_mapped_into_environment_and_update_args(self):
        config = json.loads(Path("arcanempconfig.json").read_text(encoding="utf-8"))
        kvp = dict(line.split("=", 1) for line in Path("arcanemp.kvp").read_text(encoding="utf-8").splitlines() if "=" in line and not line.startswith("#"))
        env = json.loads(kvp["App.EnvironmentVariables"])
        update_args = json.loads(Path("arcanempupdates.json").read_text(encoding="utf-8"))[-1]["UpdateSourceArgs"]
        fields = [item for item in config if item["FieldName"].startswith("CustomResource")]
        for item in fields:
            identifier = item["FieldName"]
            env_key = next(key for key, value in amp.amp_setting_field_map().items() if value == identifier)
            self.assertIn(identifier, amp.amp_setting_field_map().values())
            self.assertEqual("{{" + identifier + "}}", env[env_key])
            self.assertIn(f'{env_key}={{{{{identifier}}}}}', update_args)
            self.assertIn(env_key, amp.update_setting_allowlist())
        self.assertIn("register-custom-resource", next(item for item in config if item["FieldName"] == "UpdateAction")["EnumValues"])

    def test_custom_github_multi_resource_install_update_rollback_preserves_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            amp.prepare_directories(root)
            with patch.dict(os.environ, {
                "HMP_AMP_CUSTOM_RESOURCE_ID":"sample", "HMP_AMP_CUSTOM_RESOURCE_NAME":"sample-status",
                "HMP_AMP_CUSTOM_RESOURCE_SOURCE_TYPE":"github", "HMP_AMP_CUSTOM_RESOURCE_REPOSITORY_URL":"https://github.com/Example/Resources",
                "HMP_AMP_CUSTOM_RESOURCE_REF":"main", "HMP_AMP_CUSTOM_RESOURCE_PATH":"resources/sample-status",
                "HMP_AMP_CUSTOM_RESOURCE_FRAMEWORK":"vanilla", "HMP_AMP_CUSTOM_RESOURCE_ENABLED":"1",
                "HMP_AMP_CUSTOM_RESOURCE_CODE_REVIEWED":"1", "HMP_AMP_ENABLE_CUSTOM_RESOURCES":"1", "HMP_AMP_FRAMEWORK_SELECTION":"custom",
            }, clear=False):
                amp.register_custom_resource(root)
                commits = ["1" * 40, "2" * 40]
                archives = {}
                for version, commit in zip(("1.0.0", "2.0.0"), commits):
                    archive_path = root / f"{version}.zip"
                    with zipfile.ZipFile(archive_path, "w") as archive:
                        prefix = f"repo-{commit}/resources/sample-status"
                        archive.writestr(f"{prefix}/package.json", json.dumps({"name":"sample-status", "version":version, "mafiahub":{"serverScripts":["server/main.js"]}}))
                        archive.writestr(f"{prefix}/server/main.js", f"// {version}")
                        archive.writestr(f"{prefix}/config/settings.json", '{"upstream":true}')
                        archive.writestr(f"repo-{commit}/resources/other/package.json", json.dumps({"name":"other", "mafiahub":{"serverScripts":["server/main.js"]}}))
                        archive.writestr(f"repo-{commit}/resources/other/server/main.js", "// other")
                    archives[commit] = archive_path
                def fetch(owner, repo, commit, destination):
                    shutil.copyfile(archives[commit], destination)
                with patch("amp_arcanemp.resolve_github_commit", side_effect=[("Example", "Resources", commits[0]), ("Example", "Resources", commits[1])]), patch("amp_arcanemp.download_github_archive", side_effect=fetch):
                    first = amp.inspect_custom_resource(root, "sample")
                    self.assertEqual(commits[0], first["commit"])
                    amp.approve_custom_resource(root, "sample")
                    amp.install_approved_custom_resource(root, "sample")
                    active = root / "resources/sample-status"
                    (active / "data").mkdir()
                    (active / "data/player.json").write_text("player persistent data")
                    second = amp.inspect_custom_resource(root, "sample")
                    self.assertEqual(commits[1], second["commit"])
                    amp.approve_custom_resource(root, "sample")
                    amp.install_approved_custom_resource(root, "sample")
                    self.assertEqual("2.0.0", json.loads((active / "package.json").read_text())["version"])
                    self.assertEqual("player persistent data", (active / "data/player.json").read_text())
                    owner = amp.read_state(root)["custom_resource_owners"]["sample-status"]
                    self.assertTrue(owner["backupHistory"])
                    amp.rollback_custom_resource(root, "sample")
                    self.assertEqual("1.0.0", json.loads((active / "package.json").read_text())["version"])
                    self.assertEqual("player persistent data", (active / "data/player.json").read_text())
                    self.assertFalse((root / amp.CUSTOM_RESOURCE_OPERATION_JOURNAL).exists())

    def test_custom_resource_declared_config_is_validated_applied_and_redacted(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            amp.prepare_directories(root)
            archive_path = root / "uploads/resources/settings.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                prefix = "sample-settings"
                archive.writestr(f"{prefix}/package.json", json.dumps({"name":"sample-settings", "version":"1.0.0", "mafiahub":{"serverScripts":["server/main.js"]}}))
                archive.writestr(f"{prefix}/server/main.js", "// sample")
                archive.writestr(f"{prefix}/config/settings.json", '{"operatorKey":"keep-me"}')
                metadata = {"schemaVersion":1,"resourceName":"sample-settings","displayName":"Settings","version":"1.0.0","description":"Fixture","frameworks":["vanilla"],"dependencies":[],"conflicts":[],"configuration":[{"path":"config/settings.json","fields":[{"name":"enabled","type":"boolean"},{"name":"webhook","type":"password","sensitive":True}]}]}
                archive.writestr(f"{prefix}/arcanemp-amp.json", json.dumps(metadata))
            registry = {"schemaVersion":2,"resources":[{"id":"settings","resourceName":"sample-settings","displayName":"Settings","sourceType":"uploaded","archivePath":"uploads/resources/settings.zip","resourcePath":"","enabled":True,"approved":False,"approvalCommit":"","approvalArchiveSha256":"","reviewArchivePath":"","reviewedVersion":"","requiredFramework":"vanilla","dependencies":[],"conflicts":[],"autoUpdate":False}]}
            (root / "resource-manager/registry.json").write_text(json.dumps(registry))
            with patch.dict(os.environ, {"HMP_AMP_CUSTOM_RESOURCE_CODE_REVIEWED":"1"}, clear=False):
                amp.inspect_custom_resource(root, "settings")
                amp.approve_custom_resource(root, "settings")
                amp.install_approved_custom_resource(root, "settings")
            secret = "hidden-webhook-secret"
            values_path = root / "resource-manager/configuration/settings.json"
            values_path.write_text(json.dumps({"config/settings.json":{"enabled":True,"webhook":secret}}))
            output = StringIO()
            with patch("sys.stdout", output):
                result = amp.validate_custom_config(root, "settings")
            self.assertEqual(1, result["sensitive"])
            self.assertNotIn(secret, output.getvalue())
            amp.apply_custom_config(root, "settings")
            applied = json.loads((root / "resources/sample-settings/config/settings.json").read_text())
            self.assertEqual({"operatorKey":"keep-me","enabled":True,"webhook":secret}, applied)
            values_path.write_text(json.dumps({"config/settings.json":{"unknown":True}}))
            with self.assertRaisesRegex(amp.IntegrationError, "undeclared custom fields"):
                amp.validate_custom_config(root, "settings")

    def test_managed_resource_journal_recovers_interrupted_swap_and_preserves_old_copy(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            amp.prepare_directories(root)
            active = root / "resources/sample-status"
            active.mkdir()
            (active / "keep.txt").write_text("old code and data")
            swap = root / "resource-manager/staging/sample-old-test"
            os.replace(active, swap)
            staged = root / "resource-manager/staging/sample-new"
            staged.mkdir()
            (staged / "keep.txt").write_text("new code")
            os.replace(staged, active)
            amp.atomic_json(root / amp.CUSTOM_RESOURCE_OPERATION_JOURNAL, {"kind":"custom-resource-swap","phase":"old-moved","resourceName":"sample-status","stage":"resource-manager/staging/sample-new","target":"resources/sample-status","oldSwap":"resource-manager/staging/sample-old-test","oldLocation":"resources/sample-status","owner":{"id":"sample"}})
            amp.recover_managed_resource_operation(root)
            self.assertEqual("old code and data", (active / "keep.txt").read_text())
            self.assertFalse((root / amp.CUSTOM_RESOURCE_OPERATION_JOURNAL).exists())

    def test_framework_install_tab_is_primary_and_mode_is_a_single_vanilla_default(self):
        config = json.loads(Path("arcanempconfig.json").read_text(encoding="utf-8"))
        framework = [field for field in config if field["Category"] == "03 Framework"]
        tabs = {field["Subcategory"].split(":", 1)[0] for field in framework}
        self.assertEqual({"Install", "Foundation", "Academy", "Custom"}, tabs)
        mode = next(field for field in framework if field["FieldName"] == "FrameworkSelection")
        self.assertEqual("Install:settings:1", mode["Subcategory"])
        self.assertEqual("vanilla", mode["DefaultValue"])
        self.assertEqual("Foundation", mode["EnumValues"]["foundations"])
        self.assertEqual("Academy", mode["EnumValues"]["academy"])
        self.assertEqual({"vanilla", "foundations", "academy", "custom", "mixed"}, set(mode["EnumValues"]))
        for legacy in ("EnableFoundations", "EnableAcademy", "EnableCustomResources"):
            self.assertIs(next(field for field in config if field["FieldName"] == legacy)["Hidden"], True)
        self.assertEqual("hogwartsmp", next(field["DefaultValue"] for field in config if field["FieldName"] == "DatabaseName"))
        self.assertEqual("hogwartsmp", next(field["DefaultValue"] for field in config if field["FieldName"] == "DatabaseUsername"))

    def test_framework_modes_and_mixed_component_selection_are_authoritative(self):
        cases = [
            ({"HMP_AMP_FRAMEWORK_SELECTION": "vanilla"}, "vanilla"),
            ({"HMP_AMP_FRAMEWORK_SELECTION": "foundations"}, "foundations"),
            ({"HMP_AMP_FRAMEWORK_SELECTION": "academy", "HMP_AMP_ACADEMY_SOURCE_AUTHORIZED": "1"}, "academy"),
            ({"HMP_AMP_FRAMEWORK_SELECTION": "custom"}, "custom"),
            ({"HMP_AMP_FRAMEWORK_SELECTION": "mixed", "HMP_AMP_INCLUDE_FOUNDATIONS_MIXED": "1"}, "mixed"),
        ]
        for values, expected in cases:
            with self.subTest(expected=expected), patch.dict(os.environ, values, clear=True):
                self.assertEqual(expected, amp.validate_framework_selection())
        with patch.dict(os.environ, {"HMP_AMP_FRAMEWORK_SELECTION": "mixed"}, clear=True):
            with self.assertRaisesRegex(amp.IntegrationError, "requires at least one included component"):
                amp.validate_framework_selection()

    def test_legacy_framework_migration_requires_matching_mode_before_switch(self):
        with patch.dict(os.environ, {"HMP_AMP_FRAMEWORK_SELECTION": "vanilla", "HMP_AMP_ENABLE_FOUNDATIONS": "1"}, clear=True):
            with self.assertRaisesRegex(amp.IntegrationError, "Migration required"):
                amp.validate_framework_selection()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            amp.write_state(root, {"framework_mode_migration_complete": True})
            with patch.dict(os.environ, {"HMP_AMP_FRAMEWORK_SELECTION": "academy", "HMP_AMP_ENABLE_FOUNDATIONS": "1", "HMP_AMP_ACADEMY_SOURCE_AUTHORIZED": "1"}, clear=True):
                self.assertEqual("academy", amp.validate_framework_selection(root))
        with patch.dict(os.environ, {"HMP_AMP_FRAMEWORK_SELECTION": "vanilla", "HMP_AMP_ENABLE_CUSTOM_RESOURCES": "1"}, clear=True):
            with self.assertRaisesRegex(amp.IntegrationError, "previous Custom Resources enable setting"):
                amp.validate_framework_selection()

    def test_mixed_mode_permits_active_directories_when_provider_matrix_has_no_conflict(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "resources/hmp-core").mkdir(parents=True)
            (root / "resources/academy-characters").mkdir()
            env = {"HMP_AMP_FRAMEWORK_SELECTION": "mixed", "HMP_AMP_INCLUDE_FOUNDATIONS_MIXED": "1", "HMP_AMP_INCLUDE_ACADEMY_MIXED": "1", "HMP_AMP_ACADEMY_SOURCE_AUTHORIZED": "1"}
            with patch.dict(os.environ, {**env, "HMP_AMP_ACADEMY_ACADEMY_CHARACTERS_ENABLED": "0", "HMP_AMP_ACADEMY_ACADEMY_ACTIONS_ENABLED": "1"}, clear=True), \
                 patch("amp_arcanemp.requested_all_foundation_resources", return_value=("full", {"hmp-core"})), \
                 patch("amp_arcanemp.requested_academy_resources", return_value={"academy-actions"}):
                amp.validate_mixed_framework_selection(root)

    def test_mixed_custom_only_requires_approved_compatibility_declaration(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            env = {"HMP_AMP_FRAMEWORK_SELECTION": "mixed", "HMP_AMP_INCLUDE_CUSTOM_RESOURCES_MIXED": "1"}
            registry = {"resources": [{"id": "status", "enabled": True, "approved": True, "requiredFramework": "mixed"}]}
            with patch.dict(os.environ, env, clear=True), \
                 patch("amp_arcanemp.requested_all_foundation_resources", return_value=("full", set())), \
                 patch("amp_arcanemp.resource_registry", return_value=registry):
                amp.validate_mixed_framework_selection(root)
            registry["resources"][0]["requiredFramework"] = "custom"
            env["HMP_AMP_INCLUDE_FOUNDATIONS_MIXED"] = "1"
            with patch.dict(os.environ, env, clear=True), \
                 patch("amp_arcanemp.requested_all_foundation_resources", return_value=("full", {"hmp-core"})), \
                 patch("amp_arcanemp.resource_registry", return_value=registry):
                with self.assertRaisesRegex(amp.IntegrationError, "requiredFramework=mixed"):
                    amp.validate_mixed_framework_selection(root)

    def test_custom_resource_mixed_activation_requires_metadata_declaration(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            staged = root / "staged"
            staged.mkdir()
            (staged / "package.json").write_text(json.dumps({"name": "sample-status", "version": "1.0.0", "mafiahub": {}}))
            metadata = {"schemaVersion": 1, "resourceName": "sample-status", "frameworks": ["vanilla"]}
            (staged / "arcanemp-amp.json").write_text(json.dumps(metadata))
            entry = {"resourceName": "sample-status", "requiredFramework": "mixed", "dependencies": [], "conflicts": []}
            with patch.dict(os.environ, {"HMP_AMP_FRAMEWORK_SELECTION": "mixed", "HMP_AMP_INCLUDE_CUSTOM_RESOURCES_MIXED": "1"}, clear=True):
                with self.assertRaisesRegex(amp.IntegrationError, "declare frameworks including 'mixed'"):
                    amp._check_custom_resource_requirements(root, entry, staged, json.loads((staged / "package.json").read_text()))
                metadata["frameworks"] = ["mixed"]
                (staged / "arcanemp-amp.json").write_text(json.dumps(metadata))
                amp._check_custom_resource_requirements(root, entry, staged, json.loads((staged / "package.json").read_text()))

    def test_reset_to_vanilla_archives_managed_code_and_preserves_instance_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for relative in ("resources/hmp-core", "resources/custom-status"):
                path = root / relative
                path.mkdir(parents=True)
                (path / "player.json").write_text("player data")
            for relative, value in (("ArcaneMPServer", "runtime"), ("server.json", "settings"), ("data/db.json", "database"), ("uploads/server.zip", "archive"), ("backups/old.txt", "backup")):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(value)
            amp.write_state(root, {"managed_resources": ["hmp-core"], "custom_resource_owners": {"custom-status": {"codeInstalled": True, "locationPath": "resources"}}})
            amp.reset_to_vanilla(root)
            state = amp.read_state(root)
            self.assertTrue(state["framework_reset_pending"])
            self.assertFalse(state["managed_resources"])
            self.assertFalse(state["custom_resource_owners"]["custom-status"]["codeInstalled"])
            self.assertFalse((root / "resources/hmp-core").exists())
            self.assertEqual("runtime", (root / "ArcaneMPServer").read_text())
            self.assertEqual("database", (root / "data/db.json").read_text())
            self.assertEqual("archive", (root / "uploads/server.zip").read_text())
            self.assertTrue(list((root / "backups/managed-removals").glob("reset-to-vanilla-*")))

    def test_factory_reset_confirmation_and_recoverable_scope_preserve_user_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "resources/hmp-core").mkdir(parents=True)
            (root / "resources/hmp-core/code.js").write_text("managed code")
            for relative, value in (("ArcaneMPServer", "runtime"), ("server.json", "settings"), ("data/player.json", "player"), ("uploads/source.zip", "upload"), ("instance.secret", "credential"), ("unmanaged.keep", "keep")):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(value)
            amp.write_state(root, {"managed_resources": ["hmp-core"], "server_runtime_files": ["ArcaneMPServer"]})
            with patch.dict(os.environ, {}, clear=True), patch("amp_arcanemp.require_server_stopped"):
                with self.assertRaisesRegex(amp.IntegrationError, "requires typing FACTORY RESET"):
                    amp.factory_reset(root)
            with patch.dict(os.environ, {"HMP_AMP_FACTORY_RESET_CONFIRMATION": "FACTORY RESET"}, clear=True), patch("amp_arcanemp.require_server_stopped"):
                amp.factory_reset(root)
            state = amp.read_state(root)
            backup = root / state["factory_reset_backup"]
            self.assertTrue((backup / "runtime/ArcaneMPServer").is_file())
            self.assertTrue((backup / "frameworks/resources/hmp-core/code.js").is_file())
            self.assertFalse((root / "ArcaneMPServer").exists())
            for relative, value in (("server.json", "settings"), ("data/player.json", "player"), ("uploads/source.zip", "upload"), ("instance.secret", "credential"), ("unmanaged.keep", "keep")):
                self.assertEqual(value, (root / relative).read_text())

    def test_framework_removal_archives_code_and_retains_player_data_in_recovery_copy(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            resource = root / "resources/hmp-core"
            resource.mkdir(parents=True)
            (resource / "data").mkdir()
            (resource / "data/player.json").write_text("player record")
            amp.write_state(root, {"managed_resources": ["hmp-core"]})
            amp.remove_framework(root, "foundations")
            self.assertFalse(resource.exists())
            archives = list((root / "backups/managed-removals").glob("foundations-*"))
            self.assertEqual(1, len(archives))
            self.assertEqual("player record", (archives[0] / "resources/hmp-core/data/player.json").read_text())
            self.assertIn("foundations", amp.read_state(root)["removed_components_pending"])

    def test_update_all_installed_checks_both_inactive_frameworks_without_activation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            amp.write_state(root, {"managed_resources": ["hmp-core"], "academy_managed_resources": ["academy-core"]})
            runtime = {"arcane_version": "1.15.1", "runtime_sha256": "cached"}
            with patch.dict(os.environ, {"HMP_AMP_FRAMEWORK_SELECTION": "vanilla", "HMP_AMP_ACADEMY_SOURCE_AUTHORIZED": "1"}, clear=True), \
                 patch("amp_arcanemp.require_server_stopped"), \
                 patch("amp_arcanemp.compatible_runtime_info", return_value=runtime), \
                 patch("amp_arcanemp.resolve_foundations_version", return_value="v0.12.0"), \
                 patch("amp_arcanemp.check_database"), \
                 patch("amp_arcanemp.install_foundations") as foundations_install, \
                 patch("amp_arcanemp.academy_source_status", return_value={"availableCommit": amp.academy_catalog()["sourceCommit"]}), \
                 patch("amp_arcanemp.install_academy") as academy_install:
                amp._update_action_impl(root, "frameworks-update-all")
            foundations_install.assert_called_once_with(root, "v0.12.0", update=True)
            academy_install.assert_called_once_with(root, allow_inactive=True)

    def test_server_identity_apply_preserves_legacy_name_metadata_without_claiming_support(self):
        config = json.loads(Path("arcanempconfig.json").read_text(encoding="utf-8"))
        getting_started = [item for item in config if item["Category"] == "01 Getting Started"]
        self.assertNotIn("ServerName", {item["FieldName"] for item in getting_started})
        values = dict(line.split("=", 1) for line in Path("arcanemp.kvp").read_text(encoding="utf-8").splitlines() if "=" in line and not line.startswith("#"))
        environment = json.loads(values["App.EnvironmentVariables"])
        self.assertNotIn("HMP_AMP_SERVER_NAME", environment)
        original = {"host": "0.0.0.0", "port": 27015, "map": "", "maxplayers": 32,
                    "server-token": "existing-token", "password": "", "package-secret": "existing-secret",
                    "name": "Operator metadata", "server-name": "Legacy metadata", "description": "Keep this"}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "server.json"
            path.write_text(json.dumps(original), encoding="utf-8")
            changes = {"HMP_AMP_APPLY_SERVER_SETTINGS": "1", "HMP_AMP_SERVER_HOST": "127.0.0.1",
                       "HMP_AMP_MAX_PLAYERS": "40", "HMP_AMP_SERVER_TOKEN": "new-token",
                       "HMP_AMP_JOIN_PASSWORD": "", "HMP_AMP_SERVER_PORT": "28015"}
            with patch.dict(os.environ, changes, clear=False):
                amp.update_server_config(root)
            updated = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual("Operator metadata", updated["name"])
        self.assertEqual("Legacy metadata", updated["server-name"])
        self.assertEqual("Keep this", updated["description"])
        self.assertEqual("existing-secret", updated["package-secret"])
        self.assertEqual(("127.0.0.1", 28015, 40, "new-token"), (updated["host"], updated["port"], updated["maxplayers"], updated["server-token"]))

    def test_legacy_update_labels_normalize_and_unknown_operations_fail_closed(self):
        for label, canonical in (amp.LEGACY_UPDATE_ACTION_LABELS | amp.UPDATE_ACTION_LABELS).items():
            self.assertEqual(canonical, amp.normalize_update_action(label))
        for canonical in amp.UPDATE_ACTIONS:
            self.assertEqual(canonical, amp.normalize_update_action(canonical))
        with self.assertRaisesRegex(amp.IntegrationError, "Unknown update operation"):
            amp.normalize_update_action("Install whatever")

    @unittest.skipUnless(os.name == "posix", "process group signaling is POSIX-specific")
    def test_shutdown_signal_is_forwarded_to_the_isolated_arcane_process_group(self):
        class FakeChild:
            pid = 43210
            def poll(self): return None
            def send_signal(self, signum): self.sent = signum
        child = FakeChild()
        with patch("amp_arcanemp.os.killpg") as killpg:
            amp._signal_arcane_process(child, amp.signal.SIGTERM)
        killpg.assert_called_once_with(child.pid, amp.signal.SIGTERM)

    def test_shutdown_exit_classification_reports_forced_termination(self):
        amp.validate_arcane_exit(0)
        amp.validate_arcane_exit(-amp.signal.SIGTERM)
        amp.validate_arcane_exit(-amp.signal.SIGINT)
        with self.assertRaisesRegex(amp.IntegrationError, "SIGKILL"):
            amp.validate_arcane_exit(-getattr(amp.signal, "SIGKILL", 9))
        with self.assertRaisesRegex(amp.IntegrationError, "unexpectedly"):
            amp.validate_arcane_exit(1)

    def test_amp_shutdown_uses_sigterm_and_process_group_isolation(self):
        values = dict(line.split("=", 1) for line in Path("arcanemp.kvp").read_text(encoding="utf-8").splitlines() if "=" in line and not line.startswith("#"))
        self.assertEqual("SIGTERM", values["App.ExitMethod"])
        self.assertNotIn("App.ExitString", values)
        self.assertIn("start_new_session=(os.name == \"posix\")", Path("amp_arcanemp.py").read_text(encoding="utf-8"))

    def test_apply_configuration_installs_only_missing_selected_academy_modules(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "ArcaneMPServer").write_bytes(b"runtime")
            values = {"HMP_AMP_FRAMEWORK_SELECTION": "academy", "HMP_AMP_ENABLE_FOUNDATIONS": "0",
                      "HMP_AMP_ENABLE_ACADEMY": "1", "HMP_AMP_ENABLE_CUSTOM_RESOURCES": "0",
                      "HMP_AMP_ACADEMY_SOURCE_AUTHORIZED": "1"}
            with patch.dict(os.environ, values, clear=True):
                with ExitStack() as stack:
                    stack.enter_context(patch("amp_arcanemp.requested_foundation_resources", return_value=("disabled", {})))
                    stack.enter_context(patch("amp_arcanemp.requested_gamemode_resources", return_value={}))
                    stack.enter_context(patch("amp_arcanemp.requested_academy_resources", return_value={"academy-actions"}))
                    stack.enter_context(patch("amp_arcanemp.read_state", return_value={"academy_managed_resources": []}))
                    install = stack.enter_context(patch("amp_arcanemp.install_academy"))
                    stack.enter_context(patch("amp_arcanemp.sync_academy_state"))
                    stack.enter_context(patch("amp_arcanemp.validate_academy_resources"))
                    stack.enter_context(patch("amp_arcanemp.validate_resources"))
                    amp.reconcile(root)
                install.assert_called_once_with(root)


if __name__ == "__main__":
    unittest.main()








