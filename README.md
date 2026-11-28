# ArcaneMP AMP Generic Module

Custom Linux-only AMP template for the ArcaneMP Hogwarts Legacy dedicated server, with optional HMP Foundations integration.

## Status

ArcaneMP 1.15.1 has been installed and started in vanilla mode on AMP 2.8.0.10 Proteus on Ubuntu 24.04.5. Foundations resource modes, custom replacements, and update/rollback flows still require their own live verification. Automated checks do not establish those live behaviors.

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
- A separate **Database Setup** category for private MySQL connection details, explicit database validation, protected backups, and opt-in database access for standalone custom resources.
- Dependency and built-script validation for Foundations and standalone resources. ArcaneMP's own manifest loader remains responsible for runtime dependency ordering.
- Reversible Foundations disable: all active `hmp-*` resources, including a manually installed partial pack, are parked outside the loader's `resources/` tree and restored when re-enabled. Player data, databases, resource config, and custom resources are not deleted.
- Previous Foundations code is retained under `backups/` after pack updates. Database migrations are forward-only; restore a matching SQL backup if a code rollback also needs the database schema reversed.
- First-start setup is grouped in a first-position **Getting Started** category with supported AMP sub-tabs for runtime install, identity, MafiaHub listing and framework selection. Existing setting identifiers are retained; Foundations users must explicitly select Foundations before their first post-refresh Update.
- A modular Eternal Academy RP integration is pinned to an immutable upstream commit, default-off, permission-gated, and managed through the same AMP Update task. It audits 30 modular resources, inferred dependencies, custom replacement manifests, local data preservation, and code rollback; `academy-management` is blocked for unsafe upstream behavior and no live runtime compatibility is claimed.

AMP provides per-instance start/stop/restart, live console, CPU/RAM monitoring, crash recovery policy, and scheduled restarts through its normal instance features. Create each server as a separate AMP instance with a unique port.

## Getting Started

The **Getting Started** category is first in AMP's sidebar. Upload the official Linux runtime through AMP File Manager, set its path in **Getting Started → Install Server**, optionally enter an official checksum, select **Install / Update ArcaneMP from uploaded ZIP** in **Server and Framework Updates**, save, then run **Status → Update**. See the [step-by-step setup and launch checklist](docs/GETTING-STARTED.md) for the first start, MafiaHub key, server identity, database requirements and firewall scope.

The official ArcaneMP 1.15.1 schema does not document a `server-name` key. `ServerToken` is the MafiaHub `server-token`; `package-secret` is a distinct resource-package key already stored in `server.json`. The helper keeps both secrets out of console logs and preserves `package-secret` when applying AMP identity settings. AMP Generic Module supports field descriptions and subcategory tabs, but no documented display-only information panels or live readiness checklist; static instructions are linked from the settings.

## Requirements

- AMP 2.8.0.10 Proteus Generic Module on Linux x86-64.
- Ubuntu 24.04 or newer (ArcaneMP requires glibc 2.38+); the requested 24.04.5 environment meets the documented OS baseline.
- AMP instance process runs as a non-root account. Startup refuses root.
- `python3` on the AMP host (Ubuntu's system Python is used as the launcher/helper runtime).
- ArcaneMP's documented Ubuntu runtime packages: `ca-certificates`, `libcurl4t64`, `libssh2-1`, `libssl3t64`, `libstdc++6`, `zlib1g`, and `unzip`. The uploaded archive supplies its matching `libnode.so.*`; keep it beside `ArcaneMPServer` and `crashpad_handler`.
- For database-backed Foundations/custom resources, MySQL 8.x or MariaDB 10.6+ on loopback or a private network; `mysql-client` is required for authenticated preflight and `mysqldump` backups.
- A compatible official ArcaneMP Linux server archive uploaded by the operator.
- Foundations version compatible with the ArcaneMP runtime. Check the upstream compatibility matrix before changing the pinned version.

The Ryzen 7 9700X and 64 GB RAM do not require template-specific tuning. Capacity and player limits depend on the selected release, resources, and workload; the template caps `maxplayers` at ArcaneMP's documented maximum of 128.

## Install the template into AMP

1. In AMP's main instance, open **Configuration → Instance Deployment**, add `procoder-uk/ArcaneMP-AMP:main` as a configuration repository, and refresh available templates. The repository manifest intentionally leaves `prefix` empty, following the official AMPTemplates repository convention, so AMP displays the KVP name directly without adding a repository prefix and slash.
2. Create a Linux ArcaneMP instance from **ArcaneMP - Hogwarts Legacy Multiplayer**. Give it a unique port; AMP reserves both TCP and UDP for the allocation.
3. Download `server-linux.zip` from the official ArcaneMP Discord distribution, then upload it through this instance's AMP **File Manager** to a path such as `uploads/server-linux.zip`. The helper never downloads or executes the archive.
4. In **Getting Started → Install Server**, set **Uploaded ArcaneMP Linux ZIP path** to `uploads/server-linux.zip`; if the official Discord announcement supplies a SHA-256, enter it in **Uploaded ArcaneMP ZIP SHA-256**. Select **Install / Update ArcaneMP from uploaded ZIP** under **Server and Framework Updates**, save, then click the instance **Status → Update** action. Review the console/update output for validation, backup, and install results. If no official digest is supplied, the helper reports that authenticity could not be independently verified. Clear the ZIP path and checksum and remove the upload through AMP after a successful import if you no longer need it.
5. Ensure the instance account can write its own root, then start. The helper launches ArcaneMP as a monitored child in the instance working directory and forwards live stdin/stdout/stderr to AMP. After the readiness message it detects the runtime/framework versions from ArcaneMP's local information API. Confirm child CPU/RAM reporting on the target AMP release.
6. Open the selected game port through the host firewall over **UDP and TCP**. The database port is not an AMP application port and must not be publicly exposed.

AMP Generic Module `UpdateSources` fetch the helper, seed `server.json`, and pinned Foundations resource catalog from one immutable repository commit. The final source commit is recorded in `arcanempupdates.json`; update all three references together whenever these files change.

Generic Module custom setting interpolation uses `{{SettingName}}` (for example `{{UpdateAction}}`) in command arguments and environment variable values. Built-in AMP values retain the `$` prefix, such as `{{$FullBaseDir}}` and `{{$ServerPort}}`. The helper rejects unresolved placeholders and malformed boolean settings rather than silently using defaults. This matches the official Generic Module guide and current CubeCoders template examples; the exact behavior still needs confirmation on the deployed AMP build.

## Update management in AMP

AMP's documented Generic Module interface supplies update stages but does not document per-template custom action buttons or live read-only version fields. The supported interface is therefore the **Update operation** selector in **Configuration → Server and Framework Updates**, followed by the normal instance **Status → Update** action. Results and detected versions appear in AMP's update/console output.

- **Check versions and compatibility** reports the imported ArcaneMP executable/build and embedded Node.js details and checks published Foundations releases against the pinned compatible catalog.
- **Install / Update ArcaneMP from uploaded ZIP** consumes the official ZIP you uploaded inside this instance. Enter the official SHA-256 when provided by ArcaneMP; a mismatch blocks the import. It validates the runtime layout and ELF architecture, backs up the existing executable and matching libraries, swaps only known runtime files, and recovers the old set after a failed or interrupted install. Foundations must be disabled before changing the game runtime; start vanilla once after import to detect the new API version before enabling the framework again.
- **Rollback ArcaneMP runtime** restores the last retained executable/library set. Disable Foundations first and start vanilla once after rollback for fresh compatibility detection.
- **Update Foundations** only offers the release represented by the version-pinned catalog. It checks the runtime compatibility, release archive digest, resource manifests, free space, and database connectivity; backs up SQL/config and old resource code; keeps each resource's enabled/parked location and custom replacement; and restores prior code if the transaction fails. It refuses to run while ArcaneMP is active.
- **Rollback Foundations code** restores the latest retained official code set while keeping the current selection and custom replacement sources. It cannot reverse database migrations; restore the matching SQL dump if schema rollback is needed.
- **Validate / reconcile settings** applies normal enable/disable, selection, install-on-first-use and configured automatic-update behavior. **Automatically update Foundations** is off by default. If enabled, it remains pinned to the same verified catalog and still performs compatibility and backup checks.

Updates are serialized with server start/stop and other update operations per instance. Uploaded archives stay inside the AMP instance and are never run as programs. Keep an external instance/database backup before a production update.

## Server settings

The generated `server.json` follows the official ArcaneMP schema. Host, player count, `server-token` and `password` are exposed as first-start settings; the MafiaHub key remains password-type and blank keeps the server unlisted. `package-secret` is distinct and preserved in `server.json`; it derives the resource package key, falls back to `server-token` when blank, and changing it forces resource downloads again. There is no documented `server-name` key in the current schema. The helper synchronizes AMP's allocated port and preserves unrelated JSON keys.

ArcaneMP uses the same port for UDP gameplay and TCP downloads/information API. AMP port reservation is both protocols. Do not configure an `apiport`; current ArcaneMP releases ignore that old setting.

AMP instances give you native monitoring/restart scheduling. Configure restart schedules and crash handling in AMP's instance settings rather than adding a second supervisor.

## Foundations

HMP Foundations is a separate resource pack, not the underlying MafiaHub C++ framework, and remains disabled by default. The current supported catalog is **v0.12.0**. Its matrix still says “HogwartsMP scripting host 1.11 or newer”; ArcaneMP 1.15.1 passes that numeric floor under the product-lineage interpretation, but the v0.12.0 matrix does not list an explicit ArcaneMP 1.15.1 pair. Treat this as a documented-range match with a lineage inference, pending live verification. MafiaHub Framework 16.2.0+ is also required for the resource UI asset scheme.

The supplied Linux runtime embeds Node.js 26.12.1 in `libnode.so.147`. The Foundations matrix names Node.js 22; its README says Node 22-targeted generated resources run on newer embedded host runtimes. This is documented forward compatibility, not a live runtime result. The integration detects ArcaneMP `mod_version` and MafiaHub `framework_version` from the local information API after a successful vanilla start, cross-checks the API version against binary markers, and binds the result to the imported binary SHA-256.

Choose a mode under **Foundations → General Settings**:

- **Disabled**: vanilla ArcaneMP. No DB setup is required. Active `hmp-*` resources are parked outside loader discovery and preserved.
- **Full**: all 30 official v0.12.0 core resources, updated as one pinned set. Optional gamemodes remain off unless selected in **Foundations → Gamemodes**.
- **Custom**: select resources individually. The core trio (`hmp-mysql`, `hmp-lib`, `hmp-core`) is required. Optional dependency closure and load priorities are validated. Each resource can use its official version or an instance-relative custom replacement path.

To enable Foundations, first start vanilla once so the server API version can be detected. Then configure an empty MySQL 8.x/MariaDB 10.6+ database and a database-scoped user, select Full or Custom, and run AMP **Update**. Compatibility is checked against the official matrix and the core/gamemode archive SHA-256 digests are pinned. Example JSON files are copied to `data/` only when absent. The helper checks DB connectivity before framework startup and does not open a database port.

## Database Setup

Connection settings now live in the separate **Database Setup** sidebar category; the `hmp-mysql` resource toggle remains under **Foundations → Database Settings**. The setting fields keep their existing identifiers, so refreshing an existing instance retains their values. Selecting a host, schema or username does not create a database service, schema, account or grants. AMP has no integrated database provisioning interface ([CubeCoders support response](https://discourse.cubecoders.com/t/is-there-a-built-in-mysql-database-intergration/8191)), though the official [AMPTemplates MariaDB template](https://github.com/CubeCoders/AMPTemplates/blob/main/mariadb.kvp) can run MariaDB as a separate AMP service instance. It does not create this game instance's schema or user automatically. That template currently declares `App.ApplicationIPBinding=0.0.0.0`; administrators must review and restrict its binding/firewall before starting it, rather than assuming the template is private by default.

Prefer an already-managed private database or a separately administered database container on an isolated/private network. Avoid binding/publishing port 3306 on public interfaces; do not add it to UFW or OVH firewall rules. The per-instance helper rejects public-address database endpoints. If the existing host MariaDB service is used, it must be installed/administered by the host administrator rather than the unprivileged game instance. Give each ArcaneMP instance its own schema and least-privilege account.

Use **Validate database connection** in **Server and Framework Updates → Update operation**, save, then click **Status → Update** to run an authenticated `SELECT 1` check. **Back up database now** performs a private mode-0600 `mysqldump` under the instance's `backups/` directory even if automatic pre-update backups are disabled. Automatic backup before Foundations updates is controlled by the separate checkbox in **Database Setup**. Foundations remains off by default; when both Foundations and **Enable database for standalone custom resources** are off, the helper neither requires a DB nor passes `HMP_MYSQL_*` credentials to ArcaneMP. Enable that opt-in only if an enabled standalone custom resource consumes those variables.

Foundations resource code may run its own schema migrations on server startup. The integration backs up before an automatic framework code update/first startup after a code change when backup is enabled, and provides the manual backup action. It does not run migrations itself, provision schemas, or automatically restore SQL. Code rollback does not reverse migrations; stop the game server and restore the matching SQL dump using a database administrator's client if schema rollback is needed. Never put a database password on a command line or in source control.

The two official optional v0.12.0 gamemodes are **hmp-gauntlet** (cooperative wave survival) and **hmp-quidditch** (server-authoritative Quidditch). Each has an independent AMP toggle in **Foundations → Gamemodes**, stays pinned to the same version as the core pack, and is parked outside active resource discovery when disabled.

Set a unique bootstrap secret of at least 16 bytes if using the official `hmp-admin` bootstrap flow. The helper sets the upstream recommended `HMP_ADMIN_REQUIRE_VERIFIED=true` and `HMP_ADMIN_UNSAFE_ASSERTED_BANS=false` defaults.

To disable Foundations, turn off **Enable Foundations** and run AMP **Update**. Active `hmp-*` code is parked without deleting resources, configuration, player data, or database tables. Re-enable to restore the selected set. Automatic updates preserve prior code and replacement sources; code rollback does not reverse database migrations.

See [Foundations compatibility and resource reference](docs/FOUNDATIONS-COMPATIBILITY.md) for the complete manifest table, dependencies, replacement rules, legacy conflicts, runtime evidence, and live-test boundary.

See [installation](docs/INSTALLATION.md), [custom resource development](docs/CUSTOM-RESOURCE-DEVELOPMENT.md), and [server update and rollback](docs/SERVER-UPDATES-ROLLBACK.md) for the complete operator and developer procedures.

## Eternal Academy RP

Academy is a separate optional framework with 30 upstream modular `academy-*` directories and a legacy monolithic `hogwarts-rp` tree. It is off by default, mutually exclusive with Foundations, and installed only from an immutable commit after the operator confirms they have source permission. The public source currently has no license file or published release, its manifests do not declare dependency contracts, and ArcaneMP compatibility is unverified. A hard-coded admin account, machine-specific secret path and missing whitelist dependencies cause the `academy-management` resource to be blocked. See the [full source/compatibility audit, module catalog, update procedure and limitations](docs/ETERNAL-ACADEMY-RP.md).

## Resource policy


All framework settings are grouped under one **Foundations** sidebar category. AMP's supported Generic Module subcategories provide ordered tabs for General Settings, Database Settings, Core Resources, Administration Resources, Characters and Players, Communication Resources, Economy Resources, Gameplay Resources, Inventory Resources, User Interface Resources, Gamemodes, and Custom Resource Replacements. `Enable Foundations` is the first control. AMP's manifest has no documented conditional-visibility or collapsible-section support, so the controls remain visible when Foundations is disabled; the helper still enforces the disabled mode at runtime. Full mode enables the whole versioned pack; Custom mode applies individual toggles and blocks missing transitive dependencies or cycles. Disabled resources are parked outside active discovery.

Vanilla standalone custom resources use direct child directories under `resources/` with names outside the reserved `hmp-*` namespace. Their manifests, script paths, client asset patterns, dependencies, and version pins are validated. Known legacy/demo overlaps are blocked while Foundations is on; no files are automatically deleted.

A replacement path must stay inside the AMP instance, outside active/parked resource paths, and declare the official resource's exports and pinned dependencies. The helper snapshots previous active variants and never updates the replacement source. Static manifest checks cannot prove runtime behavior; validate replacements on a disposable client/server first.

## Backups and rollback

- Before the first start on updated Foundations code (and therefore before any new code can run migrations), `mysqldump` writes a mode-0600 SQL backup under `backups/` and copies `data/hmp-*.json` configuration files. A backup failure prevents the game server process from starting.
- Prior managed Foundations resource directories are retained in `backups/foundations-code-*` (up to five paths tracked in the helper state). Restore the matching complete set while the server is stopped to roll back code.
- To use the retained code through the helper, stop the AMP instance, disable automatic Foundations updates, and run `python3 amp_arcanemp.py rollback --root <instance-root>` as its owner. Select the restored version in AMP and run **Update** to revalidate compatibility before starting. Rollback is reversible and retains the replaced code as the next rollback entry.
- Foundations migrations are forward-only. A code rollback does not reverse a schema migration. Restore the SQL backup from the same pre-update point when needed.
- Server runtime imports retain the previous executable/libraries under `backups/arcanemp-runtime/`; use the AMP Update operation **Rollback ArcaneMP runtime** to restore them.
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




