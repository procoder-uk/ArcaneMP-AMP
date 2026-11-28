# ArcaneMP 1.15.1 and HMP Foundations compatibility

## Evidence status

This is an evidence-based integration audit, not a claim of a live compatible server. The upstream documentation and v0.12.0 source/manifests were inspected; the local automated tests exercise the adapter and fixtures. No proprietary runtime was launched and no AMP 2.8 instance was available in this environment. Only a live server can confirm the complete scripting API, resource initialization and client join behavior.

## Product names and version lineage

HogwartsMP is the original host name retained by HMP Foundations. ArcaneMP is the current product/runtime name in the official ArcaneMP hosting documentation; Foundations retains the historical HMP name and resource namespace. The v0.12.0 upstream matrix still labels its host row “HogwartsMP scripting host” and gives a 1.11-or-newer floor. ArcaneMP 1.15.1 passes that numeric floor. The v0.12.0 matrix does not explicitly list ArcaneMP 1.15.1, so treating that row as applicable to ArcaneMP is a product-lineage/API-continuity inference, not an exact release pairing. The adapter reports the matrix baseline check, and real scripting/client compatibility remains unverified until live testing.

## Compatible release and runtime

The only Foundations release this integration currently accepts is **v0.12.0**. The core pack contains 30 resources. The same release publishes a separate optional gamemodes archive containing two additional resources; all selected core and gamemode resources must match the same version. Automatic selection is limited to v0.12.0 because this repository pins both archive digests and catalogs every core/gamemode manifest, dependency, export, priority, entrypoint and client file. Selecting a future version fails until the full catalog is reviewed and updated.

The matrix records these requirements:

- HogwartsMP scripting host 1.11 or newer (ArcaneMP 1.15.1 meets the numeric baseline by lineage inference; the tag does not name it explicitly).
- MafiaHub Framework 16.2.0 or newer; 16.1.x and older break the `fw://` resource UI asset scheme.
- Embedded dedicated-server JavaScript runtime: Node.js 22.
- MySQL 8.x or MariaDB 10.6 or newer; Linux x86-64.
- Hogwarts Legacy client data baseline Steam build 20773316.

The supplied archive has `ArcaneMPServer`, `crashpad_handler`, and `libnode.so.147`. Binary inspection finds ArcaneMP version marker 1.15.1 / build b8ce055 and embedded Node.js 26.12.1. The Foundations README says generated resources target Node.js 22 and run on the newer embedded Node runtime shipped by the host, so Node 26 is within that documented forward-compatibility statement. The compatibility matrix itself names Node 22; Node 26 operation has not been live-tested. The official ArcaneMP guide currently lists `libnode.so.141`, while the supplied runtime contains `.147`; retain the archive's matching library and do not rename or substitute it.

The helper identifies Node from the one embedded Node 22+ semver candidate in the imported `libnode`. ArcaneMPServer contains multiple semver/build markers, so the helper does **not** assume the first marker is the product version. After vanilla startup it queries the documented local `GET /` information endpoint on the configured game port, requires `mod_version` to match a binary-embedded version marker, reads `framework_version`, and stores both against the imported binary SHA-256. The server version is therefore detected; AMP does not ask the owner to type it. Foundations requires a successful vanilla start and AMP Update before activation.

## Actual v0.12.0 resource catalog

This table is generated from the 30 upstream v0.12.0 resource `package.json` manifests. Declared dependencies and cycles are checked at validation time. The listed priority is copied from upstream metadata for reference; ArcaneMP's documented loader orders by declared dependencies, so priority is not treated as a load-order guarantee. Client script/file fields indicate whether a resource declares a client bundle or streamed files. Resource web views depend on host support for streaming/mounting and MafiaHub Framework 16.2.0+.

| Resource | AMP category | Upstream purpose | Direct dependencies | Priority | Client content |
|---|---|---|---|---:|---|
| `hmp-admin` | Administration | Capability-gated moderation, administration, recovery and audit tools for HogwartsMP. | hmp-mysql 0.12.0, hmp-lib 0.12.0, hmp-core 0.12.0, hmp-characters 0.12.0, hmp-ui 0.12.0, hmp-inventory 0.12.0, hmp-banking 0.12.0, hmp-jobs 0.12.0, hmp-spells 0.12.0, hmp-world 0.12.0 | -300 | Yes: manifests clientScripts/files |
| `hmp-characters` | Characters and Players | Character creation, selection and appearance flow for hmp-core. | hmp-inventory 0.12.0, hmp-core 0.12.0, hmp-lib 0.12.0 | -700 | Yes: manifests clientScripts/files |
| `hmp-houses` | Characters and Players | Character-scoped Hogwarts houses, native synchronization, group projection, and an audited House Cup ledger. | hmp-mysql 0.12.0, hmp-lib 0.12.0, hmp-core 0.12.0 | -750 | Yes: manifests clientScripts/files |
| `hmp-progression` | Characters and Players | Character-scoped experience, levels, talent points, durable talent entitlements, and replay-safe rewards. | hmp-mysql 0.12.0, hmp-lib 0.12.0, hmp-core 0.12.0 | -395 | Yes: manifests clientScripts/files |
| `hmp-spawn` | Characters and Players | Character-scoped spawn selection and last-location persistence for HogwartsMP. | hmp-characters 0.12.0, hmp-core 0.12.0, hmp-lib 0.12.0 | -600 | Yes: manifests clientScripts/files |
| `hmp-audio` | Communication | Owner-scoped server and client Wwise playback, aliases, and soundbank leases for HogwartsMP. | hmp-lib 0.12.0 | -875 | Yes: manifests clientScripts/files |
| `hmp-webhooks` | Communication | Server-only queued outbound webhooks and optional event relays for HogwartsMP Foundations. | hmp-lib 0.12.0 | -250 | No declared client bundle |
| `hmp-core` | Core Framework | Persistent account, identity, character, group and metadata foundations for HogwartsMP servers. | hmp-mysql 0.12.0, hmp-lib 0.12.0 | -800 | Yes: manifests clientScripts/files |
| `hmp-lib` | Core Framework | Shared, dependency-free server and client utilities for HogwartsMP resources. | None | -900 | Yes: manifests clientScripts/files |
| `hmp-mysql` | Database | Shared promise-based MySQL and MariaDB access for HogwartsMP server resources. | None | -1000 | Yes: manifests clientScripts/files |
| `hmp-banking` | Economy | Server-authoritative bank accounts, transfers, cash bridges and an auditable ledger for HogwartsMP. | hmp-mysql 0.12.0, hmp-lib 0.12.0, hmp-core 0.12.0, hmp-inventory 0.12.0, hmp-ui 0.12.0 | -450 | Yes: manifests clientScripts/files |
| `hmp-business` | Economy | Player-run businesses for HogwartsMP: job-owned counters with owner-managed prices, stock, staffing and books on top of hmp-shops, hmp-jobs and hmp-banking. | hmp-mysql 0.12.0, hmp-lib 0.12.0, hmp-core 0.12.0, hmp-inventory 0.12.0, hmp-ui 0.12.0, hmp-interact 0.12.0, hmp-banking 0.12.0, hmp-shops 0.12.0, hmp-jobs 0.12.0 | -325 | Yes: manifests clientScripts/files |
| `hmp-jobs` | Economy | Persistent employment, grades, duty, permissions, management and payroll for HogwartsMP. | hmp-mysql 0.12.0, hmp-lib 0.12.0, hmp-core 0.12.0, hmp-banking 0.12.0, hmp-ui 0.12.0, hmp-interact 0.12.0 | -350 | Yes: manifests clientScripts/files |
| `hmp-shops` | Economy | Server-authoritative shops, stock, currencies and purchase flows for HogwartsMP. | hmp-mysql 0.12.0, hmp-lib 0.12.0, hmp-core 0.12.0, hmp-inventory 0.12.0, hmp-ui 0.12.0, hmp-interact 0.12.0 | -400 | Yes: manifests clientScripts/files |
| `hmp-activities` | Gameplay | Reusable activity definitions, public group discovery, role composition, readiness, and session lifecycle for HogwartsMP. | hmp-lib 0.12.0, hmp-core 0.12.0 | -440 | Yes: manifests clientScripts/files |
| `hmp-beasts` | Gameplay | Character-scoped beast bags kept across reconnects and character switches, with released beasts returning to the world. | hmp-mysql 0.12.0, hmp-lib 0.12.0, hmp-core 0.12.0, hmp-ui 0.12.0 | -411 | No declared client bundle |
| `hmp-doors` | Gameplay | Server-authored physical door and logical lock access policies for HogwartsMP. | hmp-lib 0.12.0, hmp-core 0.12.0 | -425 | Yes: manifests clientScripts/files |
| `hmp-duels` | Gameplay | Consensual, non-lethal wizard duels built on Foundations activities and composable PvP policy. | hmp-lib 0.12.0, hmp-ui 0.12.0, hmp-core 0.12.0, hmp-activities 0.12.0, hmp-pvp 0.12.0 | -380 | Yes: manifests clientScripts/files |
| `hmp-express` | Gameplay | The Hogwarts Express run from the server on a timetable, with configured stops, dwell times and speeds. | hmp-lib 0.12.0 | -418 | No declared client bundle |
| `hmp-interact` | Gameplay | Server-authoritative world interaction zones and optional props for HogwartsMP resources. | hmp-lib 0.12.0, hmp-core 0.12.0, hmp-inventory 0.12.0, hmp-ui 0.12.0 | -450 | Yes: manifests clientScripts/files |
| `hmp-loot` | Gameplay | Server-placed chests, moonstones and foragables with per-character or shared takes, respawn timers and persistence, replacing the game's own world loot. | hmp-mysql 0.12.0, hmp-lib 0.12.0, hmp-core 0.12.0 | -412 | No declared client bundle |
| `hmp-npcs` | Gameplay | Verified Hogwarts Legacy NPC catalog and resource-scoped spawn lifecycle for HogwartsMP. | hmp-lib 0.12.0 | -410 | Yes: manifests clientScripts/files |
| `hmp-pvp` | Gameplay | Composable owner-scoped PvP arbitration for HogwartsMP gameplay resources. | hmp-lib 0.12.0, hmp-core 0.12.0 | -790 | Yes: manifests clientScripts/files |
| `hmp-spells` | Gameplay | Character-scoped spell entitlements, loadouts, policy rules, and advisory cast events for HogwartsMP. | hmp-lib 0.12.0, hmp-core 0.12.0 | -390 | Yes: manifests clientScripts/files |
| `hmp-world` | Gameplay | Server-wide environment defaults and native world policy for HogwartsMP. | hmp-lib 0.12.0 | -420 | Yes: manifests clientScripts/files |
| `hmp-worldstate` | Gameplay | Persisted, server-authoritative world state changed by players: repairable objects (Reparo) first, with a generic keyed store for further systems. | hmp-mysql 0.12.0, hmp-lib 0.12.0, hmp-core 0.12.0 | -415 | Yes: manifests clientScripts/files |
| `hmp-inventory` | Inventory | Character-scoped custom items and a unified Hogwarts Legacy inventory for HogwartsMP. | hmp-mysql 0.12.0, hmp-core 0.12.0, hmp-lib 0.12.0 | -725 | Yes: manifests clientScripts/files |
| `hmp-blips` | User Interface | Owner-scoped map, minimap, compass, search-area, and player tracking markers for HogwartsMP. | hmp-lib 0.12.0, hmp-core 0.12.0 | -475 | Yes: manifests clientScripts/files |
| `hmp-emotes` | User Interface | Server-curated, synchronized emotes with previews, favorites, and replaceable UI. | hmp-mysql 0.12.0, hmp-lib 0.12.0, hmp-core 0.12.0 | -410 | Yes: manifests clientScripts/files |
| `hmp-ui` | User Interface | Shared notifications, dialogs, context menus and progress UI for HogwartsMP resources. | hmp-lib 0.12.0 | -850 | Yes: manifests clientScripts/files |

## Optional official gamemodes

The official v0.12.0 release publishes these separately in `hmp-gamemodes-v0.12.0.zip`; neither belongs to the 30-resource core Foundations archive. Both are AMP-managed optional resources and default off.

| Resource | AMP category | Upstream purpose | Direct dependencies | Priority | Client content |
|---|---|---|---|---:|---|
| `hmp-gauntlet` | Gameplay | Cooperative randomized wave survival using activities, NPCs, interactions and worldstate; bundles its own configuration screen and HUD. | hmp-lib, hmp-core, hmp-activities, hmp-interact, hmp-worldstate, hmp-npcs (all 0.12.0) | -300 | Yes: clientScripts and streamed files |
| `hmp-quidditch` | Gameplay | Server-authoritative Quidditch matches, practice and Snitch hunts. | hmp-lib, hmp-core, hmp-activities, hmp-ui, hmp-houses, hmp-inventory, hmp-interact, hmp-audio, hmp-blips, hmp-world (all 0.12.0) | -300 | Yes: clientScripts and streamed files |

These manifests are separate from the core pack's 30 resources but are cataloged from the same upstream tag. The helper downloads the separate release asset only when a gamemode is enabled, verifies its pinned SHA-256, `gamemodes.json`, version/name set and both manifests. Dependencies must be enabled in Custom mode. Disabling a gamemode parks its directory outside `resources/`; its source and data remain intact and AMP restores it when selected again. Automatic replacement of the two gamemodes by custom implementations is not supported in this release; move an unowned same-name directory aside before enabling automatic official installation. Core Foundations resources support the custom replacement fields described below.

## Resource modes and dependency behavior

- **Disabled**: turn off Enable Foundations. The helper parks every active top-level `hmp-*` directory under `foundations-disabled/`; it does not require a DB and does not erase files, player data, configs or database tables. Vanilla standalone resources outside the reserved `hmp-*` namespace remain available when Enable custom resources is on.
- **Full**: activates all 30 official core resources from the one pinned v0.12.0 pack. Individual core toggles are ignored in this mode by design. Optional gamemodes remain independently selectable in **03 Framework → Foundations**.
- **Custom**: each core resource has an enable toggle and optional replacement source path. The core trio `hmp-mysql`, `hmp-lib`, and `hmp-core` is mandatory. Optional core resources and gamemodes are accepted only when every transitive dependency is enabled and its version agrees. Missing resources, version mismatch, cycles or undeclared replacement requirements fail AMP Update/startup with a resource-specific message.

AMP's settings manifest exposes all 30 core resources, optional gamemodes, version/mode controls and replacement paths in the single **03 Framework → Foundations** tab. Ordered field values put Enable Foundations first, then general controls and resource groups. AMP has no dependable dynamic control dependency UI here, so the helper enforces dependency closure and emits actionable errors. Settings remain visible when the master toggle is off; the helper enforces the disabled mode. Selection is stored in AMP settings and adapter state, and survives process restarts.

The [Generic Module guide](https://github.com/CubeCoders/AMP/wiki/Configuring-the-%27Generic%27-AMP-module) documents `Category` as the left-side tab and setting types, but no conditional-visibility, collapsible-section, live status field, or shared-binding property. There are no separate visual dividers inside the Foundations tab; field order and resource-purpose labels provide grouping. AMP's tab control therefore remains visible when Foundations is off, while helper validation enforces the mode and dependencies.

## Custom replacements

In Custom mode, set a resource's replacement field to a directory relative to that AMP instance, outside `resources/` and `foundations-disabled/` (for example `custom-replacements/hmp-inventory`). Its directory and manifest name must be the canonical upstream resource name. The helper checks that its manifest declares every upstream export and dependency at the pinned version, validates all manifest scripts and files, rejects symlinks and keeps the source directory out of update paths. On activation it snapshots any previous active variant under `backups/resource-variants/`. The external replacement source is never edited or automatically updated.

Manifest declarations only prove that a replacement claims the expected interface. They cannot establish behavioral/API equivalence. Replacement developers should target the v0.12.0 exported API, dependency versions, entrypoint role, asset scheme and current ArcaneMP scripting capabilities; use declared dependencies to express startup requirements and validate in a disposable server and client before production. A matching name is insufficient.

## Database, settings and data protection

Foundations requires an empty database, not a hand-imported schema. Upstream supports MySQL 8.x and MariaDB 10.6+. It supports `HMP_MYSQL_*` environment variables and states that it does not load `.env`; variables must be present in the server process. Connection fields are in **02 Database** and retain their original setting identifiers. The helper passes those values to ArcaneMP only when Foundations is enabled or when the operator explicitly enables database access for standalone custom resources. Vanilla remains database-free by default. The helper checks a private/loopback endpoint with the system MySQL CLI and expects a database-scoped account. It does not provision services, schemas, users or grants and does not publish a database port. Backups use `MYSQL_PWD` in a subprocess environment (never a command-line password), mode-restricted local SQL and config copies.

AMP itself does not have native database provisioning/management. The official AMPTemplates repository includes a MariaDB service template for a separately managed AMP service instance, but that is not automatic schema/user provisioning for this game module. Prefer an existing private service or a separately administered/private-network container. Do not expose or firewall-open MySQL/MariaDB publicly. Use **Validate database connection** to run an authenticated `SELECT 1`; use **Back up database now** to create an explicit SQL/config backup in the owning instance's private `backups/` folder. The pre-update backup toggle protects automatic Foundations update/startup migration paths. Upstream resources perform any schema migration; this helper does not initiate or automatically reverse migrations. Keep the matching SQL dump for restoration by a database administrator if code rollback alone is insufficient.

The official pack's `examples/config/data/hmp-*.json` files are copied only when the corresponding data file does not exist. Existing config is never overwritten. Disabling a resource parks only its code outside resource discovery; database tables and data remain untouched. Resource update backups preserve replaced code. Foundations schema migrations are not reversed by code rollback; restore a matching database backup when needed.

When `hmp-admin` is selected, an optional bootstrap secret is validated to be at least 16 UTF-8 bytes. Upstream's recommended safety environment is `HMP_ADMIN_REQUIRE_VERIFIED=true` and `HMP_ADMIN_UNSAFE_ASSERTED_BANS=false`; the helper sets these conservative defaults unless the process already defines them. Do not put secrets in custom resources, chat or Git.

## Legacy overlap prevention

Upstream installation documentation warns against loading its demonstration resources beside Foundations because selectors, UI, interactions and state may conflict. Before Foundations startup this integration blocks these observed names and preserves their files: `hmp-discord`, `charselect`, `interactables`, `breakables`, `rp-core`, `rp-inventory`, `rp-ui`, `roles`, `house`, `housepoints`, `items`, `audio`, `blips`, `doors`, `emotes`, `spells`, `progression`, `spellupgrades`, `duels`, `pvp`, `blips-dev`, `gamemode`. Resolve overlaps manually after backup; no legacy resource is silently deleted.

## Client delivery and loading

The upstream manifests use `mafiahub.clientScripts`, `mafiahub.files`, and dependency declarations. ArcaneMP also accepts the legacy `client`, `server`, and `clientFiles` aliases and string-form dependency names; the integration validates these forms alongside the newer fields. The catalog validates every declared entrypoint and verifies `files` globs resolve to non-symlink client assets. It leaves automatic resource discovery and actual load execution to ArcaneMP. Static validation does not prove ArcaneMP streamed or mounted those files; verify UI, fonts, icons and resource web views with a real Windows client.

## Status output and test boundary

AMP Update and process console report detected ArcaneMP, framework and Node versions, selected Foundations release, mode/resource graph status, and DB connection success/failure. AMP does not provide a verified dynamic read-only display field for these runtime values in this Generic Module, so they are reported in the live console.

Automated tests validate configuration rendering, dependency and cycle rules, custom replacement path/contracts, safe archive extraction, resource parking, data preservation, update checksum/rollback fixtures and vanilla/database separation. They do not execute proprietary server binaries, perform a real DB connection, prove API behavior, stream client files or exercise AMP's process monitor. Live AMP and client testing remains required.

## Official sources

- [ArcaneMP server hosting and local information API](https://docs.arcane.mp/guides/hosting-a-server/run-a-server/)
- [HMP Foundations v0.12.0 compatibility matrix](https://github.com/arcane-mp/foundations/blob/v0.12.0/COMPATIBILITY.md)
- [HMP Foundations v0.12.0 installation guide](https://github.com/arcane-mp/foundations/blob/v0.12.0/INSTALL.md)
- [HMP Foundations database guide](https://github.com/arcane-mp/foundations/blob/v0.12.0/DATABASE.md)
- [HMP Foundations v0.12.0 source and manifests](https://github.com/arcane-mp/foundations/tree/v0.12.0/resources)
- [Foundations release v0.12.0](https://github.com/arcane-mp/foundations/releases/tag/v0.12.0)




## Applying Foundations settings

Enable Foundations, keep its verified version pin, save, choose **Apply Configuration** and run AMP Status → Update. New configurations have Auto Install enabled; the master Foundations toggle remains off by default. Turning Foundations off parks manager-owned code and preserves its files/configuration/data. Mixed activation with Academy remains blocked pending compatibility review.
