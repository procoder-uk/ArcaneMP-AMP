# Troubleshooting

Use the AMP instance console and Update output first. Do not paste server tokens, database passwords, or unredacted `server.json` into public reports.

## ArcaneMP is missing after Create Instance or Update

- Confirm the Configuration Repository is exactly `procoder-uk/ArcaneMP-AMP:main`, saved, and refreshed in AMP's main instance.
- Check the main instance log for manifest fetch errors. The repository needs root-level `manifest.json` and matching lower-case KVP/config/port/update files.
- Confirm AMP is version 2.8.0.10 or newer and that the Create Instance host is Linux x86-64.

## Refresh Configuration looks for `DeploymentTemplates/--main`

An error such as `Config manifest file does not exist: Plugins/ADSModule/DeploymentTemplates/--main/arcanempconfig.json` means AMP's existing-instance refresh step is looking under a different repository-cache directory than the one it fetched. The expected cache directory for `procoder-uk/ArcaneMP-AMP:main` is `procoder-uk-ArcaneMP-AMP-main`.

The repository metadata has been checked against the cached template: `manifest.json` has the matching GitHub origin and URL, while `arcanemp.kvp` points to the existing config, metaconfig, and KVP filenames and retains the existing application UUID. The repository prefix is empty to keep the requested display label. CubeCoders documents `prefix` as the creator-selected prefix shown for newly listed configs; it does not document the internal lookup used by Refresh Configuration. A separate community template with a non-empty `omsi` prefix has reported the same `--main` path failure, so the available evidence does not establish that this repository's empty prefix caused it.

CubeCoders support has a separate report of this exact class of failure on AMP 2.8.0.8: its owner and repository are missing from the lookup path although the correct cache directory and `Meta.OriginalSource` are present. That report did not establish AMP's internal cause. Earlier AMP release notes also mention a fix for a related Generic Module `-main` source-path error, but do not document this current refresh failure's resolution. See the [CubeCoders support report](https://discourse.cubecoders.com/t/unable-to-upgrade-own-custom-instance-state-3/43504) and [AMP 2.6.2.2 release notes](https://discourse.cubecoders.com/t/amp-phobos-2-6-2-release-notes/28134).

**No safe template-side repair is verified.** Do not create a `--main` directory, rename the fetched cache directory, change repository/application UUIDs, edit `Meta.OriginalSource`, or recreate the instance. Those actions do not correct AMP's lookup and can make future refreshes harder. The `Meta.ConfigVersion` field is still `1`: the current Generic Module documentation does not define a required incrementing policy or describe it as a refresh-source selector, so this value was not changed speculatively.

Safe handling for an affected existing instance:

1. Keep the existing instance and its application data in place. Before any later configuration refresh or template migration, take and verify an AMP backup that includes the instance data directory; separately retain the uploaded runtime archive if it is still available.
2. In the ADS configuration repository list, verify the entry is exactly `procoder-uk/ArcaneMP-AMP:main` and that Fetch Latest completes. Confirm the on-disk fetched directory remains `procoder-uk-ArcaneMP-AMP-main` and contains `arcanempconfig.json`, `arcanempmetaconfig.json`, and `arcanemp.kvp`.
3. Leave the instance's `Meta.OriginalSource`, repository ID, application UUID, `Meta.ConfigVersion`, and copied settings unchanged. Do not retry a destructive recreation as a workaround. If Refresh Configuration still reports `--main`, stop there and send CubeCoders support the sanitized ADS deployment log, AMP build number, repository entry, and the cache-directory listing.
4. After CubeCoders confirms a fix for the AMP build, take a fresh backup, update AMP/ADS as directed, fetch the repository again, and refresh the existing instance. Then verify `server.json`, port/token/password settings, Foundations selections, custom resources, runtime files, backups, and player data before starting it.

The regression test for repository metadata checks only our source URLs, IDs, filenames, and expected cache name. It cannot reproduce or certify AMP's proprietary Refresh Configuration lookup.

## AMP cannot save `amp_arcanemp.py` during Update

- The third deployment log confirms AMP joins `App.RootDir`, `UpdateSourceTarget`, and the URL-derived filename. The old `App.RootDir={{$FullBaseDir}}` was not expanded in this path operation, and `UpdateSourceTarget=GenericApplication` appended another directory. Do not add the app directory as an update target when it is already the configured root.
- The template now uses literal relative paths `App.RootDir=./GenericApplication/` and `App.BaseDirectory=./GenericApplication/`, with `App.WorkingDir=.`. All three FetchURL stages omit both `UpdateSourceTarget` and `UpdateSourceArgs`; AMP downloads each URL basename directly into RootDir. The `server.json` stage retains `OverwriteExistingFiles=false`.
- This layout follows current CubeCoders examples: the [Generic Module guide](https://github.com/CubeCoders/AMP/wiki/Configuring-the-%27Generic%27-AMP-module) defines `RootDir` as the app execution root, permits `WorkingDir` relative to it, defines FetchURL as writing to RootDir by default, and calls `UpdateSourceTarget` a directory override. The official [Python App Runner KVP](https://github.com/CubeCoders/AMPTemplates/blob/main/python-app-runner.kvp) and [update stages](https://github.com/CubeCoders/AMPTemplates/blob/main/python-app-runnerupdates.json) use relative `RootDir`/`BaseDirectory`, a separate working directory, FetchURL downloads, and Python `Executable` update stages. [OpenTTD](https://github.com/CubeCoders/AMPTemplates/blob/main/openttd.kvp) and [Big Ambitions](https://github.com/CubeCoders/AMPTemplates/blob/main/bigambitionsupdates.json) show the same relative-root and `FullBaseDir` argument patterns. `FullBaseDir` remains only in executable arguments, where the first live test confirmed AMP expands it; it is no longer used in the root or FetchURL target settings.
- In AMP's main instance, fetch `procoder-uk/ArcaneMP-AMP:main` from **Configuration → Instance Deployment → Configuration Repositories**. Existing instances may keep their copied configuration. Before retrying, inspect the failed instance's stored template values: RootDir and BaseDirectory must both be `./GenericApplication/`, WorkingDir must be `.`, and all three FetchURL entries must have no target or filename argument. Do not manually create or use the old literal-token folder.
- Then keep Foundations disabled, set **Getting Started → Install Server → Uploaded ArcaneMP Linux ZIP path** to the uploaded archive's instance-relative path, select **Install / Update ArcaneMP from uploaded ZIP** under Server and Framework Updates, save, and click **Status → Update**. The updater executable receives `{{$FullBaseDir}}amp_arcanemp.py` and `--root "{{$FullBaseDir}}"`, so it operates on the same application directory. If `server.json` already exists, the non-overwriting FetchURL stage preserves it. Back up the instance before removing any old stray files.

### ArcaneMP path layout

The Generic Module template and helper use these instance-scoped paths consistently:

| Purpose | Configured location |
| --- | --- |
| AMP application root | `./GenericApplication/` relative to this instance root |
| Process working directory | `.` relative to `App.RootDir` |
| Runtime executable | `<application root>/ArcaneMPServer` |
| Launch helper and `server.json` | `<application root>/amp_arcanemp.py` and `<application root>/server.json` |
| FetchURL destination | `App.RootDir` by default; `UpdateSourceTarget` is omitted and AMP appends the URL basename |
| Helper resource catalog | `<application root>/foundations-resources.json` |
| Active and parked resources | `<application root>/resources/` and `<application root>/foundations-disabled/` |
| Runtime/framework backups | `<application root>/backups/` |
| Uploaded Linux ZIP | Instance-relative path from **Uploaded ArcaneMP Linux ZIP path**, such as `uploads/server-linux.zip` |

## Update task reports an invalid `$UpdateAction` or literal setting value

- AMP uses different syntax for custom settings and built-in values. Custom Generic Module `AppSettings` use double braces without a dollar sign, such as `{{UpdateAction}}`, `{{EnableFoundations}}`, and `{{DatabasePassword}}`. This applies to both `App.CommandLineArgs` and `App.EnvironmentVariables` (which use the same syntax), and to executable update-stage arguments.
- Built-in AMP substitutions keep the dollar sign, such as `{{$FullBaseDir}}`, `{{$ServerPort}}`, and `{{$ApplicationPort1}}`. Do not write `{{$UpdateAction}}` or `{{$EnableFoundations}}`: AMP can pass the setting name literally instead of substituting your selected custom setting.
- The current template maps every custom framework/resource value using `{{SettingName}}`; database credentials are passed through the process environment and are not placed on the update command line. `server.json` mapped settings are handled by AMP's MetaConfig mapping and remain subject to its overwrite protection.
- After refreshing the template repository, inspect the instance configuration. If the error names an unresolved placeholder, verify that the instance has the corrected template and that the action setting is a supported value. The helper now rejects unresolved values and malformed boolean settings with an actionable console error rather than treating them as defaults.
- If a value still reaches Python literally with the corrected template, capture the sanitized AMP update log and the exact AMP version. Do not share the environment dump, server token, database password, or bootstrap secret.

`App.ExecutableLinux` is `/usr/bin/python3`; the AMP launch command and update `Executable` stage both pass the helper path as `{{$FullBaseDir}}amp_arcanemp.py` and set `--root` to `{{$FullBaseDir}}`. AMP expands that variable in the executable arguments, and the helper uses the resulting same application directory for the runtime, server config, resources, backups, and uploaded archive validation. Do not put `FullBaseDir` in `App.RootDir` or `UpdateSourceTarget`, add `GenericApplication` a second time, or put a filename in a FetchURL destination.

## Update cannot find/import `server-linux.zip`

- In **Getting Started → Install Server**, set **Uploaded ArcaneMP Linux ZIP path** to an instance-relative path such as `uploads/server-linux.zip`; then select **Install / Update ArcaneMP from uploaded ZIP** under **Server and Framework Updates**, save, and click **Status → Update**. AMP Generic Module does not document custom per-template action buttons; use its built-in Update action.
- Confirm the archive was uploaded into this instance's own File Manager path. The helper rejects paths outside the instance, symlinks, traversal paths, special members, duplicate files, incomplete runtime layouts, empty runtimes, and archives/extractions above 500 MiB.
- If you entered **Uploaded ArcaneMP ZIP SHA-256**, compare all 64 characters with the digest in the official announcement. The helper will not change files if it differs. If no official checksum/signature exists, the helper can validate archive structure and runtime architecture but cannot independently verify publisher authenticity.
- The official archive must contain `ArcaneMPServer`, `crashpad_handler`, and exactly one versioned `libnode.so.*` at ZIP root or under `server-linux/`.
- Make sure AMP's instance user can read the ZIP and write the instance root. Failed imports restore the prior runtime files from `backups/arcanemp-runtime/`; choose **Rollback ArcaneMP runtime** for an explicit prior-version rollback.

## Update action is refused or no version information appears

- Stop the ArcaneMP instance before installing or rolling back runtime/framework files. Starts and updates are serialized per AMP instance.
- For **Update Foundations**, keep Foundations enabled and first start the imported ArcaneMP runtime in vanilla mode so its local information API can identify the exact binary/API versions. The action refuses unsupported API/runtime combinations.
- Only releases with a checked-in complete resource catalog and digest are offered. A newly published upstream GitHub tag is not automatically treated as compatible.
- For an interrupted update, AMP start/update automatically attempts journal recovery. If the journal or backup is missing or unsafe, the helper stops without deleting files; preserve the instance and inspect `.arcanemp-update-journal.json` and the referenced `backups/` folder before manual recovery.
- The selector must be saved before clicking the built-in **Status → Update** action. Check AMP update output and the instance console for each step and error.
- If an operation reports a stale/malformed `.arcanemp-update.lock`, confirm the instance is stopped and no ArcaneMP/helper process is running before removing the stale lock as the instance owner. Never delete an active lock.

## Start exits before ArcaneMP starts

- `Refusing to run ArcaneMP as root`: configure AMP to launch this instance as its unprivileged instance account.
- `ArcaneMPServer is missing`: import the official Linux x86-64 ZIP using AMP Update.
- `error while loading shared libraries`: run `ldd ArcaneMPServer` as the instance account; install the missing Ubuntu package. Keep the archive's matching `libnode.so.*` beside the executable.
- `server.json` is malformed: validate it as JSON and restore a backup. The helper preserves unknown schema keys but requires a JSON object when the file exists.
- `Address already in use`: choose a free AMP `ServerPort`. The same numeric port is reserved for TCP and UDP; check `sudo ss -lntup` and AMP's allocation list.
- If AMP never reaches Ready, compare logs to the ready regex `Server successfully started`. Confirm the actual server version prints that line; this readiness match must be tested on the live server release.

## Server starts but clients cannot join

- Confirm both TCP and UDP are permitted for the allocated ArcaneMP port in UFW and the OVH Network Firewall, only if public access is intended.
- For private play, test from a connected tailnet device using the Tailscale address. Verify host route/bind configuration and `server.json` `host`.
- Check that client and server use compatible ArcaneMP versions/resources and that an optional server password is correct.
- Do not expose AMP's web panel, ADS/API, or TCP 3306 to solve a game connectivity problem.
- On hosts with Docker/Coolify, inspect published ports and Docker firewall chains; Docker can bypass ordinary UFW policy.

## Foundations reports a compatibility error

- Start once with Foundations disabled. AMP's live console must report the detected ArcaneMP `mod_version` and MafiaHub `framework_version`; they come from the local information API and are matched to the imported binary SHA/build markers.
- The current catalog supports only Foundations `v0.12.0`. Automatic selects that verified release; other tags are rejected until their complete manifest/API catalog has been reviewed.
- Run AMP Update while the host has HTTPS access to `api.github.com` and `raw.githubusercontent.com`; update-time validation reads the official matrix/release and verifies the pinned ZIP digest. Normal starts use the cached validation for that exact binary.
- The documented matrix says HogwartsMP scripting host 1.11+ and MafiaHub Framework 16.2.0+. ArcaneMP is the renamed product lineage, but only a live startup can prove all required host APIs.
- If embedded Node detection says no unambiguous Node.js 22+ candidate, or the API version does not match a binary marker, stop and re-import the official runtime ZIP. Do not bypass the version check.

## Foundations pack or resource dependency error

- Use a complete official Foundations v0.12.0 ZIP matching its pinned SHA-256 and the 30-resource catalog. Mixed, missing, unexpected, or unversioned official resources are rejected.
- Full mode enables the full pinned stack. In Custom mode, keep the core `hmp-mysql`, `hmp-lib`, and `hmp-core` resources enabled and satisfy the selected modules' direct/transitive dependencies.
- Check every declared `mafiahub.resourceDependencies` dependency, version, priority, script entrypoint and client `files` pattern. Missing scripts/client assets, cycles, invalid order and absent dependencies stop startup.
- Custom resource replacements require an instance-relative source directory and a manifest declaring the upstream exports and exact dependency versions. This validates the declared contract only; it cannot prove behavior. Inspect the complete error before proceeding.
- `hmp-*` is reserved for official Foundations resources. Move conflicting custom names to a non-`hmp-` name after checking the resource's own loader expectations.
- The helper validates the dependency graph; ArcaneMP itself controls runtime load order and resource readiness.

## Database connection or backup fails

- Verify the values in **Database Setup**. Confirm the database is running and reachable from the AMP host at the configured loopback/private host and port. Public IPs are rejected intentionally.
- To test credentials, choose **Validate database connection** in **Server and Framework Updates → Update operation**, save, and click **Status → Update**. The helper runs an authenticated `SELECT 1`; this does not create a database/schema or user. Check AMP's update output for the actionable failure reason.
- To create a manual safety copy, select **Back up database now** in the same update selector and run **Status → Update**. This explicit action still runs if the automatic pre-update backup checkbox is off. It requires `mysqldump`, free disk space and sufficient database read privileges; output is mode restricted under the instance's `backups/` folder.
- Check schema/user/password manually without placing the password in shell history or command arguments. A dedicated user needs privileges only on its instance database.
- Have the host administrator install `default-mysql-client` on Ubuntu for the `mysql` preflight and `mysqldump` backup commands. The game instance does not install/manage system services or provision schema/user grants.

- If an automatic backup fails, the framework code update/startup stops before resource replacement or new migrated code starts. Check free space and database privileges. Keep the backup folder private; SQL dumps contain player data.
- Each AMP instance should use a separate DB/schema and account. Never open 3306 publicly or publish it from Docker to all interfaces. AMP's official MariaDB service template is a separate service instance; it does not automatically create ArcaneMP's schema/user.
- With Foundations disabled, vanilla starts without DB checks or DB credentials by default. If a standalone custom resource needs the database, enable **Enable database for standalone custom resources** in **Database Setup**; the integration validates the private endpoint and passes `HMP_MYSQL_*` only while that explicit setting is on.
- If restoring after a forward-only framework migration, stop ArcaneMP and ask a database administrator to restore the matching SQL dump using an interactive database password prompt. Code rollback by itself does not reverse schema changes; do not import a dump into a running game server.

## Disable/re-enable or rollback issue

- Stop the instance before changing framework resources. Disabling parks active `hmp-*` directories in `foundations-disabled/`; it should not remove player data, database contents, custom resources, or config files.
- If re-enable reports both active and parked copies of a resource, stop and compare the copies before moving either. Do not delete the only copy. Disabled per-resource modules stay under `foundations-disabled/` outside loader discovery.
- Select **Rollback Foundations code** in **Server and Framework Updates**, save, and click **Status → Update**. Rollback restores code only. It does not reverse database migrations. Restore the matching pre-update SQL backup when schema rollback is required.
- Keep automatic updates off while using an older code version, select the matching version, then run AMP Update to record fresh compatibility validation.

## AMP console does not accept commands or stop gracefully

- The template uses readable/writable STDIO and sends `stop` as the AMP exit string. Confirm the upstream server still supports this command and that console output is not redirected by another wrapper.
- Use AMP's normal stop action, not `kill -9`; inspect the final output for the ArcaneMP shutdown confirmation.
- If the server process exits but AMP shows stale state, capture AMP's instance and ADS logs with secrets removed. This requires live AMP diagnosis; repository tests cannot exercise AMP's process supervisor.

## Existing Foundations instance is blocked after template refresh

- The new **Getting Started → Choose Framework** selector defaults to Vanilla on newly created instances. It does not silently disable or park an already configured Foundations pack.
- If the helper reports that Enable Foundations is on while the selector is not HMP Foundations, set the selector to **HMP Foundations**, save, and retry **Status → Update**. No resources, database, config or player data were changed by the refusal.
- To change to Academy, stop ArcaneMP, turn Enable Foundations off, choose Eternal Academy RP, review source authorization, and then install/validate. Never enable both framework toggles together.
- See [Getting Started](GETTING-STARTED.md) for the non-destructive migration procedure.

## Academy install, dependency or startup validation fails

- Check **Update operation → Validate Academy selection** output. It names missing inferred dependencies; enable all listed resources or disable the dependent module. Upstream manifests do not declare these edges, so they remain source-inspection inference.
- Ensure the server is stopped before install/update/rollback and that **Enable Foundations** is off. Academy and Foundations cannot both run in the active discovery path.
- Confirm **AcademyVersion** remains the pinned commit in the template catalog. Arbitrary current `main` code is not selected. No upstream release archive or `.fwpak` was available at the audit pin.
- The upstream has no LICENSE file. Installation is blocked unless the operator has independent permission. This control is not a license grant.
- `academy-management` is intentionally refused: its pinned source hard-codes `reiss1892` as an administrator, reads `/opt/arcanemp/academy-whitelist-api.secret`, and depends on missing whitelist modules. Do not manually enable it.
- The installer excludes upstream data directories, server player data, backups, hidden files and secret-like files. It preserves local resource data and JSON config during updates/rollback. First install excludes source data files, so source code that expects a repository-provided data default may need upstream clarification before production.
- A successful manifest/archive validation does not prove ArcaneMP 1.15.1 scripting API compatibility or client behavior. Capture the sanitized console error and test on a disposable instance/client. Do not expose API logs, tokens, database passwords or player data.





