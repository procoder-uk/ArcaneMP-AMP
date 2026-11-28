# Update Discovery, Install and Rollback

## AMP's supported action

The Generic Module offers update stages, not a documented custom per-template button or read-only live status field. In **01 Getting Started**, set **Maintenance operation**, save, then run the normal AMP **Status → Update** action. The selection is authoritative and shared; other pages refer to it in their descriptions. Check the AMP update/console output.

Status checks write `resource-manager/status.json` and `resource-manager/STATUS.md`. Reports contain source/version/check status but no tokens, database password, package secret or admin secret. They are static snapshots, not AMP live fields.

## What checks report

- ArcaneMP runtime: installed build markers, embedded Node version and checksum. Server releases are distributed through the official Discord; this integration does not scrape private channels or claim a public version API. It reports that the manual release check is required.
- Foundations: compares the installed state with the resource catalog's verified v0.12.0 pin and checks the official GitHub release/API compatibility when reachable. Newer upstream tags are not offered for installation without a reviewed catalog/pin.
- Academy: shows the approved immutable source pin and installed commit; no GitHub release metadata was present at the last audit. Its source permission and runtime compatibility remain the operator's responsibility.
- GitHub registry entries: public repo, latest release or selected branch commit can be observed from `api.github.com`; this is discovery only. It does not download or install a third-party archive. Rate limits, private repositories, deleted sources and API/network failure are reported as failed checks.
- Uploaded resources: show the installed version when available; manual update review is required.

Automatic update installation is not enabled. Foundations has its existing opt-in automatic pinned update behavior, default off and guarded by compatibility checks/database backup. Custom-resource auto-update is only registry metadata and does not activate an automatic updater.

## ArcaneMP runtime install/update

1. Stop the AMP instance and get a compatible official release from the Discord linked on [arcane.mp](https://arcane.mp/).
2. Upload a prepared `server-linux.zip` or the complete official release ZIP to `uploads/`.
3. Confirm the path under **01 Getting Started**; do not replace an existing custom path blindly.
4. Select **ArcaneMP — Install**, save, and click **Status → Update**.
5. The helper validates the ZIP and ELF x86-64 architecture, stages selected Linux runtime files, retains old executable/libraries and state, and swaps the runtime only after validation. Unknown executable/library files, ambiguous runtime paths, traversal, links, special files and incomplete runtime sets are rejected.
6. If install fails, the helper restores the prior runtime using transaction recovery. Use **Rollback ArcaneMP runtime** to restore the previous committed runtime deliberately.

The helper never downloads, executes, or redistributes proprietary ArcaneMP binaries. No official checksum/signature is assumed. Provide SHA-256 only when published by ArcaneMP.

## Foundations

Check versions without mutation. **Foundations — Update** updates the pinned stack, while **Frameworks — Update All Installed** checks every installed framework, whether active or inactive. Save and run **Status → Update** while stopped. Database connectivity and the pinned release catalog are verified before code changes. Existing resource selections/replacements are reconciled; code snapshots are retained. Rollback restores resource code only, not database migrations. Restore a matching SQL dump manually if schema compatibility requires it.

## Academy and custom resource updates

Academy installation is explicit, requires source authorization, uses the immutable pin and retains a code rollback. Upstream lacks a license and verified runtime compatibility. The helper does not update it to a moving branch. `academy-management` remains blocked.

Custom resources can be installed from a reviewed uploaded ZIP or a public GitHub source resolved to an immutable commit. Inspect and explicitly approve every new source and archive digest; no resource auto-installs or auto-updates. Updates create a local code/data/config backup, stage and validate the new manifest, then swap directories under an operation journal. Individual code rollback restores a previous snapshot; database migrations and external service data are not reversed. Custom resource removal moves the entire directory into `backups/custom-resources/` and never drops database tables. Use the **05 Custom Resources** actions documented in [Custom Resource Manager](CUSTOM-RESOURCES.md); AMP still uses the standard **Status → Update** task.

## Transaction recovery

Do not kill AMP during a runtime/Foundations transaction. The helper uses its instance-local operation lock and journal to recover runtime/framework swaps on the next operation. An interrupted custom resource ZIP extraction remains in a hidden `.amp-custom-stage-*` directory and is not activated; inspect it while the server is stopped before manually removing it. The uploaded source archive, player data, configurations and existing backups are not erased by preparation or disablement.

