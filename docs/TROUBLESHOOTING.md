# Troubleshooting

## AMP template and configuration

- **ArcaneMP template is missing:** add `procoder-uk/ArcaneMP-AMP:main` as an AMP configuration repository, fetch, refresh template list, then refresh browser. Do not type a beta tag.
- **Category tabs appear numbered:** this is intentional. AMP Generic Module does not document top-level category ordering; the observed sidebar is alphabetical. Prefixes 01–05 preserve the desired sequence.
- **A setting is not present in multiple pages:** AMP Generic Module has no documented shared setting binding. There is one canonical control per identifier; the linked page is named in the description.
- **Dynamic resources do not appear as AMP form fields:** AMP does not document per-instance dynamic manifest creation. Edit the instance-local `resource-manager/registry.json` with File Manager and inspect the status report instead.
- **AMP doesn't resolve a custom setting:** custom fields use `{{SettingName}}` in this template, not `{{$SettingName}}`. The update helper rejects unresolved placeholders rather than silently applying defaults.

## First installation and runtime

- **First `Status → Update` asks for the ZIP:** this now means folder preparation succeeded. Upload the official server ZIP into `GenericApplication/uploads/`, verify the path under **01 Getting Started**, select install/update, and run the task again.
- **No ArcaneMP runtime found:** Linux runtime names are `ArcaneMPServer`, `crashpad_handler`, and one versioned `libnode.so.*`. Upload a prepared server-linux ZIP or complete official release ZIP. Client files are ignored; Windows content is never installed on Linux.
- **Unexpected executable/archive path:** create a clean archive preserving the top-level `server-linux/` directory, or upload the untouched official release. The helper rejects unknown executables, symlinks, traversal, duplicate entries and special files.
- **Checksum mismatch:** confirm the archive is byte-for-byte the official file associated with that official checksum. Clear the checksum only when the publisher did not supply one and you accept that integrity cannot be independently authenticated.
- **Runtime update failed:** leave the instance stopped and inspect AMP output plus `backups/arcanemp-runtime/`. The runtime importer uses staged replacement/recovery. Use the explicit rollback operation only after checking the backup metadata.
- **Binary cannot load a library:** keep `ArcaneMPServer`, `crashpad_handler`, and the matching release's `libnode.so.*` together. Do not mix files from release archives.

## Framework/database

- **Foundations refuses startup:** validate ArcaneMP runtime metadata, Foundations v0.12.0 pack versions and all selected-resource dependencies. The pack is version-cohesive; do not mix resource versions. Current official compatibility docs use HogwartsMP naming, so ArcaneMP host continuity still requires live verification.
- **Database connection refused:** start the separate private database first; confirm route/port from the game instance. Container loopback is local to that container. Do not expose 3306 publicly.
- **Database access denied:** check database, username, password and SQL account host. Foundations schema changes require database-scoped privileges as documented upstream.
- **mysqldump missing or fails:** install/configure the system database client through host administration. The unprivileged ArcaneMP helper does not install packages. A requested backup failure blocks the related operation.
- **Code rollback leaves migration error:** framework rollback does not reverse database migrations. Stop the server and restore the SQL backup matching the prior code, if appropriate.
- **Academy is blocked:** source installation requires explicit permission confirmation; there is no upstream license or release pin; runtime API compatibility is unverified. `academy-management` remains explicitly excluded.

## Custom resources

- **Resource install refused:** check exact `package.json` name, archive member paths, client/server scripts and the registry's exact archive path. Only one approved upload per operation is supported. Unknown executable-mode files and unmanaged name collisions are refused.
- **Dependency cycle/missing dependency:** check actual MafiaHub `resourceDependencies` and the registry dependency entries. A matching folder name alone does not satisfy requirements.
- **GitHub update check fails:** verify public repository URL, ref, branch and API availability. Private repositories are unsupported and no GitHub credentials are stored. A passing check does not approve code for installation.
- **Custom file not active after disable:** disabled code is parked under `custom-resources-disabled/`. Set registry `enabled` true and reconcile while the server is stopped.
- **A `.amp-custom-stage-*` directory exists after interruption:** the resource was not activated. Keep the instance stopped, inspect the directory for partial extraction, and remove it manually only after confirming the owned upload/archive remains intact.

## Network and connection

- ArcaneMP client connections need the allocated game port on both UDP and TCP. TCP is used for resources and server information; do not open extra API ports.
- A masterlist listing key is optional. Blank `ServerToken` leaves a server unlisted while direct connect remains available.
- AMP administration, SSH and database ports are not opened by this template. Keep AMP administration behind Tailscale/private management and apply host/provider firewall rules only for services you deliberately expose.
- Use a client matching the installed ArcaneMP release. CI cannot verify the external player handshake or client asset delivery.

When sharing logs, remove tokens, password values, database hosts/credentials, admin bootstrap secrets and player identifiers.

