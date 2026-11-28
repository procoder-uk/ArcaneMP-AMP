# Changelog

## Unreleased

- Pin the AMP helper, server configuration and both resource catalogs to the immutable tested commit containing these fixes.

- Fix every AMP dropdown to use canonical stored values as enum keys and human-readable labels as values, with exact legacy operation-label normalization. Make the framework mode derive from independent component toggles, retain the old selector hidden for compatibility, and have Apply Configuration install missing authorized Academy selections. Default new Foundations installations to auto-install while keeping Foundations itself disabled. Switch AMP stop handling to the documented SIGTERM path, forward shutdown signals to the isolated server process group, and report forced SIGKILL separately.

- Expand the MafiaHub listing investigation. Document ArcaneMP's token-only runtime settings, the authenticated dashboard boundary, local information API limits, manual registration/listing checks, and the distinction between ArcaneMP documentation and KCDC's documented registration metadata. No speculative AMP fields, management API calls, or listing diagnostics were added.
- Audit ArcaneMP server identity against its current configuration reference, official hosting example and masterlist guide. Confirmed that no server-name override or editable listing metadata fields are documented; do not add a nonfunctional AMP Server Name field or guessed JSON property. Document supported visibility via `server-token` and preserve existing unrecognized `server.json` metadata.
- Rename the user-facing AMP application and Create Instance template to **Hogwarts Legacy MP** while retaining ArcaneMP as the underlying server software.
- Populate AMP-supported subcategories for Getting Started, Database and Arcane Admin so their single-tab settings render. Use verified Material icon identifiers and numeric subcategory ordering; preserve all 160 field records and runtime metadata.
- Follow Academy's upstream rename to `Reissmc/ArcaneMP-Academy`. Verified the existing pinned commit is present, updated the immutable archive URL/root, and added update discovery against the renamed repository. Compared the reviewed pin with the observed head: seven new resource manifests, existing package manifests unchanged, but source/data changes remain unreviewed. No license was found at either tree; authorization and the `academy-management` block remain.
- Complete the next custom-resource manager phase: discover multiple real ArcaneMP resources in public GitHub repositories; register one exact module at a time; inspect and explicitly approve a source pinned to a full commit and archive SHA-256; install/update with backup, dependency validation and journaled rollback; safely remove code into backups; and validate/apply only metadata-declared custom configuration while preserving unknown keys and redacting sensitive values.
- Keep third-party source updates manual. GitHub checks report available refs but never install code; each commit/digest needs fresh review. Preserve existing registry selections, migrate schema v1 with a private backup, and clear old unbound approvals.
- Add tests for GitHub archive inspection/install/update/rollback, multiple manifests, upload and registry migration, dependency safety, backup/data preservation, interrupted operations, custom configuration, AMP field/setting propagation, and the renamed Academy source.
- Consolidate AMP configuration into five ordered, selector-safe categories with one-page Getting Started/Database pages and Framework tabs. Preserve existing field identifiers/defaults; add optional `PackageSecret` and move the existing Foundations admin bootstrap secret under Arcane Admin.
- Prepare instance directories and upload instructions safely on first Update. New Linux instances default to `uploads/server-linux.zip`; refreshing existing values does not replace an operator-configured path.
- Accept the full official ArcaneMP release ZIP as well as a prepared Linux server ZIP, selecting only the Linux runtime subtree.
- Add the initial per-instance custom-resource registry/status snapshots and uploaded archive support (superseded by the reviewed GitHub/upload manager above).
- Add declarative `arcanemp-amp.json` schema, sample and validator. AMP dynamic config controls remain unsupported and are not claimed.
- Document MariaDB networking, Arcane Admin, mixed frameworks and Windows platform limits. Keep Windows unsupported and Mixture blocked.
- Treat Academy's inferred event/callback cycles as co-selection references rather than topological loader dependencies; actual package manifest dependencies remain validated.
- Increment `Meta.ConfigVersion` to 2 for the refreshed template config.
- Repin all AMP FetchURL sources to the immutable commit containing this implementation, so refreshed instances receive the reviewed helper and catalogs.

- Add first-position **Getting Started** settings for manual official runtime upload, bind/player/join values, MafiaHub listing key and a default-Vanilla framework selector; preserve existing setting identifiers and add a fail-closed migration message for existing Foundations instances.
- Map token and join-password settings through the per-instance environment, write server identity only when the AMP setting is enabled, retain the `package-secret` and unrelated JSON values, and document that `server-name` is not an official ArcaneMP 1.15.1 key.
- Add optional Eternal Academy RP support pinned to upstream commit `1b8043d52ce7eb81a5568ab0241c260a25970756`: 30 catalogued modular resources, default-off per-resource controls, inferred dependency validation, safe pinned archive extraction, custom replacement paths, per-instance code snapshots, non-destructive parking, rollback and console status.
- Exclude Academy legacy monolith `hogwarts-rp`, private/server data, resource data, backups and secret-like paths from source extraction. Preserve existing resource `data/` and JSON configuration on code update/rollback. Block `academy-management` because the audited source grants a hard-coded administrator, reads a host-specific secret file and refers to absent whitelist modules.
- Gate Academy installation on explicit operator authorization because no source LICENSE or published releases were present. State clearly that static audit and manifest checks do not establish ArcaneMP API or live runtime compatibility; no Academy source or proprietary server binary is redistributed.
- Add a pinned Academy catalog FetchURL stage, AMP update operations for Academy install/update, validation and rollback, and regression tests for framework exclusion, source pin/catalog, dependencies, unsafe archive paths/data exclusion, data preservation, setting mappings and server token/package-secret behavior.
- Pin all four AMP update-source downloads to tested implementation commit `21014b670df17187da05a65e88937a421d32e2df`, so AMP retrieves the matching helper, server config seed, Foundations catalog and Academy catalog.
- Document supported AMP Generic Module field descriptions/subcategory tabs and the lack of a documented display-only panel/live readiness checklist; link setup and static launch-checklist guides from README and troubleshooting.
- Add a separate **Database Setup** AMP category while retaining all original database field identifiers and defaults. Keep the `hmp-mysql` framework resource toggle in the Foundations page and preserve its internal Database Settings tab.
- Add explicit database connection validation (`SELECT 1`) and manual private database/config backups through AMP's existing Update operation selector; retain automatic pre-update backups before framework code migrations.
- Add a default-off database access opt-in for standalone custom resources in vanilla mode. The helper validates private endpoints, only passes MySQL environment settings when Foundations or the explicit opt-in is enabled, and does not require a DB in default vanilla mode.
- Document that AMP does not natively provision databases/schemas/users, explain the separate official AMP MariaDB service template boundary, and provide private-service/container deployment, backup, restore and migration guidance without opening database ports publicly.
- Add regression coverage for the single Database Setup category, stable field IDs/defaults, `hmp-mysql` category placement, validation/backup actions, least-exposure password handling, database opt-in propagation and unchanged vanilla DB-free launch.
- Consolidate all Foundations database, framework, resource, gamemode, and custom replacement controls under one **Foundations** AMP category. Use AMP Generic Module `Subcategory` tabs with explicit ordering, place `Enable Foundations` first, and preserve all setting identifiers/defaults. Document that conditional visibility/collapsible groups are not supported by the documented manifest interface and add category, section order, and full field-retention regression checks.
- Document the AMP 2.8 Generic Module `DeploymentTemplates/--main` refresh failure, preserve the repository and application identifiers, and add a metadata-consistency test. No template-side fix or `Meta.ConfigVersion` increment was made because public AMP documentation and the matching support report do not establish a safe cause or repair.
- Rename the AMP settings category to **Server and Framework Updates** and add selector-safety tests for every category and field identifier.
- Fix AMP custom-setting interpolation: use `{{SettingName}}` for Generic Module `AppSettings` in environment variables and update executable arguments, retain `$` only for built-in AMP values, and fail clearly when AMP passes unresolved placeholders or invalid booleans.
- Add regression coverage for update-action selection, all Foundations toggles/replacements, empty optional fields, paths containing spaces, special-character database passwords, unresolved tokens, and launch/update setting propagation.
- Fix Academy rollback status reporting and correct CI assertions for the migrated Custom Resources setting, ordered Getting Started tabs, source-license wording, and failed-update test environment.
- Repin the three AMP FetchURL source files to the immutable commit containing the corrected helper and configuration.
- Fix the underlying AMP directory composition by using literal instance-relative `./GenericApplication/` for `App.RootDir` and `App.BaseDirectory`, and omitting `UpdateSourceTarget` so FetchURL writes directly to RootDir. Remove redundant slashes from `FullBaseDir` script arguments and model AMP's root + target + URL basename behavior in regression tests.

## 0.1.0-beta.1 - 2026-11-27

- Add operator installation, custom resource development, and server update/rollback guides and clarify the actual AMP configuration categories.
- Reject helper operations when invoked as root and require a successful database connectivity preflight before any Foundations update, even if database backups are disabled.
- Expand local ignore rules for uploaded archives, credentials, SQL dumps, backups, runtime data and logs.
- Add regression tests for root refusal and Foundation update database preflight.
- Add a **Server and Framework Updates** AMP category with a version/compatibility check and selectable ArcaneMP install/rollback plus Foundations update/rollback workflows, all executed through AMP's documented built-in **Status → Update** task.
- Import manually uploaded official ArcaneMP ZIP files with x86-64 ELF validation, archive safety checks, runtime staging, retained executable/library backups, rollback, interrupted-update recovery, and per-instance operation serialization.
- Accept an optional official ArcaneMP ZIP SHA-256 and reject mismatches; report when no official digest/signature is available to verify publisher authenticity.
- Add controlled Foundations update preflight for runtime compatibility, pinned release/catalog digest, disk space, stopped server, database backup, and resource/configuration backup; retain module selections and custom replacements and restore prior code after failed/interrupted transactions.
- Extend automated coverage for update actions and workflow wiring, repeated updates, runtime and Foundations rollback/recovery, lock contention, DB backup failures, disabled-resource selection and custom-replacement preservation.
- Update deployment and troubleshooting guides with the exact AMP File Manager upload, settings selector, and **Status → Update** steps, including the documented Generic Module limitation on custom buttons and dynamic version fields.
- Audit ArcaneMP 1.15.1 against the official HMP Foundations v0.12.0 matrix and source manifests; document the HogwartsMP-to-ArcaneMP lineage, Framework/Node requirements, asset loading, legacy overlaps, and unverified live behavior.
- Preserve separate ownership records for the official core pack and optional gamemode pack during resource reconciliation, preventing unrelated updates from misclassifying resources.
- Refuse to take ownership of pre-existing optional gamemode directories during install/reconciliation; keep unowned resource content intact and require a deliberate move before official adoption.
- Check gamemode ownership and active/parked collisions before requesting release metadata, so safe local refusals remain clear during GitHub outages or rate limits.
- Add a pinned 30-resource catalog with categories, descriptions, dependencies, priorities, exports, scripts, client files, and the official release archive digest; reject unsupported mixed-version upgrades.
- Catalog the two actual v0.12.0 separately packaged gamemodes (`hmp-gauntlet`, `hmp-quidditch`), add default-off AMP toggles, exact pack/manifest/digest checks, dependency closure, safe parking, and startup status output.
- Clarify that ArcaneMP 1.15.1 meets the Foundations v0.12.0 published HogwartsMP 1.11+ numeric floor by product-lineage inference; no exact ArcaneMP 1.15.1 matrix row or live runtime confirmation is claimed.
- Document the official Ubuntu runtime package list and the supplied archive's `libnode.so.147` versus the currently documented `.141` library name.
- Fix CI test fixtures for resource parking, executable startup mocking and official manifest validation after the first modular-mode run identified six stale/incorrect test assumptions.
- Add Disabled, Full, and Custom framework modes with per-resource AMP toggles, dependency/cycle/load-order checks, isolated replacement sources, code snapshots, and non-destructive parking.
- Detect ArcaneMP and MafiaHub Framework versions from the local server information API and cross-check the ArcaneMP version against binary markers and SHA-256; remove the manually entered server version setting.
- Verify embedded Node.js in the imported Linux runtime and validate official Foundations resource manifests and client assets before startup.
- Seed missing upstream resource configuration examples without overwriting existing files; retain configs/player data/database tables when disabling resources.
- Add staged compatibility, resource dependency, replacement, data preservation, and pinned archive integrity tests and expand the OVH deployment/troubleshooting docs.
- Clear the repository display prefix so AMP shows one template name without a duplicate repository label; add a regression check for the manifest prefix and display name.
- Add the mandatory AMP Generic Module description and display-image metadata, complete the current metadata defaults, and use the current `Linux` OS value.
- Complete the ArcaneMP `server.json` seed with the required `map` field and repair older instance configs by adding missing required defaults without overwriting existing values.
- Replace the legacy single-port declaration with AMP's current `Ports` manifest using a configurable `ServerPort` reserved for TCP and UDP.
- Add AMP 2.8.0.10 minimum/Linux x86-64 metadata and explicit update/port manifests.
- Make uploaded archive paths instance-relative by default and reject paths that resolve outside the instance.
- Park every active `hmp-*` directory on Foundation disable, including manually installed partial packs, and make code rollback reversible with state updated transactionally.
- Expand tests for JSON/KVP validation, vanilla/Foundation launch behavior, failed runtime imports, path traversal, mocked updates/rollback, and preservation of custom data.
- Add OVH deployment and troubleshooting guides with Tailscale-only AMP administration and private-database/firewall guidance.

## 0.1.0 - 2026-11-27

- Add AMP Generic Module template for Linux ArcaneMP dedicated servers.
- Add safe manual archive import, AMP-managed port configuration, and live stdio integration.
- Add optional Foundations installation, pinned releases, dependency checks, database validation, backups, and reversible disable behavior.
- Add CI and integration helper tests.









