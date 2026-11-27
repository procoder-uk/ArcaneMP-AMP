# ArcaneMP AMP Generic Module

Custom Linux-only AMP template for the ArcaneMP Hogwarts Legacy dedicated server, with optional HMP Foundations integration.

## Status

This repository is an integration candidate. The supplied Linux runtime archive was inspected for its contents, and implementation checks run locally and in CI. It has **not** been installed or exercised on AMP 2.8.0.10 Proteus, nor has it been tested on Ubuntu 24.04.5. Do not treat it as live AMP compatibility until that test is completed.

The uploaded `server-linux.zip` contains the official runtime layout with `ArcaneMPServer`, `crashpad_handler`, and the matching `libnode.so.147`. This project does not contain or redistribute that archive or any proprietary client/server binary. The archive is ignored by Git.

## What this template provides

- AMP Generic Module process lifecycle, console streaming, process monitoring, scheduled tasks, and instance isolation.
- One configurable AMP `ServerPort` reserved over both UDP and TCP, matching ArcaneMP's game and resource-download listeners.
- Manual import of an operator-uploaded official Linux ZIP. The helper rejects traversal paths, symlinks, special files, duplicate/missing runtimes, oversized archives, and unexpected runtime layouts; it stages extraction before replacing only server runtime files.
- AMP `server.json` management for bind host, game port, player limit, masterlist token, and join password.
- Foundations off by default. Vanilla mode does not validate or connect to a database.
- Foundations Disabled, Full (30 core resources), and Custom modes, with every upstream core-resource toggle and both separately packaged official gamemode toggles, dependency graph validation, replacement contracts, and version-pinned installation.
- Runtime version detection from the imported binary plus ArcaneMP's local `GET /` information API; no manually typed server version.
- SHA-256 verification of the official Foundations v0.12.0 pack and preservation of existing data/configuration.
- Database preflight using the installed `mysql` CLI, private/loopback address validation, and optional `mysqldump` backups.
- Dependency and built-script validation for Foundations and standalone resources. ArcaneMP's own manifest loader remains responsible for runtime dependency ordering.
- Reversible Foundations disable: all active `hmp-*` resources, including a manually installed partial pack, are parked outside the loader's `resources/` tree and restored when re-enabled. Player data, databases, resource config, and custom resources are not deleted.
- Previous Foundations code is retained under `backups/` after pack updates. Database migrations are forward-only; restore a matching SQL backup if a code rollback also needs the database schema reversed.

AMP provides per-instance start/stop/restart, live console, CPU/RAM monitoring, crash recovery policy, and scheduled restarts through its normal instance features. Create each server as a separate AMP instance with a unique port.

## Requirements

- AMP 2.8.0.10 Proteus Generic Module on Linux x86-64.
- Ubuntu 24.04 or newer (ArcaneMP requires glibc 2.38+); the requested 24.04.5 environment meets the documented OS baseline.
- AMP instance process runs as a non-root account. Startup refuses root.
- `python3` on the AMP host (Ubuntu's system Python is used as the launcher/helper runtime).
- ArcaneMP's documented Ubuntu runtime packages: `ca-certificates`, `libcurl4t64`, `libssh2-1`, `libssl3t64`, `libstdc++6`, `zlib1g`, and `unzip`. The uploaded archive supplies its matching `libnode.so.*`; keep it beside `ArcaneMPServer` and `crashpad_handler`.
- For Foundations, MySQL 8.x or MariaDB 10.6+ on loopback or a private network; `mysql-client` is required for authenticated preflight and `mysqldump` backups.
- A compatible official ArcaneMP Linux server archive uploaded by the operator.
- Foundations version compatible with the ArcaneMP runtime. Check the upstream compatibility matrix before changing the pinned version.

The Ryzen 7 9700X and 64 GB RAM do not require template-specific tuning. Capacity and player limits depend on the selected release, resources, and workload; the template caps `maxplayers` at ArcaneMP's documented maximum of 128.

## Install the template into AMP

1. In AMP's main instance, open **Configuration → Instance Deployment**, add `procoder-uk/ArcaneMP-AMP:main` as a configuration repository, and refresh available templates. The repository manifest intentionally leaves `prefix` empty, following the official AMPTemplates repository convention, so AMP displays the KVP name directly without adding a repository prefix and slash.
2. Create a Linux ArcaneMP instance from **ArcaneMP - Hogwarts Legacy Multiplayer**. Give it a unique port; AMP reserves both TCP and UDP for the allocation.
3. Upload the official server Linux ZIP using the AMP file manager/SFTP to a path owned by that instance account.
4. In **Installation**, set **Manual ArcaneMP Linux archive path** to that uploaded file and run **Update**. The helper imports it once, keyed by SHA-256. Clear the field after import.
5. Ensure the instance account can write its own root, then start. The helper launches ArcaneMP as a monitored child in the instance working directory and forwards live stdin/stdout/stderr to AMP. After the readiness message it detects the runtime/framework versions from ArcaneMP's local information API. Confirm child CPU/RAM reporting on the target AMP release.
6. Open the selected game port through the host firewall over **UDP and TCP**. The database port is not an AMP application port and must not be publicly exposed.

AMP Generic Module `UpdateSources` fetch the helper, seed `server.json`, and pinned Foundations resource catalog from one immutable repository commit. The final source commit is recorded in `arcanempupdates.json`; update all three references together whenever these files change.

## Server settings

The generated `server.json` follows the official ArcaneMP schema. `host`, `port`, `maxplayers`, `server-token`, and `password` are mapped as documented; ArcaneMP writes the complete default schema on first start. The helper only enforces the AMP allocated port and preserves unrelated config keys.

ArcaneMP uses the same port for UDP gameplay and TCP downloads/information API. AMP port reservation is both protocols. Do not configure an `apiport`; current ArcaneMP releases ignore that old setting.

AMP instances give you native monitoring/restart scheduling. Configure restart schedules and crash handling in AMP's instance settings rather than adding a second supervisor.

## Foundations

HMP Foundations is a separate resource pack, not the underlying MafiaHub C++ framework, and remains disabled by default. The current supported catalog is **v0.12.0**. Its matrix still says “HogwartsMP scripting host 1.11 or newer”; ArcaneMP 1.15.1 passes that numeric floor under the product-lineage interpretation, but the v0.12.0 matrix does not list an explicit ArcaneMP 1.15.1 pair. Treat this as a documented-range match with a lineage inference, pending live verification. MafiaHub Framework 16.2.0+ is also required for the resource UI asset scheme.

The supplied Linux runtime embeds Node.js 26.12.1 in `libnode.so.147`. The Foundations matrix names Node.js 22; its README says Node 22-targeted generated resources run on newer embedded host runtimes. This is documented forward compatibility, not a live runtime result. The integration detects ArcaneMP `mod_version` and MafiaHub `framework_version` from the local information API after a successful vanilla start, cross-checks the API version against binary markers, and binds the result to the imported binary SHA-256.

Choose a mode under **Framework Settings**:

- **Disabled**: vanilla ArcaneMP. No DB setup is required. Active `hmp-*` resources are parked outside loader discovery and preserved.
- **Full**: all 30 official v0.12.0 core resources, updated as one pinned set. Optional gamemodes remain off unless selected in **Foundations Gamemodes**.
- **Custom**: select resources individually. The core trio (`hmp-mysql`, `hmp-lib`, `hmp-core`) is required. Optional dependency closure and load priorities are validated. Each resource can use its official version or an instance-relative custom replacement path.

To enable Foundations, first start vanilla once so the server API version can be detected. Then configure an empty MySQL 8.x/MariaDB 10.6+ database and a database-scoped user, select Full or Custom, and run AMP **Update**. Compatibility is checked against the official matrix and the core/gamemode archive SHA-256 digests are pinned. Example JSON files are copied to `data/` only when absent. The helper checks DB connectivity before framework startup and does not open a database port.

The two official optional v0.12.0 gamemodes are **hmp-gauntlet** (cooperative wave survival) and **hmp-quidditch** (server-authoritative Quidditch). Each has an independent AMP toggle, stays pinned to the same version as the core pack, and is parked outside active resource discovery when disabled.

Set a unique bootstrap secret of at least 16 bytes if using the official `hmp-admin` bootstrap flow. The helper sets the upstream recommended `HMP_ADMIN_REQUIRE_VERIFIED=true` and `HMP_ADMIN_UNSAFE_ASSERTED_BANS=false` defaults.

To disable Foundations, turn off **Enable Foundations** and run AMP **Update**. Active `hmp-*` code is parked without deleting resources, configuration, player data, or database tables. Re-enable to restore the selected set. Automatic updates preserve prior code and replacement sources; code rollback does not reverse database migrations.

See [Foundations compatibility and resource reference](docs/FOUNDATIONS-COMPATIBILITY.md) for the complete manifest table, dependencies, replacement rules, legacy conflicts, runtime evidence, and live-test boundary.

## Resource policy

The 30 upstream resources appear in AMP's **Framework Resources** categories: Core Framework, Database, Administration, Characters and Players, Economy, Inventory, Gameplay, User Interface, and Communication. Full mode enables the whole versioned pack; Custom mode applies individual toggles and blocks missing transitive dependencies or cycles. Disabled resources are parked outside active discovery.

Vanilla standalone custom resources use direct child directories under `resources/` with names outside the reserved `hmp-*` namespace. Their manifests, script paths, client asset patterns, dependencies, and version pins are validated. Known legacy/demo overlaps are blocked while Foundations is on; no files are automatically deleted.

A replacement path must stay inside the AMP instance, outside active/parked resource paths, and declare the official resource's exports and pinned dependencies. The helper snapshots previous active variants and never updates the replacement source. Static manifest checks cannot prove runtime behavior; validate replacements on a disposable client/server first.

## Backups and rollback

- Before the first start on updated Foundations code (and therefore before any new code can run migrations), `mysqldump` writes a mode-0600 SQL backup under `backups/` and copies `data/hmp-*.json` configuration files. A backup failure prevents the game server process from starting.
- Prior managed Foundations resource directories are retained in `backups/foundations-code-*` (up to five paths tracked in the helper state). Restore the matching complete set while the server is stopped to roll back code.
- To use the retained code through the helper, stop the AMP instance, disable automatic Foundations updates, and run `python3 amp_arcanemp.py rollback --root <instance-root>` as its owner. Select the restored version in AMP and run **Update** to revalidate compatibility before starting. Rollback is reversible and retains the replaced code as the next rollback entry.
- Foundations migrations are forward-only. A code rollback does not reverse a schema migration. Restore the SQL backup from the same pre-update point when needed.
- Server runtime imports replace only the known runtime files and retain prior binaries only during the atomic switch; back up the instance before changing ArcaneMP releases.
- Never put database credentials or the masterlist token in source control or support logs.

## Development and validation

Run locally with Python 3.12+:

```sh
python -m py_compile amp_arcanemp.py tests/test_amp_arcanemp.py
python -m unittest discover -s tests -v
```

GitHub Actions runs these checks on Ubuntu 24.04. Tests validate KVP embedded JSON, port/update-source JSON, fixture archive safety/rollback, vanilla and Foundations launch checks, resource dependencies, and mocked Foundations install/rollback. They do not run proprietary binaries, connect to a real database, or launch AMP. Before claiming compatibility, test on a disposable AMP 2.8.0.10 Proteus instance: deployment, import, start/ready, console, graceful stop, restart, CPU/RAM monitoring, crash recovery, scheduled restart, two instances on different ports, vanilla/custom resource startup, Foundation DB failure/success, update backup, and disable/re-enable data preservation.

## Deployment guides

- [Controlled OVH deployment](docs/DEPLOYMENT-OVH.md) covers AMP repository setup, manual runtime import, vanilla validation, Tailscale-only administration, UFW/OVH/Docker firewall considerations, optional private database setup, Foundations, rollback, and a first-deployment checklist.
- [Troubleshooting](docs/TROUBLESHOOTING.md) covers template discovery, runtime import, launch, connectivity, Foundations, database, and rollback errors.

## Known limits and unverified behavior

- Live behavior against AMP 2.8.0.10 Proteus and Ubuntu 24.04.5 has not been tested. Generic Module token substitution, setting-manifest rendering, update executable argument parsing, and readiness matching must be confirmed on that AMP build.
- Runtime archive source is manual because official ArcaneMP server binaries are distributed through the official ArcaneMP release channel; this project does not mirror them.
- Foundations API/release ZIP handling uses GitHub's public release API. The selected ZIP is discovered by its `foundations` filename and validated by contents; if upstream changes asset naming/shape, update will fail before replacing resources.
- The database check requires the MySQL command-line client. TLS setup for remote databases is managed by the system MySQL client configuration; only private/loopback endpoints are accepted.
- AMP template settings are not a secret vault. Restrict AMP instance/settings access and file permissions; credentials are passed only to the instance process environment and MySQL client environment.
- Compatibility uses detected ArcaneMP `mod_version` and MafiaHub `framework_version` from the local information API, cross-checked against binary build metadata and the pinned Foundations matrix. AMP reports status in the live console because a supported dynamic read-only Generic Module setting is unavailable.
- Resource dependency validation checks declared graph edges; only ArcaneMP's loader can verify actual runtime ordering and script initialization.

## Official references

- [AMP Generic Module configuration](https://github.com/CubeCoders/AMP/wiki/Configuring-the-%27Generic%27-AMP-module)
- [AMP Generic Module templates](https://github.com/CubeCoders/AMPTemplates)
- [ArcaneMP server hosting](https://docs.arcane.mp/guides/hosting-a-server/run-a-server/)
- [ArcaneMP server configuration](https://docs.arcane.mp/guides/hosting-a-server/configuration/)
- [Foundations installation](https://github.com/arcane-mp/foundations/blob/main/INSTALL.md)
- [Foundations database](https://github.com/arcane-mp/foundations/blob/main/DATABASE.md)
- [Foundations compatibility and resource reference](docs/FOUNDATIONS-COMPATIBILITY.md)
- [Official Foundations v0.12.0 compatibility matrix](https://github.com/arcane-mp/foundations/blob/v0.12.0/COMPATIBILITY.md)

