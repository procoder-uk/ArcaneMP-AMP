# Troubleshooting

Use the AMP instance console and Update output first. Do not paste server tokens, database passwords, or unredacted `server.json` into public reports.

## ArcaneMP is missing after Create Instance or Update

- Confirm the Configuration Repository is exactly `procoder-uk/ArcaneMP-AMP:main`, saved, and refreshed in AMP's main instance.
- Check the main instance log for manifest fetch errors. The repository needs root-level `manifest.json` and matching lower-case KVP/config/port/update files.
- Confirm AMP is version 2.8.0.10 or newer and that the Create Instance host is Linux x86-64.

## Update cannot find/import `server-linux.zip`

- The path is relative to the instance root unless absolute. Use `uploads/server-linux.zip` and verify the file is in this instance's `uploads` directory.
- The helper rejects archive paths outside the instance, symlinks, traversal paths, special members, duplicate files, incomplete runtime layouts, empty runtimes, and archives/extractions above 500 MiB.
- The official archive must contain `ArcaneMPServer`, `crashpad_handler`, and exactly one versioned `libnode.so.*` at ZIP root or under `server-linux/`.
- Make sure AMP's instance user can read the ZIP and write the instance root. Run Update again after a failed transfer; failed imports restore the prior runtime files.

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

- Set **ArcaneMP host scripting version** to the exact runtime version, not a client version or guessed latest version.
- Set **Foundations version** to an exact stable tag such as `v0.12.0`. `latest`, prereleases, and releases without the expected official asset are rejected.
- Run AMP Update while the host has HTTPS access to `api.github.com` and `raw.githubusercontent.com`; this checks the upstream compatibility matrix and release asset.
- Upgrade ArcaneMP/Foundations only as a compatible pair. A mismatch blocks launch until AMP Update validates the pair.

## Foundations pack or resource dependency error

- Use a complete official Foundations ZIP matching the selected tag; mixed, missing, or unversioned `hmp-*` resources are rejected.
- Custom resources belong directly under `resources/`, with a directory name matching `package.json` `name`.
- Every declared `mafiahub.resourceDependencies` dependency must exist and satisfy any requested version. Missing scripts and dependency cycles/order conflicts stop startup.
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
- If re-enable reports both active and parked copies of a resource, stop and compare the two copies before moving either. Do not delete the only copy.
- Rollback restores code only. It does not reverse database migrations. Restore the matching pre-update SQL backup when schema rollback is required.
- Keep automatic updates off while using an older code version, select the matching version, then run AMP Update to record fresh compatibility validation.

## AMP console does not accept commands or stop gracefully

- The template uses readable/writable STDIO and sends `stop` as the AMP exit string. Confirm the upstream server still supports this command and that console output is not redirected by another wrapper.
- Use AMP's normal stop action, not `kill -9`; inspect the final output for the ArcaneMP shutdown confirmation.
- If the server process exits but AMP shows stale state, capture AMP's instance and ADS logs with secrets removed. This requires live AMP diagnosis; repository tests cannot exercise AMP's process supervisor.
