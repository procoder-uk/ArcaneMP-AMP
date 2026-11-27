# Controlled first deployment: OVH dedicated server

This guide prepares one ArcaneMP instance on the stated Ubuntu 24.04.5 host. It does not make any changes to the OVH server. Foundations stays disabled until the vanilla server has been checked.

## Network and host policy

- Keep AMP's web panel reachable through Tailscale only. Do not create a public OVH firewall or UFW rule for AMP's web port, ADS/API ports, SSH, or the database. Confirm actual listeners with `sudo ss -lntup` and the AMP configuration before changing firewall rules; do not assume a port from an example is the current panel listener.
- Keep the database bound to loopback. Never publish TCP 3306 through Docker, Coolify, UFW, an OVH Network Firewall, or a router.
- Public player access needs the ArcaneMP game port over **both UDP and TCP**. The template defaults to 27015 and AMP reserves a single `Both` port allocation. If players should join only over Tailscale, do not add public game-port rules.
- Docker-published ports can bypass ordinary UFW `INPUT` rules. Coolify may also own existing public listeners. Do not change Docker, Coolify, or global firewall policy as part of this deployment. If Docker is used for any game/database service later, review its published bindings and `DOCKER-USER` policy separately.
- Before any firewall work, verify you have a working SSH session and OVH KVM/IPMI or rescue access. Preserve existing SSH access and Tailscale connectivity. Do not enable or reset UFW blindly.
- The Ryzen 7 9700X and 64 GB RAM need no special template tuning. Keep the server as a native AMP instance, separate from the existing Coolify stack.

## 1. Add the template repository to AMP

1. Open AMP over the server's Tailscale address from a device on your tailnet.
2. In the AMP main instance, open **Configuration → Instance Deployment** and find the configuration/template repository list.
3. Add this repository identifier:

   ```text
   procoder-uk/ArcaneMP-AMP:main
   ```

4. Save it, then use AMP's refresh/reload action for available templates. If the list does not update, check the main instance log for repository fetch/manifest errors and confirm the host can reach GitHub over HTTPS.
5. The repository uses the current Generic Module files at the repository root: `arcanemp.kvp`, `arcanempconfig.json`, `arcanempmetaconfig.json`, `arcanempports.json`, and `arcanempupdates.json`. AMP should list **ArcaneMP - Hogwarts Legacy Multiplayer** under Create Instance. This listing has not been tested on the live AMP panel yet.

## 2. Create the first isolated instance

1. Choose **Create Instance** and select **ArcaneMP - Hogwarts Legacy Multiplayer**.
2. Give the instance a distinct name, for example `ArcaneMP-Vanilla-01`.
3. Assign an unused game port. Start with **27015** only after confirming it is unused in AMP and on the host. The AMP port definition reserves TCP and UDP for that same number.
4. Keep **Enable Foundations** off. Keep **Automatically install Foundations** and **Automatically update Foundations** off.
5. Leave the database settings empty/default. The vanilla path does not contact a database.
6. Create the instance and ensure its AMP instance account owns its files. The runtime helper refuses to start as root.

## 3. Upload and import the official Linux runtime

1. Obtain `server-linux.zip` from the official ArcaneMP distribution channel for Linux x86-64. Verify its published checksum/signature if ArcaneMP provides one. This GitHub repository does not redistribute server binaries.
2. In this instance's AMP file manager (or SFTP as the instance owner), create an `uploads` folder below the instance root and upload the archive as `uploads/server-linux.zip`.
3. In the instance **Configuration → Installation** settings, set **Manual ArcaneMP Linux archive path** to:

   ```text
   uploads/server-linux.zip
   ```

   Relative paths are resolved inside this instance, and paths outside the instance are rejected.
4. Run **Update** for the instance. Review the Update output. A successful import reports the validated runtime files: `ArcaneMPServer`, `crashpad_handler`, and one matching `libnode.so.*` library. It imports into the instance root and is idempotent for the same archive.
5. Clear **Manual ArcaneMP Linux archive path** after a successful import, then remove the uploaded ZIP through AMP if you no longer need it. Keep a separately verified archival copy outside the running instance if you need it for later recovery.
6. If startup reports a missing shared library, inspect the runtime with `ldd ArcaneMPServer` as the instance owner. Install only the missing Ubuntu 24.04 runtime packages identified by `ldd`; do not copy libraries from unrelated hosts. The matching `libnode.so.*` must remain beside `ArcaneMPServer`.

## 4. Configure and start vanilla mode

1. Under **Server**, set **Maximum players**, **Server bind host**, and optionally **Join password**. Keep the masterlist **Server token** empty for an unlisted/private test server; AMP stores these values as instance settings, so restrict AMP access.
2. `server.json` is created from the default file only if absent. ArcaneMP is authoritative for its complete schema. The helper changes only the AMP allocated `port` field and preserves other keys.
3. Review `server.json` in the AMP file manager before startup. Keep `host` at `0.0.0.0` only if the machine should accept connections on all interfaces. If you choose a private bind address, it must be an address configured on the host.
4. Start the instance. Wait for the AMP ready state and the ArcaneMP `Server successfully started` output. The adapter launches the binary in its instance root so the server reads that instance's `server.json` and sibling library.
5. Open the AMP console and send `help`, then `status`. Use `stop` to test a graceful stop, then start again. AMP provides restart scheduling, monitoring, and recovery settings at the instance level.

## 5. Test player connectivity

For public player access, allow only the chosen game port in the OVH Network Firewall (if enabled) and UFW, for both UDP and TCP. Example for the default port after reviewing your existing firewall policy:

```sh
sudo ufw status verbose
sudo ufw allow 27015/udp
sudo ufw allow 27015/tcp
```

Do not run `ufw enable`, `ufw reset`, or broad `allow` rules as part of these example commands. If UFW is inactive, follow your established host firewall procedure after confirming SSH/Tailscale continuity. Do not add port 8080, database port 3306, or broad AMP/ADS ranges. If testing only from a tailnet device, use the Tailscale address and keep the game port private.

Join with a Hogwarts Legacy client that has the matching ArcaneMP client/mod version, using the host's public address only when public access is intended, or its Tailscale address for private testing. Use the port displayed by AMP. Confirm both the server log and the client's connection result. A listening socket alone does not confirm end-to-end game connectivity.

## 6. Add a private database for Foundations

Do this only after vanilla startup and connectivity work. Foundations supports MySQL 8.x or MariaDB 10.6+ according to its installation/database docs. Use a separate database and account for each ArcaneMP instance.

1. Install a native database service on Ubuntu, or use an existing private database reachable only over loopback/private networking. Do not publish a Docker database port to `0.0.0.0`.
2. For a local MariaDB setup, first inspect the existing Docker/Coolify and database configuration. If no existing DB service owns the need, a native service can be installed with:

   ```sh
   sudo apt update
   sudo apt install mariadb-server mariadb-client
   sudo ss -lntp | grep ':3306'
   ```

   Confirm the listener is `127.0.0.1:3306` (and optionally `[::1]:3306`), not a public address. Review `/etc/mysql/mariadb.conf.d/50-server.cnf` before making any bind change. Do not expose 3306 through UFW or OVH.
3. Create a dedicated empty schema and least-privilege login. In the local MariaDB shell (`sudo mariadb`), substitute a strong unique password in your terminal; never paste it into Git, this guide, or a public issue:

   ```sql
   CREATE DATABASE hogwartsmp CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
   CREATE USER 'hogwartsmp'@'127.0.0.1' IDENTIFIED BY 'REPLACE_WITH_A_UNIQUE_SECRET';
   GRANT ALL PRIVILEGES ON hogwartsmp.* TO 'hogwartsmp'@'127.0.0.1';
   FLUSH PRIVILEGES;
   ```

   If the database client connects using `localhost`/socket, create a matching localhost account too, or use the template's `127.0.0.1` TCP settings consistently. Do not use the database root account for the game.
4. Install `mysql-client` if it is not already present so the adapter can perform an authenticated `SELECT 1` and optional `mysqldump` backup:

   ```sh
   sudo apt install default-mysql-client
   ```

5. In AMP **Framework Settings**, enter hostname `127.0.0.1`, port `3306`, database `hogwartsmp`, username `hogwartsmp`, and the generated secret in **Database password**. Credentials are passed to the instance process environment; protect access to AMP settings and the AMP instance account.

## 7. Enable Foundations in a controlled update

1. Confirm the exact ArcaneMP host scripting version from the runtime release and set **ArcaneMP host scripting version** accordingly. The initial default is only a convenience; verify it against the uploaded build.
2. Review the official Foundations [compatibility matrix](https://github.com/arcane-mp/foundations/blob/main/COMPATIBILITY.md), [installation guide](https://github.com/arcane-mp/foundations/blob/main/INSTALL.md), and [database guide](https://github.com/arcane-mp/foundations/blob/main/DATABASE.md). The helper checks the selected release tag against its official compatibility matrix.
3. Set **Foundations version** to an exact stable release tag such as `v0.12.0`. Avoid `latest`.
4. Keep **Back up database before updates** enabled. Ensure enough disk space and `mysqldump` is installed. This backs up before a code update; it does not make forward database migrations automatically reversible.
5. Enable **Enable Foundations** and **Automatically install Foundations**, then run **Update**. The helper validates the official release, pack contents, resource versions/dependencies, database connection, and creates a database/config backup before replacing an existing managed pack.
6. After Update reports success, start the instance. Inspect each `hmp-*` resource's startup output and verify gameplay/framework functionality on a private test account before admitting players.
7. For later upgrades, retain a database backup, choose the exact target release, enable **Automatically update Foundations**, and run AMP Update with the server stopped. Check migration notes and available disk space first.

## 8. Disable Foundations without deleting data

1. Stop the instance and take an external backup of the AMP instance directory and database.
2. Turn **Enable Foundations** off. Run AMP **Update**. The helper moves every active `hmp-*` resource into `foundations-disabled/`, including a manually installed partial pack. It does not remove the resources, database, player data, custom resources, or configuration.
3. Start in vanilla mode and confirm no database preflight is attempted. To re-enable, turn **Enable Foundations** on and run Update; parked resources are restored. If the pack was manually installed and not adapter-managed, automatic install/update settings determine whether a release is installed.

## 9. Restart schedule and multiple instances

- Configure restart schedule, retry/recovery policy, CPU/RAM graphs, and console actions in AMP's own instance scheduling/monitoring pages.
- Create a distinct AMP instance for each server. AMP allocates each instance's port; do not reuse a port. Use separate local data directories (AMP already does this) and separate database/schema/user credentials for each Foundations server.
- If running two public servers, open only each selected game port over TCP and UDP. Keep AMP, ADS/API, and database administration private to the tailnet.

## 10. Rollback

Foundations updates retain prior resource code under the instance's `backups/` folder and keep a small list in `.arcanemp-amp-state.json`. With the instance stopped and **Automatically update Foundations** disabled, run this from the instance root as the AMP instance owner:

```sh
python3 amp_arcanemp.py rollback --root .
```

Then select the matching Foundations version in AMP, run AMP **Update** to re-check the compatibility matrix, and start only after the check succeeds. Code rollback cannot reverse forward-only database migrations. Restore the SQL backup taken at the same upgrade point if the database schema also needs rollback. Keep external backups before production changes.

## First deployment acceptance checklist

- [ ] AMP panel reachable only through the intended private administration path.
- [ ] Template appears from `procoder-uk/ArcaneMP-AMP:main`.
- [ ] Manual ZIP import reports expected files and no extraction error.
- [ ] Server starts vanilla with Foundations off and no DB configured.
- [ ] Console `help`, `status`, and graceful `stop` work.
- [ ] AMP restart, monitoring, scheduled restart, and crash recovery policy behave as expected.
- [ ] One private client joins successfully over the selected route.
- [ ] If enabling Foundations: private database, compatibility, backup, pack validation, and resource start all pass.
- [ ] Disable/re-enable cycle preserves database, player data, configuration, and custom resource sentinel files.
- [ ] A second instance uses a distinct port and isolated data/database.

Passing the repository's unit tests does not substitute for this live AMP acceptance run.
