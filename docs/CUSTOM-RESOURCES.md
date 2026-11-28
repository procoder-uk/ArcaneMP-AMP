# Custom Resource Manager

## AMP interface boundary

AMP's Generic Module interface exposes fixed configuration fields and the standard **Status → Update** task. Its published interface does not document generated per-resource controls or custom action buttons. This integration uses fields in **05 Custom Resources** and one selected operation in **01 Getting Started**. The instance-local registry is `resource-manager/registry.json`; helper-generated review and status reports are under `resource-manager/`. There is no fixed resource count limit.

The manager is opt-in at install time, never performs automatic third-party installation or updates, and requires the server to be stopped for source mutation. Every GitHub source is resolved to an immutable full commit SHA, downloaded over HTTPS from GitHub's archive service, checked for safe paths and a SHA-256 digest, and staged inside the owning AMP instance. Each approval is bound to that exact commit and archive digest.

## Register a source

Set **Enable custom resources** in `03 Framework → Custom` to on. In `05 Custom Resources`, supply a safe registration ID, exact package name, display name, source type, framework, and enabled state. For GitHub, provide a public URL and optional branch/tag/full commit. For uploaded ZIPs, upload the archive through this instance's AMP File Manager under `uploads/resources/` and set its instance-relative path. GitHub private repositories and arbitrary download URLs are unsupported.

For a GitHub repository with multiple resources, choose **Inspect GitHub repository resources** and run **Status → Update**. The helper lists every recognized `package.json` resource with its exact relative path and pinned commit in `resource-manager/repository-inspection.md`. This only inspects source; it does not register or install any resource. Register one exact resource and set its `CustomResourcePath` when a repository contains multiple candidate copies.

After setting the form fields, choose **Register custom resource** and run **Status → Update**. Re-registering the same ID updates its source description and clears prior approval. It never takes ownership of installed files with a matching name.

## Review, approve, and install

1. Choose **Inspect registered source** and run **Status → Update**.
2. Read `resource-manager/reviews/<id>.md`; open the exact staged archive and review its source, data handling, dependencies, client-delivered code/assets, license, and permission to use it. The report includes the exact source commit, selected resource path, version, and archive SHA-256.
3. Confirm you have the rights and authorization to use/distribute the resource. Public repository visibility is not a license. This integration does not determine whether third-party license terms permit your use.
4. Enable **I have reviewed custom resource code before installation** and choose **Approve reviewed source**. Approval only covers the exact commit and digest printed in the report.
5. Choose **Custom Resources — Install** and run **Status → Update**. Check the console and `resource-manager/STATUS.md`; run a controlled server start before admitting players.

Only one resource is installed or updated per operation. A valid resource has a real ArcaneMP `package.json` with non-empty server/client/shared script lists or client files. Every declared script and client file pattern must resolve inside the selected resource. The helper does not run shell commands, package-manager scripts, build steps, or archive executables. It rejects traversal, symlinks, hidden/secret-like files, native binaries, executable-mode files, oversized archives and unsafe collisions. It extracts only the selected resource directory and excludes data, backups, logs, caches and `node_modules`.

The manifest's `resourceDependencies` determines ArcaneMP loading order and must point to installed resources at compatible versions. Missing dependencies, version mismatches and cycles prevent install/start. Registry `dependencies` and `conflicts` add explicit operator-declared constraints. If the interface between two modules is behavioral rather than in the manifest, document and validate it manually; a matching name is not proof of compatibility.

## Update and rollback

For GitHub, select the new branch/tag/commit, choose **Inspect registered source**, review the newly generated report and code, enable the review confirmation, choose **Approve reviewed source**, then choose **Custom Resources — Update Selected**. A moving branch is only a discovery input; installation remains pinned to the resolved commit and downloaded archive digest. An unchanged commit and digest is a no-op. Uploaded updates require uploading the new ZIP and repeating inspection and approval. Update checks never modify installed code.

Before replacing existing manager-owned code, the helper checks free disk space, validates the complete planned dependency graph, preserves resource `data/`, `config/`, and metadata-declared configuration files, and creates a dated code/data/config backup under `backups/custom-resources/<resource>/`. An operation journal allows recovery after an interrupted directory swap. A failed install restores the previous resource. Choose **Custom Resources — Rollback** to restore the previous source snapshot; player data/configuration is retained. Database migrations and third-party external data stores cannot be reversed by restoring resource code—use the matching database backup if needed.

**Remove custom resource code to backup** refuses if an enabled resource depends on it. It moves the entire installed resource directory (code, data and config) to `backups/custom-resources/<resource>/` rather than deleting it. **Remove custom resource registration** works only after code is out of active/parked resource discovery and retains all backups. These actions do not drop database tables. To temporarily disable/re-enable a manager-owned resource, set its registry `enabled` field and choose **Reconcile custom resource enablement**; the entire directory is parked under `custom-resources-disabled/` and restored on enable.

## Configuration discovery and edits

AMP does not create per-resource controls from an uploaded manifest. An optional `arcanemp-amp.json` can declare relative config files and typed fields. Choose **Discover custom configuration** to report how many declared files/fields are available, then edit `resource-manager/configuration/<id>.json` in the instance File Manager using a JSON object keyed by declared file path. Example:

```json
{
  "config/settings.json": {
    "enabled": true,
    "staffWebhook": "secret value"
  }
}
```

Choose **Custom Resources — Validate Configuration** before **Custom Resources — Apply Configuration**. Only declared fields and types are accepted; sensitive values are not printed. Application merges declared values into the resource's own JSON config while preserving unrecognized existing keys. It snapshots the affected files and restores them if an apply fails. Keep configuration values private; File Manager access is governed by AMP instance permissions. For unsupported formats or resources without metadata, edit only after manual review and backup.

## File registry and migration

The registry uses schema version 2. Existing schema version 1 files migrate in place with a private `resource-manager/registry-backups/registry-v1-*.json` copy. Old approvals that were not bound to both a full commit (or uploaded marker) and archive SHA-256 are cleared; their registrations remain. Review and approve them again before installation. Registry edits are validated on each operation. Do not put passwords, tokens, database dumps or player data in registry entries or source archives.

AMP's fixed Update selector includes each manager operation. Save configuration changes before every action. `Custom Resources — Check for Updates` validates current registrations and enablement. `General — Check All Components for Updates` reports GitHub release/ref metadata and installed state; it never installs or updates source. Third-party resources execute with the ArcaneMP instance account and may access that instance's files/network, so source review and least-privilege isolation remain essential.

## Developer requirements for replacement resources

Use the exact ArcaneMP manifest name and declare ordered `serverScripts`, `clientScripts`, `sharedScripts`, and client-delivered `files` explicitly. Keep secrets and authoritative database work in server-only scripts. Declare every hard dependency and compatible version in `mafiahub.resourceDependencies`; avoid cyclic dependencies. Do not rely on load priority in place of dependency declarations. Document licenses, external services, migrations, backups, restart needs, supported ArcaneMP versions and interfaces. If supplying `arcanemp-amp.json`, use the schema in `arcanemp-amp.schema.json`; keep paths resource-relative and exclude player data or secrets from defaults. See [Resource Metadata](RESOURCE-METADATA.md) and [Custom Resource Development](CUSTOM-RESOURCE-DEVELOPMENT.md).
