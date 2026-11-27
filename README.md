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
- Optional pinned Foundations install/update from the official `arcane-mp/foundations` GitHub release after compatibility and archive checks.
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
- For Foundations, MySQL 8.x or MariaDB 10.6+ on loopback or a private network; `mysql-client` is required for authenticated preflight and `mysqldump` backups.
- A compatible official ArcaneMP Linux server archive uploaded by the operator.
- Foundations version compatible with the ArcaneMP runtime. Check the upstream compatibility matrix before changing the pinned version.

The Ryzen 7 9700X and 64 GB RAM do not require template-specific tuning. Capacity and player limits depend on the selected release, resources, and workload; the template caps `maxplayers` at ArcaneMP's documented maximum of 128.

## Install the template into AMP

1. In AMP's main instance, open **Configuration → Instance Deployment**, add `procoder-uk/ArcaneMP-AMP:main` as a configuration repository, and refresh available templates. The repository manifest intentionally leaves `prefix` empty, following the official AMPTemplates repository convention, so AMP displays the KVP name directly without adding a repository prefix and slash.
2. Create a Linux ArcaneMP instance from **ArcaneMP - Hogwarts Legacy Multiplayer**. Give it a unique port; AMP reserves both TCP and UDP for the allocation.
3. Upload the official server Linux ZIP using the AMP file manager/SFTP to a path owned by that instance account.
4. In **Installation**, set **Manual ArcaneMP Linux archive path** to that uploaded file and run **Update**. The helper imports it once, keyed by SHA-256. Clear the field after import.
5. Ensure the instance account can write its own root, then start. The helper sets the library search path, changes to the server working directory, validates configured resources, and replaces itself with `ArcaneMPServer` so AMP sees the server process and console directly.
6. Open the selected game port through the host firewall over **UDP and TCP**. The database port is not an AMP application port and must not be publicly exposed.

AMP's Generic Module `UpdateSources` fetches the helper and AutoMap seed `server.json` from the reviewed immutable Git commit `7e542c69b3f4ff665b1d247a0e110b7635fca932`. When changing either file, update the pinned raw URLs in `arcanempupdates.json` to the new reviewed commit before distributing the template.

## Server settings

The generated `server.json` follows the official ArcaneMP schema. `host`, `port`, `maxplayers`, `server-token`, and `password` are mapped as documented; ArcaneMP writes the complete default schema on first start. The helper only enforces the AMP allocated port and preserves unrelated config keys.

ArcaneMP uses the same port for UDP gameplay and TCP downloads/information API. AMP port reservation is both protocols. Do not configure an `apiport`; current ArcaneMP releases ignore that old setting.

AMP instances give you native monitoring/restart scheduling. Configure restart schedules and crash handling in AMP's instance settings rather than adding a second supervisor.

## Foundations

Foundations is the scripting/resource pack, not the underlying MafiaHub C++ framework. It remains off by default.

1. Create an empty UTF-8 `hogwartsmp` database and a dedicated non-root user scoped to that database, following upstream [DATABASE.md](https://github.com/arcane-mp/foundations/blob/main/DATABASE.md). Do not import a schema.
2. Set the ArcaneMP host version under **Installation** to the exact runtime release, then set the database fields under **Framework Settings**. AMP Update verifies that pair against the selected release's official compatibility matrix. The helper accepts loopback/private network database hosts only, validates identifiers and port, and runs a real `SELECT 1` through `mysql` before startup. It never opens or publishes the database port.
3. Set **Enable Foundations**. Either manually install the complete pack through the official process, or set **Automatically install Foundations** and run AMP **Update**. The version must be an exact tag such as `v0.12.0`.
4. To upgrade, set the target version, enable automatic updates, and run AMP **Update**. If enabled, the helper requires a successful `mysqldump` backup first. It then installs the whole pack, checks release/resource versions and manifest dependencies, and retains the prior code under `backups/`.
5. Start and wait for every database-backed resource to report ready. Do not admit players if any resource reports startup failure.

Turning Foundations off parks only the adapter-managed `hmp-*` code outside `resources/` so ArcaneMP does not load its database-dependent scripts. Turning it back on restores that code. No DB, player data, resource config, or custom resource is removed. Custom resources remain enabled independently and can run in vanilla mode.

Foundations automatically discovers resources and uses manifest `resourceDependencies` and priorities for load order. This integration verifies resource manifests, dependency presence/version, required scripts, the expected complete pack size, and the database before launch. The actual execution order is determined by the ArcaneMP loader.

## Resource policy

- First-party Foundations resources use the upstream `hmp-*` namespace and are updated together as a versioned set.
- Custom/standalone resources are direct child directories of `resources/` whose names do not begin `hmp-`; the ArcaneMP loader discovers these automatically.
- The helper never overwrites a resource not recorded as adapter-managed and does not remove custom directories during updates.
- Their manifests must name the directory correctly; declared dependencies must exist and satisfy the requested version.
- Disabling **Enable custom resources** blocks startup while custom directories remain installed; it does not delete them.
- Resources are not sandboxed against one another by AMP. Only install code you trust.

## Backups and rollback

- Before configured Foundations updates, `mysqldump` writes a mode-0600 SQL backup under `backups/` and copies `data/hmp-*.json` configuration files.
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
- Compatibility is checked during AMP Update using the exact ArcaneMP version field and the selected Foundations release's `COMPATIBILITY.md`; the field must match the imported server binary.
- Resource dependency validation checks declared graph edges; only ArcaneMP's loader can verify actual runtime ordering and script initialization.

## Official references

- [AMP Generic Module configuration](https://github.com/CubeCoders/AMP/wiki/Configuring-the-%27Generic%27-AMP-module)
- [AMP Generic Module templates](https://github.com/CubeCoders/AMPTemplates)
- [ArcaneMP server hosting](https://docs.arcane.mp/guides/hosting-a-server/run-a-server/)
- [ArcaneMP server configuration](https://docs.arcane.mp/guides/hosting-a-server/configuration/)
- [Foundations installation](https://github.com/arcane-mp/foundations/blob/main/INSTALL.md)
- [Foundations database](https://github.com/arcane-mp/foundations/blob/main/DATABASE.md)
- [Foundations compatibility](https://github.com/arcane-mp/foundations/blob/main/COMPATIBILITY.md)

