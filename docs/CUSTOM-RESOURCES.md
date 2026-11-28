# Custom Resource Manager

## AMP interface boundary

AMP Generic Module manifests provide fixed settings. The official Generic Module guide does not document repeatable fields, per-instance generated field definitions, shared controls, custom buttons, or live dynamic resource tables. This integration therefore keeps a single per-instance JSON registry at `GenericApplication/resource-manager/registry.json`, editable using AMP File Manager. Update operations are selected in **01 Getting Started** and run through **Status → Update**. Status is written to `resource-manager/status.json` and `resource-manager/STATUS.md`.

Directory preparation is idempotent and creates the registry only if absent. It never replaces an existing registry or README. The same applies to `uploads/resources/README.txt`.

## Register an uploaded resource

1. Review the resource's source code and confirm that you have permission to use it. JavaScript runs as the ArcaneMP instance account.
2. Prepare a ZIP containing the selected resource directory and its real MafiaHub `package.json`; do not include unrelated files, an installation script, credentials, player data, or a database dump.
3. Upload it through this AMP instance's File Manager into `uploads/resources/`.
4. Edit the `resources` array in `resource-manager/registry.json`. Example:

```json
{
  "schemaVersion": 1,
  "resources": [
    {
      "id": "sample-status",
      "displayName": "Sample Status",
      "sourceType": "uploaded",
      "archivePath": "uploads/resources/sample-status.zip",
      "resourceName": "sample-status",
      "enabled": true,
      "approved": true,
      "requiredFramework": "vanilla",
      "dependencies": [],
      "conflicts": [],
      "autoUpdate": false
    }
  ]
}
```

5. Stop the game instance if running. Select **Install approved uploaded resources**, save, then run **Status → Update**.
6. Check the AMP console and the `resources/sample-status/` files. Start the server only after resource review and validation.

The archive can contain the resource at its root or below a path such as `resources/sample-status/`; the helper identifies exactly one `package.json` whose `name` matches `resourceName` and extracts only files below that directory. Traversal, symlink, special-file, duplicate-name, executable-mode entries, missing client/server scripts and oversized archives are rejected. Build scripts and package-manager lifecycle hooks are never run.

Install one approved upload per operation. Existing resource names are never taken over or overwritten. The manager keeps the original ZIP hash, source path and installed version in AMP state. A resource without a verified source release reports that a manual update check is required; repeat installation is not an update operation.

The **05 Custom Resources** page includes a separate code-review confirmation checkbox. It defaults off. Enable it only after reviewing the archive; the registry's per-entry `approved: true` must also be set. This is a second explicit operator gate, not a security scan.

## Disable and re-enable

Set the entry's `enabled` property to `false`, save it, select **Reconcile custom resource enablement**, and run **Status → Update** while stopped. Its complete directory is moved to `custom-resources-disabled/`; the helper does not delete it. Change back to `true` and reconcile to restore it. Existing resource data travels with its directory. This is code parking, not a player data backup.

There is no automatic permanent uninstall. For removal, stop the instance, back up the directory and any application-specific data, remove the registry entry deliberately, then archive the parked resource outside active AMP discovery. Never delete a resource's database tables from this helper.

## GitHub registry entries

An entry may use `sourceType: "github"`, `repositoryUrl: "https://github.com/owner/repository"`, a `resourceName`, optional `ref`, and `enabled: false`. The check operation queries public GitHub repository/release/ref metadata and records observed version/commit. It does not fetch resource archives or install/execute code. Private repositories, deleted repositories, rate limiting, or moved/redirected API resources may fail visibly. There is no GitHub credential support.

Do not mark a GitHub registration as installed by merely adding a name. For the current implementation, prepare and review a ZIP yourself, then register it as an uploaded resource. Automatic repository install/update/rollback is deferred until an allow-listed archive flow and operation journal can be tested.

## Dependencies, conflicts and frameworks

Registry dependencies and conflicts are declarative and validated. Resource `package.json` `mafiahub.resourceDependencies` are authoritative for actual loader order and are validated against installed manifests. A custom registry can currently install uploaded packages with a `package.json`; it does not rewrite third-party metadata. Required framework should match the selected framework. Cross-framework Mixture remains blocked. Keep one owner per provider such as character selection, inventory, economy, HUD, radial menu, chat or administration.

The helper currently treats the HMP and Academy names as reserved and refuses custom registry ownership of `hmp-*`, `academy-*`, or legacy `hogwarts-rp`. Use the framework's own replacement controls for supported Foundation/Academy replacements. Custom replacement compatibility is never inferred from a matching directory name alone.

## Configuration

Configuration does not automatically become AMP controls. AMP has no documented safe instance-specific configuration field generator. If a resource includes optional `arcanemp-amp.json`, the helper validates its schema and paths; it does not automatically edit its settings or expose arbitrary JSON as AMP controls. Use AMP File Manager to edit reviewed config files while excluding player records, inventories, credentials, tokens, database dumps, caches and runtime state. Run a controlled test restart after config changes.

For metadata format, see [RESOURCE-METADATA.md](RESOURCE-METADATA.md). For author guidance, see [CUSTOM-RESOURCE-DEVELOPMENT.md](CUSTOM-RESOURCE-DEVELOPMENT.md).

