# Hogwarts Legacy MP AMP Generic Module

Foundation checks the latest stable GitHub release. Install and update require a compatible catalog and verified archive checksums. **Foundation — Check for Updates** reports availability. **Foundation — Update** is the manual update action. Applying settings keeps an existing Foundation version.

This repository provides a CubeCoders AMP Generic Module template for **Hogwarts Legacy MP**, powered by the ArcaneMP Linux dedicated server. It supports Vanilla, Foundation, Academy, Custom Resources, and reviewed Mixed selections.

> Linux x86-64 is the supported template platform. No ArcaneMP server binaries are included. Automated tests do not replace live AMP and multiplayer validation.

## Framework installation

The AMP sidebar has five categories: **01 Getting Started**, **02 Database**, **03 Framework**, **04 Arcane Admin**, and **05 Custom Resources**. Open **03 Framework → Install** to select one mode. New installations default to **Vanilla**. Save, choose **General — Apply Configuration**, then run **AMP Status → Update**. The helper installs missing selected packages from their configured sources, reconciles selections, and does not re-download packages already installed at the pinned version.

The Install tab also contains Mixed component checkboxes. They apply only in Mixed mode. AMP Generic Module documents enum dropdowns, but not radio buttons, cards, conditional visibility, dynamic read-only status fields, grouped dropdown sections, or setting dividers. Accordingly, mode is one enum, Mixed controls stay visible with descriptions, and maintenance labels use category prefixes. Current installation and maintenance status is written to `resource-manager/status.json` and `resource-manager/STATUS.md`; the fields do not pretend to be live status indicators.

| Mode | Behavior |
| --- | --- |
| Vanilla | Standard ArcaneMP multiplayer server without additional frameworks. No database is required. |
| Foundation | Official Foundation resource framework, pinned to v0.12.0. |
| Academy | Academy modules from the latest published stable GitHub release. Separate operator authorization is required because the source has no published license. |
| Custom | Independently managed resources without requiring Foundation or Academy. Every source remains explicitly reviewed and approved. |
| Mixed | Selected components from Foundation, Academy, and Custom Resources. Known duplicate providers are rejected with a resource-specific message; passing static validation is not proof of live compatibility. |

Existing independent framework toggles are hidden legacy migration fields. If one was enabled before upgrade, the helper requires the new mode to match it for the first Apply Configuration. This avoids silently changing an existing active selection. After the migration marker is written, the new mode is authoritative.

See the [framework installation and recovery guide](docs/FRAMEWORK-INSTALLATION.md), [Foundation audit](docs/FOUNDATIONS-COMPATIBILITY.md), [Academy source audit](docs/ACADEMY.md), and [Mixed compatibility model](docs/MIXED-FRAMEWORKS.md).

## Runtime installation

1. Add `procoder-uk/ArcaneMP-AMP:main` in AMP Configuration → Instance Deployment → Configuration Repositories, fetch it, and refresh templates.
2. Create an instance named **Hogwarts Legacy MP**. The existing AMP instance is identified by its unchanged application UUID.
3. Upload the official Linux runtime ZIP to the instance. New instances use `uploads/server-linux.zip`; existing custom archive paths are preserved.
4. Choose **ArcaneMP — Install** and run **AMP Status → Update**. The helper stages and validates the archive before installation and retains rollback files.
5. Select a framework mode in **Framework → Install**, configure the database if needed, save, and apply configuration.

The helper imports the runtime only when the runtime is missing and a valid archive path is configured. It does not reinstall the runtime because a ZIP setting remains populated. An explicit **ArcaneMP — Update** installs the selected uploaded runtime archive.

## Maintenance and safety

The **01 Getting Started → General** maintenance enum includes General, ArcaneMP, Frameworks, Foundation, Academy, Custom Resources, Database, and Recovery operations. Stable operation identifiers are the enum keys; the categorized operator labels are values. Recognized older labels are normalized by the helper. Results are saved under `resource-manager/`.

Framework packages can coexist on disk; activation and installation are separate. Switching modes parks or activates managed code without deleting data. Updates target selected or installed components and never activate an inactive framework. New upstream versions remain blocked until a reviewed immutable pin is published. Removal archives managed code. Reset to Vanilla archives managed resources and requires the operator to save Vanilla before the next reconciliation. Factory Reset archives managed framework/runtime code and retains instance identity, settings, databases, player data, credentials, uploads, backups, and unrelated files.

Database defaults remain `hogwartsmp` for schema and username. AMP does not provision a database. Use a private MySQL/MariaDB service and the explicit database validation/backup operations.

Custom Resources supports GitHub repository registration, uploaded archives, source inspection and approval, immutable-version installation, updates, configuration discovery/validation/application, rollback, and removal. It does not run package scripts. Third-party code is never installed without source approval.

## Project references

- [ArcaneMP](https://docs.arcane.mp/)
- [Foundation](https://github.com/arcane-mp/foundations)
- [Academy](https://github.com/Reissmc/ArcaneMP-Academy)
- [AMP Generic Module configuration](https://github.com/CubeCoders/AMP/wiki/Configuring-the-'Generic'-AMP-module)
- [Deployment guide](docs/DEPLOYMENT-OVH.md)
- [Database guide](docs/DATABASE.md)
- [Custom Resources guide](docs/CUSTOM-RESOURCES.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
