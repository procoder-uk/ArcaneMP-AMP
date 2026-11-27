# Troubleshooting

Use the AMP instance console and Update output first. Do not paste server tokens, database passwords, or unredacted `server.json` into public reports.

## ArcaneMP is missing after Create Instance or Update

- Confirm the Configuration Repository is exactly `procoder-uk/ArcaneMP-AMP:main`, saved, and refreshed in AMP's main instance.
- Check the main instance log for manifest fetch errors. The repository needs root-level `manifest.json` and matching lower-case KVP/config/port/update files.
- Confirm AMP is version 2.8.0.10 or newer and that the Create Instance host is Linux x86-64.

## AMP cannot save `amp_arcanemp.py` during Update

- AMP's Generic Module `FetchURL` source saves a URL download to the application `RootDir` by default. `UpdateSourceTarget` is a **directory** override, not a full output filename; AMP derives and appends the filename from the URL. A target such as `{{$FullBaseDir}}/amp_arcanemp.py` therefore produces a nested path ending in `amp_arcanemp.py/amp_arcanemp.py`, and an unsupported/incorrectly composed path may leave the template token literal.
- AMP's official Generic Module documentation describes `UpdateSourceTarget` as a destination directory. Although current CubeCoders templates often use `{{$FullBaseDir}}` there, this deployment showed that AMP 2.8.0.10 did not expand that variable for FetchURL: it created a literal `{{$FullBaseDir}}` directory below the instance root. This template now explicitly targets `GenericApplication` for `amp_arcanemp.py`, `server.json`, and `foundations-resources.json`; AMP appends each URL's basename. `server.json` keeps `OverwriteExistingFiles` disabled so operator settings are preserved.
- In the AMP main instance, use **Configuration → Instance Deployment → Configuration Repositories → Fetch Latest** for `procoder-uk/ArcaneMP-AMP:main`. Existing instances may retain a copied older manifest; inspect the failed instance's update sources and ensure all three FetchURL stages have `UpdateSourceTarget` exactly `GenericApplication` (no braces, variable token, or filename) and no `UpdateSourceArgs`.
- Once the failed instance is using the refreshed update sources, set the uploaded official Linux ZIP path, select **Install / Update ArcaneMP from uploaded ZIP**, save, and click **Status → Update**. If `server.json` already exists, its settings are retained. Any files already created under a literal `{{$FullBaseDir}}` folder are not used by the corrected workflow; leave them in place until the instance has been backed up and the corrected update succeeds, then remove them manually if desired.

### ArcaneMP path layout

The Generic Module template and helper use these instance-scoped paths consistently:

| Purpose | Configured location |
| --- | --- |
| AMP application root and process working directory | AMP-resolved `{{$FullBaseDir}}` (the instance's `GenericApplication` directory) |
| Runtime executable | `<application root>/ArcaneMPServer` |
| Launch helper and `server.json` | `<application root>/amp_arcanemp.py` and `<application root>/server.json` |
| FetchURL destination | `UpdateSourceTarget: GenericApplication`, relative to the AMP instance directory; AMP appends the URL basename |
| Helper resource catalog | `<application root>/foundations-resources.json` |
| Active and parked resources | `<application root>/resources/` and `<application root>/foundations-disabled/` |
| Runtime/framework backups | `<application root>/backups/` |
| Uploaded Linux ZIP | Instance-relative path from **Uploaded ArcaneMP Linux ZIP path**, such as `uploads/server-linux.zip` |

The executable update task uses `/usr/bin/python3` with the script and `--root` supplied as `{{$FullBaseDir}}` arguments; this is a different AMP field from `UpdateSourceTarget`, and AMP's update executable arguments did resolve that variable in the first live test. `App.RootDir` and `App.WorkingDir` remain `{{$FullBaseDir}}`; there is no separate `App.BaseDirectory` setting in this template. The helper resolves imported ZIPs under its explicit `--root` and rejects paths escaping that root. Do not “fix” one path by adding an absolute host path or by putting a filename in `UpdateSourceTarget`.

## Update cannot find/import `server-linux.zip`

- In **Configuration → Server & Framework Updates**, set **Uploaded ArcaneMP Linux ZIP path** to an instance-relative path such as `uploads/server-linux.zip`, select **Install / Update ArcaneMP from uploaded ZIP**, save, then click **Status → Update**. AMP Generic Module does not document custom per-template action buttons; use its built-in Update action.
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

- Confirm the database is running and reachable from the AMP host at the configured loopback/private host and port. Public IPs are rejected intentionally.
- Check schema/user/password manually without placing the password in shell history or command arguments. A dedicated user needs privileges only on its instance database.
- Install `default-mysql-client` on Ubuntu for the `mysql` preflight and `mysqldump` backup commands.
- If backup fails, the code update stops before replacing resources. Check free space and database privileges. Keep the backup folder private; SQL dumps contain player data.
- Each AMP instance should use a separate DB/schema and account. Never open 3306 publicly or publish it from Docker to all interfaces.

## Disable/re-enable or rollback issue

- Stop the instance before changing framework resources. Disabling parks active `hmp-*` directories in `foundations-disabled/`; it should not remove player data, database contents, custom resources, or config files.
- If re-enable reports both active and parked copies of a resource, stop and compare the copies before moving either. Do not delete the only copy. Disabled per-resource modules stay under `foundations-disabled/` outside loader discovery.
- Select **Rollback Foundations code** in **Server & Framework Updates**, save, and click **Status → Update**. Rollback restores code only. It does not reverse database migrations. Restore the matching pre-update SQL backup when schema rollback is required.
- Keep automatic updates off while using an older code version, select the matching version, then run AMP Update to record fresh compatibility validation.

## AMP console does not accept commands or stop gracefully

- The template uses readable/writable STDIO and sends `stop` as the AMP exit string. Confirm the upstream server still supports this command and that console output is not redirected by another wrapper.
- Use AMP's normal stop action, not `kill -9`; inspect the final output for the ArcaneMP shutdown confirmation.
- If the server process exits but AMP shows stale state, capture AMP's instance and ADS logs with secrets removed. This requires live AMP diagnosis; repository tests cannot exercise AMP's process supervisor.

