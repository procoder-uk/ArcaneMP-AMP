# ArcaneMP AMP Generic Module

A custom [CubeCoders AMP](https://cubecoders.com/AMP) Generic Module template for running the official ArcaneMP dedicated server on Linux, with optional HMP Foundations, audited Eternal Academy RP source support, and an instance-local manager for reviewed custom resources.

> **Support boundary:** Linux x86-64 is the only platform configured by this template. ArcaneMP 1.15.1 has previously been installed and started on AMP 2.8.0.10 Proteus; this repository's automated tests do not replace repeatable live AMP/ArcaneMP compatibility testing. Windows is not supported by this template. Mixture mode is intentionally blocked. No ArcaneMP server binaries are included or downloaded here.

## Features

- Native AMP Generic Module start, stop, restart, console, monitoring, scheduled restarts, crash recovery, and port allocation.
- Official ArcaneMP Linux runtime import from a prepared `server-linux.zip` or a full release ZIP. Imports are staged, validated and rollback-capable.
- First `Status → Update` safely prepares the instance folders and upload instructions even before the runtime is present.
- Vanilla mode is the default and needs no database.
- Foundations v0.12.0 stays pinned as a cohesive pack. Installation, validation, opt-in updates, rollback and module parking are integrated.
- Academy source stays on its reviewed immutable commit, requires operator authorization, and retains its `academy-management` exclusion. The upstream source has no license; this integration does not grant rights to install or redistribute it.
- Database connection validation and explicit SQL backups; the helper does not provision MariaDB, schemas, accounts or firewall rules.
- A per-instance `resource-manager/registry.json` can install one reviewed uploaded resource archive at a time and safely park/re-enable installed resources.
- GitHub repository metadata can be checked through the public GitHub API. Remote third-party archive installation and automatic third-party updates are disabled.
- Optional declarative `arcanemp-amp.json` resource metadata schema. It is validated as data and never executed.

## AMP Configuration Layout

The custom sidebar has five categories. AMP's Generic Module documentation says `Category` creates the left-side tab and settings are grouped by that value; it documents no top-level category-order control. Because the target AMP UI sorts alphabetically, safe numeric prefixes are used to preserve the requested order:

1. `01 Getting Started` — one page with install, server identity and the one update-operation selector.
2. `02 Database` — one page; the existing database setting IDs are unchanged.
3. `03 Framework` — `General`, `Foundations`, `Academy`, and `Custom` tabs.
4. `04 Arcane Admin` — the canonical optional Foundations admin bootstrap secret. The actual hmp-admin and academy-admin enablement controls remain with their respective framework resources.
5. `05 Custom Resources` — per-instance third-party code-review gate for uploaded resource installs; the underlying custom-resource enable toggle is in `Framework → Custom`.

The AMP Generic Module manifest has no documented shared field bindings, generated dynamic controls, conditional visibility, live read-only status tables, or custom action buttons. Each setting therefore has one authoritative `FieldName`. Use the maintenance selector in `01 Getting Started`, save configuration, then click **Status → Update**. Results are printed to the console and, for status checks, written to `resource-manager/status.json` and `resource-manager/STATUS.md`.

## Install a New Instance

1. Add `procoder-uk/ArcaneMP-AMP:main` in AMP **Configuration → Instance Deployment → Configuration Repositories**, fetch, and refresh templates.
2. Create an ArcaneMP instance. Foundations and Academy are disabled by default.
3. In the instance, open **Status → Update** once. It creates `uploads/`, `resources/`, `data/`, `logs/`, `backups/`, `configuration/`, `resource-manager/`, the resource upload folder, and safe-to-create readmes. Existing files with these names are not overwritten.
4. Get the official release from the Discord linked on [arcane.mp](https://arcane.mp/). For Linux, either ZIP the release's `server-linux/` folder into `uploads/server-linux.zip`, or upload the full release ZIP as-is. The client directory is not installed.
5. Upload the archive with this instance's AMP File Manager. The new-instance field default is `uploads/server-linux.zip`; existing instance values are retained when AMP refreshes configuration.
6. In **01 Getting Started**, set the archive path if needed, optionally set the official SHA-256, select **Install / Update ArcaneMP from uploaded ZIP**, save, and click **Status → Update**.
7. Select **Validate / reconcile settings**, save, and click **Status → Update**. Inspect output, then start the instance.

See [Getting Started and runtime install](docs/GETTING-STARTED.md) and [controlled deployment](docs/DEPLOYMENT-OVH.md).

## Frameworks

`Framework → General → Selected framework` is the canonical selector. Selection alone does not install or start a framework. Keep Foundation and Academy toggles off for a vanilla first start.

- **Vanilla** — no framework database dependency.
- **Foundations** — official v0.12.0 release, complete resource set pinned together. Read [compatibility and resource details](docs/FOUNDATIONS-COMPATIBILITY.md) and [database setup](docs/DATABASE.md) before enabling.
- **Academy** — pinned source, explicit permission confirmation, static manifest/resource checks and rollback. The repository has no license or release metadata and runtime compatibility is unverified. See [Academy source audit](docs/ETERNAL-ACADEMY-RP.md).
- **Custom** — standalone resource enablement, with the registry workflow described below.
- **Mixture (Experimental)** — selection is present for visibility but deliberately fails closed: no Foundation/Academy combination is verified against duplicate providers, events, exports, load order, client assets, or database behavior.

Foundations' 30 resource toggles and optional gamemode controls remain on the single `Foundations` tab. Academy's 30 module controls are in the single `Academy` tab. Inferred Academy cross-resource references must be co-selected when required, but event/callback cycles are not treated as hard load-order edges because the pinned upstream manifests do not declare those edges. Actual `package.json` `resourceDependencies` remain validated by the helper.

## Database

AMP connection settings do not create a database or database server. Use an existing private MySQL/MariaDB service, separately managed container, or AMP MariaDB service instance. The official AMP MariaDB template currently binds `App.ApplicationIPBinding=0.0.0.0`; check its binding and firewall before starting it. Never expose port 3306 to the public Internet. Container loopback is local to that container; use a confirmed private route between isolated AMP instances. Full AMP-specific walkthrough and SQL examples: [Database and MariaDB guide](docs/DATABASE.md).

Database settings keep their existing AMP field identifiers. The `hmp-mysql` resource toggle remains under **Framework → Foundations** because it is a Foundations module. Use the update selector to validate or back up a configured database. Credentials are not passed to update arguments or status reports. Database backups require the host's `mysqldump` client. Code rollback does not reverse SQL migrations.

## Custom Resources

AMP does not document a dynamic repeatable-resource configuration UI. Use AMP File Manager to edit `resource-manager/registry.json`; there is no five-entry limit. A registration may describe a public GitHub repository for update metadata checks, or an uploaded ZIP. For installation, upload the ZIP under `uploads/resources/`, review the source code, set `approved: true`, enable **I have reviewed custom resource code before installation**, then select **Install approved uploaded resources** and run **Status → Update**. Only one approved upload is installed per operation; the resource must contain a matching MafiaHub `package.json`. The helper does not execute scripts/build steps and refuses unmanaged name collisions. Set `enabled: false` and run **Reconcile custom resource enablement** to park its code outside active discovery; set true to restore it. Permanent uninstall is deliberately manual.

Registered GitHub sources are checked using `api.github.com` release/ref metadata. Rate limits, private repositories, or deleted sources are reported as check failures. Their archives are not downloaded or installed. Uploaded resources without a source version require manual update checks. Third-party code runs with the ArcaneMP instance account; review it before approval. See [Custom Resource Manager](docs/CUSTOM-RESOURCES.md), [resource metadata schema](docs/RESOURCE-METADATA.md), and [resource authoring safety](docs/CUSTOM-RESOURCE-DEVELOPMENT.md).

## Administration

`04 Arcane Admin` contains the supported Foundation admin bootstrap secret. Keep it unique and private. The `hmp-admin` toggle remains within the Foundations resource set; `academy-admin` stays in its Academy selection. There is no verified common provider, roles API, permission database, Discord admin integration, or live moderation-action interface that AMP can safely expose here. See [Arcane Admin limits](docs/ARCANE-ADMIN.md).

## Backups and Updates

The update selector uses AMP's normal **Status → Update** task; it is not a dedicated button. Runtime update checks are manual because ArcaneMP server releases are distributed through Discord and no documented public release API is used by this integration. Foundations checks compare only the pinned/verified version. Academy and uploaded resources report their immutable source/version; approval is separate from discovery. Automatic Foundations code update can be configured but defaults off; automatic custom-resource installation/update is not implemented.

Runtime and framework rollback preserve code snapshots. Resource code is changed only while AMP reports the server stopped. SQL migration rollback is not automatic. Keep external backups before production changes.

## Security and Scope

- Never run the instance as root. Never add database ports or management endpoints to public firewall rules as part of this template.
- The runtime ZIP is never executed. The helper rejects traversal, symlinks, special archive members, duplicate entries, wrong runtime layout and unknown executable/library files.
- Secrets are excluded from helper update CLI arguments and status reports. `package-secret` is optional and blank preserves an existing server.json value.
- Registry data and resource metadata are untrusted. They do not define commands. Uploaded resource source code itself is executable JavaScript and remains a trust decision for the operator.
- Foundations is version-pinned to v0.12.0. Do not replace that pin with an upstream tag until its compatibility matrix, migrations, assets and resource changes are reviewed.
- Windows support and mixed framework mode are unsupported. Remote arbitrary GitHub archive installation, generated AMP resource controls, administrator user management, and database provisioning are deferred.

## Validation

Local development requires Python 3.12 or newer:

```sh
python -m py_compile amp_arcanemp.py tests/test_amp_arcanemp.py
python -m unittest discover -s tests -v
```

CI validates JSON/KVP files and helper tests on Ubuntu. Tests do not run AMP or proprietary ArcaneMP binaries, connect to MariaDB, or verify client multiplayer behavior. For the live checklist, use [troubleshooting](docs/TROUBLESHOOTING.md) and deploy only to a controlled test instance.

## Documentation Index

- [Getting Started](docs/GETTING-STARTED.md)
- [Installation and upgrade](docs/INSTALLATION.md)
- [OVH deployment plan](docs/DEPLOYMENT-OVH.md)
- [Database and AMP MariaDB](docs/DATABASE.md)
- [Foundations compatibility](docs/FOUNDATIONS-COMPATIBILITY.md)
- [Academy source audit](docs/ETERNAL-ACADEMY-RP.md)
- [Arcane Admin](docs/ARCANE-ADMIN.md)
- [Custom resource manager](docs/CUSTOM-RESOURCES.md)
- [Mixed framework investigation](docs/MIXED-FRAMEWORKS.md)
- [Windows compatibility audit](docs/WINDOWS-COMPATIBILITY.md)
- [Resource metadata](docs/RESOURCE-METADATA.md)
- [Server update and rollback](docs/SERVER-UPDATES-ROLLBACK.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Changelog](CHANGELOG.md)

