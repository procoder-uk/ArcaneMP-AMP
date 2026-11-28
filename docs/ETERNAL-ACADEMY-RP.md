# Eternal Academy RP source audit

## Renamed upstream repository

The upstream project is now published at [Reissmc/ArcaneMP-Academy](https://github.com/Reissmc/ArcaneMP-Academy). The reviewed source object `1b8043d52ce7eb81a5568ab0241c260a25970756` exists in that repository, and the archive root at that immutable commit is `ArcaneMP-Academy-1b8043d52ce7eb81a5568ab0241c260a25970756/`. The installer/catalog URL has been updated to the renamed repository while retaining the same commit pin.

The repository API reported no declared license, and no `LICENSE` file was present at the reviewed commit or the observed upstream head (`82e9e3314d59dcc8b8399c88eb78b6a369f408c9`, checked 2026-11-28). Installation therefore continues to require separate operator authorization; public visibility does not grant redistribution rights. The observed head was 149 commits ahead of the reviewed pin and has seven additional resource manifests (38 versus 31). All 31 existing resource `package.json` blobs were identical in the compared trees; runtime code and data changed, and the live head also contains newer player/state data. The integration does not adopt that moving head. Review a new immutable commit, security changes, manifest/API compatibility and license before changing the pin.

## Findings and support boundary

This integration pins the modular source repository to commit `1b8043d52ce7eb81a5568ab0241c260a25970756`. It does not follow the moving `main` branch and does not vendor or redistribute the source. No published GitHub release or `.fwpak` package was present at the pinned revision; source modules use `resources/<name>/package.json` with MafiaHub `serverScripts`, `clientScripts` and `files`, so the installer consumes source resource directories rather than treating them as `.fwpak` archives.

**The source has no LICENSE file.** Public visibility is not a redistribution license. Installation is disabled until the server owner checks **I have permission to install the pinned Academy source**. This checkbox records the operator's authorization; it does not grant redistribution rights. This template neither commits nor republishes Academy source files.

The repository contains 30 modular `academy-*` resources and a separate legacy monolithic `hogwarts-rp` resource. The legacy directory overlaps the modular resources and is deliberately excluded from the installer/catalog. The installer extracts only selected modular directories, rejects path traversal and symlinks, rejects executable-mode files, and excludes upstream `data/`, backup, hidden, and secret-like paths. Existing local `data/` directories and JSON configuration are copied forward during code updates and rollback. The separate `server/data/` player data tree is never extracted.

No SQL driver, SQL connection setting or database client was found in active modular source during static inspection. The audited code writes JSON files. That does not prove future source or custom replacements never use a database; the Foundations 02 Database fields are not automatically applied to Academy.

Package manifests do not declare `resourceDependencies`. The catalog therefore records cross-module requirements inferred from source references. These are explicitly an integration-side static inference, not an upstream compatibility contract. The helper requires inferred dependencies to be enabled, detects cycles, reports unavailable dependencies and validates manifest script/client asset paths. AMP's one-level resource discovery supports `resources/academy-name/package.json`; grouping directories are not used.

Manifests describe client-bearing scripts/assets using `clientScripts` and `files`; the helper verifies that those files are present so ArcaneMP can package them for connected clients. No published ArcaneMP compatibility matrix for Eternal Academy RP 1.15.1 was found, and this code has not been tested on a live ArcaneMP/AMP server. Installation is not a compatibility claim.

## Security exclusions

The pinned `academy-management` module is blocked by default and rejected if selected. Its source grants the hard-coded account `reiss1892` administrator, reads `/opt/arcanemp/academy-whitelist-api.secret`, and refers to `academy-whitelist-api` and `academy-whitelist` resources that are absent from the modular catalog. Do not bypass this block by manually copying that resource into the active discovery directory. A safe upstream implementation and the missing dependencies must be reviewed first.

The legacy `hogwarts-rp` monolith is not installed alongside modular resources. The helper rejects the known legacy overlap at startup. No upstream server binary, source archive, credential, local player profile or generated backup is included in this repository.

## Configure and operate in AMP

1. Review the source authorization and compatibility boundary above.
2. In **03 Framework → General**, select **Eternal Academy RP**.
3. Leave **Enable Eternal Academy RP** off until the official ArcaneMP runtime is installed and the source authorization is confirmed.
4. Select individual resources in the single **03 Framework → Academy** tab. Every module toggle defaults off. Enable all required inferred co-selections; the helper reports the exact missing module when selection is invalid.
5. For a custom replacement, enter an instance-relative directory outside `resources/` and `academy-disabled/`. Its `package.json` must use the exact module name, declare `mafiahub.exports`, declare the inferred dependencies, and include every manifest-listed script and client asset. A matching name is insufficient. Static checks cannot prove behavior.
6. Ensure **Enable Foundations** is off. Do not try to run both frameworks together.
7. Set **Enable Eternal Academy RP** on, save settings, choose **Install / Update Eternal Academy RP** in **Runtime and resource maintenance operation** on **01 Getting Started**, then run AMP **Status → Update** while the server is stopped.
8. Inspect update output, then select **Validate Academy selection** and run AMP **Status → Update**. Start the server only after validation succeeds; watch the console for API/runtime and resource-load failures.
9. To disable Academy without deleting its files, turn off **Enable Eternal Academy RP** and run **Validate / reconcile settings** through Status → Update. Managed modules are moved into `academy-disabled/`; player data, JSON configuration and code remain there.
10. To switch frameworks, stop the server and run reconcile with the desired selector/toggles. Existing resources are parked rather than removed. Foundations data/database contents are not modified by Academy operations.

**Install / Update Eternal Academy RP** downloads the pinned GitHub commit archive over HTTPS during the existing AMP Update task; no shell installer or arbitrary external script is run. The archive is not signed by this integration. The immutable commit hash is the version pin, and AMP output reports that source commit. To update to a different commit, the template catalog and reviewed pin must be changed deliberately; the instance cannot select arbitrary `main` commits.

**Rollback Eternal Academy RP** restores the most recent retained resource-code snapshot. It preserves current `data/` directories and JSON configuration, and stores the code being replaced in another per-instance snapshot. It does not migrate or roll back any database. Use an external backup as well before a production change.

## Resource catalog

| Module | AMP tab | Purpose | Inferred source dependencies |
| --- | --- | --- | --- |
| `academy-actions` | Gameplay | Action and interaction flows for Academy gameplay. | `academy-ui`, `academy-characters`, `academy-height` |
| `academy-admin` | Administration | Administrative commands and staff tools. | none identified |
| `academy-apparition` | Travel and Magic | Apparition travel gameplay. | none identified |
| `academy-aurorflight` | Travel and Magic | Auror flight gameplay. | `academy-ui` |
| `academy-characters` | Characters and Players | Character creation and character selection. | `academy-sorting`, `academy-menu`, `academy-ui`, `academy-actions` |
| `academy-chat` | User Interface | Academy chat interface and message handling. | `academy-characters` |
| `academy-chess` | Activities | Chess activity and interface. | `academy-ui`, `academy-characters` |
| `academy-clock` | School and Sorting | In-game Academy clock and time display. | none identified |
| `academy-clothes` | Economy and Inventory | Clothing selection and purchase flows. | `academy-ui`, `academy-menu`, `academy-galleons`, `academy-characters` |
| `academy-combat` | Travel and Magic | Combat gameplay and presentation. | `academy-ui` |
| `academy-crest` | Characters and Players | Player house crest display. | `academy-characters` |
| `academy-detention` | School and Sorting | Detention and school discipline workflows. | `academy-ui`, `academy-characters` |
| `academy-emotes` | User Interface | Player emote interface and playback. | none identified |
| `academy-floo` | Travel and Magic | Floo travel points and travel flow. | `academy-trace`, `academy-ui` |
| `academy-galleons` | Economy and Inventory | Player galleon balances and economy functions. | `academy-ui`, `academy-characters`, `academy-clothes` |
| `academy-height` | Characters and Players | Character height selection and presentation. | `academy-characters`, `academy-ui` |
| `academy-inventory` | Economy and Inventory | Player inventory interface and state. | `academy-galleons` |
| `academy-management` | Administration | Lesson/staff management. | **Blocked:** hard-coded admin, host secret path and unavailable whitelist modules. |
| `academy-menu` | User Interface | Main Academy menus and navigation. | `academy-ui`, `academy-characters`, `academy-detention` |
| `academy-players` | Characters and Players | Player list, details and related actions. | `academy-characters`, `academy-ui`, `academy-xp`, `academy-menu`, `academy-detention` |
| `academy-radial` | User Interface | Radial menu for player actions. | `academy-inventory`, `academy-wardrobe` |
| `academy-rescue` | Gameplay | Player rescue and assistance gameplay. | `academy-ui` |
| `academy-sorting` | School and Sorting | House sorting and sorting interaction. | `academy-ui`, `academy-characters` |
| `academy-tm` | School and Sorting | Academy time-management feature. | none identified |
| `academy-trace` | Travel and Magic | Trace and restricted-area gameplay. | `academy-ui`, `academy-characters`, `academy-detention` |
| `academy-ui` | Core Resources | Shared Academy UI assets and interface foundation. | none identified |
| `academy-wardrobe` | Economy and Inventory | Player wardrobe and appearance UI. | none identified |
| `academy-welcome` | User Interface | Welcome and first-join interface. | none identified |
| `academy-world` | Core Resources | Shared Academy world gameplay integration. | none identified |
| `academy-xp` | School and Sorting | Player experience and progression display. | `academy-ui` |

## Outstanding verification

- Upstream still needs a license/permission clarification, stable release/version policy, documented dependencies, and a safe replacement for `academy-management`.
- ArcaneMP scripting API compatibility, Node runtime/API usage, first-install data defaults, module interactions, and client resource delivery need a live test using a disposable AMP instance and client.
- Static manifest and extraction tests do not establish live AMP UI behavior or runtime compatibility.



## Applying Academy settings

Enable Academy, confirm its separate source authorization, select the intended modules, save, then choose **Apply Configuration** and run AMP Status → Update. Missing selected modules are installed from the reviewed immutable commit. Existing unowned resource directories are never overwritten. Academy and Foundations may both be installed only when a safe staging model exists; simultaneous activation remains blocked by compatibility validation.
