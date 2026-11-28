# Framework installation, switching, and recovery

Foundation checks the latest stable GitHub release. Install and update require a compatible catalog and verified archive checksums. **Foundation — Check for Updates** reports availability. **Foundation — Update** is the manual update action. Applying settings keeps an existing Foundation version.

## Normal installation

1. Install ArcaneMP and upload the official Linux runtime ZIP to this instance.
2. Open **03 Framework → Install**, choose Vanilla, Foundation, Academy, Custom, or Mixed, then save.
3. Configure database settings when the selected resources require them. Defaults are database `hogwartsmp` and username `hogwartsmp`.
4. Choose **General — Apply Configuration** in the maintenance selector, save, then run **AMP Status → Update** while the server is stopped.
5. Check the operation result in the AMP console and in `resource-manager/status.json` or `resource-manager/STATUS.md`. Start the server only after Apply Configuration succeeds.

Apply Configuration installs missing selected Foundation and Academy packages from the approved Foundation pin and the latest stable Academy release, and installs selected, already approved Custom Resources. It reconciles packages already present without fetching identical approved archives again. It does not upgrade a source to an unreviewed upstream commit. If ArcaneMP runtime is missing, a valid uploaded ZIP is imported; a ZIP path alone never causes a reinstall when the runtime exists.

## Mode walkthroughs

- **Vanilla:** select Vanilla and Apply Configuration. No framework package is required and no database check is made for the base server.
- **Foundation:** select Foundation, choose the approved v0.12.0 release, resource mode and resources on the Foundation tab, configure the private database, then Apply Configuration. See [Foundation compatibility and setup](FOUNDATIONS-COMPATIBILITY.md).
- **Academy:** authorize the source only after reviewing the [Academy source audit](ACADEMY.md), select Academy resources, then Apply Configuration. The upstream repository is unlicensed; authorization remains explicit.
- **Custom:** select Custom, register a repository or upload an archive, inspect and approve its exact source, then Apply Configuration. Use the Custom Resources maintenance actions for repository discovery and per-resource operations. See [Custom Resources](CUSTOM-RESOURCES.md).
- **Mixed:** select Mixed and enable the component checkboxes that should participate. Choose actual resources on the corresponding framework tabs and apply. A known duplicate provider pair is rejected before activation with the exact conflicting resource names. Custom resources must declare compatible framework metadata and pass dependency and source review. Static checks do not establish runtime, persistence, event, or multiplayer compatibility.

## Installing both frameworks

Installation does not require activation. Use **Foundation — Install** and **Academy — Install** while the server is stopped to retain both package sets. These operations preserve the inactive package in its managed location. To activate only one, choose that mode and Apply Configuration. Both packages remain installed. To request resources from both, choose Mixed and select a compatible subset. Known duplicate providers are not activated together. Do not select full packs together and assume they are compatible.

The `academy-management` resource remains excluded by the source security audit. Academy follows published stable releases. Foundation retains its approved pin. Installing both is supported; live coexistence is not implied by installation success.

## Switching and updating

Choose the destination mode in **Framework → Install** and Apply Configuration. Managed resources are parked or activated without deleting their files. First upgrade from the old independent enable toggles requires the selected mode to match the old active selection. Apply once to record migration; then the new selector is authoritative.

- **Frameworks — Update Selected** updates components requested by the selected mode.
- **Frameworks — Update All Installed** checks installed Foundation and Academy packages, including inactive packages. It does not activate them. It updates Academy from the latest stable release and uses the approved Foundation pin.
- **Foundation — Check for Updates** and **Academy — Check for Updates** report upstream availability without installing anything.
- **Custom Resources — Update All Installed** first checks that every installed registration is approved. It then updates only the exact approved source and archive digest for each resource.

Backups are retained under `backups/`. Use **Frameworks — Rollback Selected**, **Foundation — Rollback**, or **Academy — Rollback** to restore retained code. Code rollback does not reverse database migrations.

## Removing components

Removal is separate from disabling. **Foundation — Remove** and **Academy — Remove** archive their managed code and its local data/configuration under `backups/managed-removals/`, then mark the component removed. **Frameworks — Remove Selected** targets selected active components. Custom resources have separate **Remove Code** and **Remove Registration** operations; registration removal does not delete uploaded archives or backups. The helper rejects removal when an active resource declares a hard dependency on a target. To reinstall an explicitly removed component, choose the corresponding install operation before applying that mode again.

## Reset to Vanilla

Choose **Recovery — Reset to Vanilla**. The helper archives active and parked managed Foundation, Academy, and registered Custom Resources code under `backups/managed-removals/`, disables their ownership state, and retains ArcaneMP runtime, server settings, databases, player data, credentials, uploads, and existing backups.

The Generic Module helper cannot edit AMP's saved settings. After reset, open **Framework → Install**, choose Vanilla, save, and only then run Apply Configuration. A reset-pending marker blocks reconciliation in any other mode. To recover a component, reinstall it from its approved pin and restore any needed configuration/data from the reset archive.

## Factory Reset

Stop the game server, type exactly `FACTORY RESET` in the confirmation field, save, then run **Recovery — Factory Reset**. The maintenance task requires the stopped server and the instance operation lock. Before moving code it validates managed paths, creates a recoverable archive under `backups/factory-reset-*`, and records a reset manifest. It archives managed runtime binaries and managed framework/custom-resource code. It retains AMP identity and settings, databases and credentials, player data, uploaded archives, existing backups, and unrelated files. It never drops a database or removes the whole instance directory.

To recover, keep the server stopped. Copy only the required runtime files and framework directories from the recorded archive to their original paths, then use AMP's saved framework mode and Apply Configuration to reconcile. Preserve the reset archive until the restored server has passed validation and a join/save/restart check. The reset archive does not contain a database dump; create **Database — Back Up** separately when a SQL backup is needed.

## Server backup and restore

**Recovery — Back Up Server** creates a timestamped local snapshot of runtime files, `server.json`, resources, player data, configuration, logs, and resource-manager records under `backups/server-*`. Database contents are not included; use **Database — Back Up** for SQL. To restore, stop the server, make a second copy of the current instance, restore only the needed paths from the backup, then validate settings and frameworks before starting.

## AMP interface limits

The official AMP Generic Module template documents enum inputs and category/subcategory settings. It does not document radio controls, selection cards, conditional visibility, disabled controls, dynamic read-only values, conditional tabs, native enum option groups, setting dividers, or custom buttons. This template uses one authoritative mode dropdown, visible Mixed-only checkboxes with explanatory descriptions, descriptive prefixes in the maintenance enum, and static status file paths. The repository tests validate the configuration fields and their insertion order; they do not prove how every AMP build renders option order. Review the dropdown in the target AMP instance after refreshing the repository.
