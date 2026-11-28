# Controlled first deployment: OVH dedicated server

This guide prepares one **Hogwarts Legacy MP** AMP instance, powered by ArcaneMP, on the stated Ubuntu 24.04.5 host. It does not make any changes to the OVH server. Foundations stays disabled until the vanilla server has been checked.

For the in-panel upload, identity, framework selector, static launch checklist and Foundation-to-selector migration steps, see [Getting Started](GETTING-STARTED.md). For the separate Academy source/security review and test boundary, see [Eternal Academy RP](ETERNAL-ACADEMY-RP.md).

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
5. The repository uses the current Generic Module files at the repository root: `arcanemp.kvp`, `arcanempconfig.json`, `arcanempmetaconfig.json`, `arcanempports.json`, and `arcanempupdates.json`. The manifest's user-facing name is **Hogwarts Legacy MP**. Verify the listing in AMP's Create Instance menu after refreshing templates.

## 2. Create the first isolated instance

1. Choose **Create Instance** and select **Hogwarts Legacy MP**.
2. Give the new instance a distinct name, for example `HogwartsLegacyMP-Vanilla-01`.
3. Assign an unused game port. Start with **27015** only after confirming it is unused in AMP and on the host. The AMP port definition reserves TCP and UDP for that same number.
4. In **03 Framework → General**, leave **Vanilla** selected. Keep **Enable Foundations** and **Enable Eternal Academy RP** off. Keep the Foundations automatic install/update controls off.
5. Leave the database settings empty/default. The vanilla path does not contact a database.
6. Create the instance and ensure its AMP instance account owns its files. The runtime helper refuses to start as root.

## 3. Upload and import the official Linux runtime

1. Open [arcane.mp](https://arcane.mp/), follow its official Discord link, join the server and download the compatible release ZIP from its Releases channel. Verify a published checksum/signature if ArcaneMP provides one. This GitHub repository does not redistribute server binaries.
2. Confirm Ubuntu has the runtime libraries listed in ArcaneMP's official guide:

   ```sh
   sudo apt update
   sudo apt install ca-certificates libcurl4t64 libssh2-1 libssl3t64 libstdc++6 zlib1g unzip
   ```

   The current official guide mentions `libnode.so.141`; the supplied 1.15.1 archive contains its matching `libnode.so.147`. Keep the included library beside the executable. Do not rename or replace it.
3. Run AMP **Status → Update** once to automatically prepare instance directories. Open the new instance's **File Manager** and upload either a prepared Linux `server-linux.zip` or the complete release ZIP under `GenericApplication/uploads/`.
4. In **01 Getting Started**, set **Uploaded ArcaneMP Linux ZIP path** to:

   ```text
   uploads/server-linux.zip
   ```

   This is the new-instance default; existing instance values are preserved. Relative paths are resolved inside the instance, and paths outside the instance are rejected. The complete ZIP can be used directly. If an official announcement publishes a SHA-256 digest, copy it into **Uploaded ArcaneMP ZIP SHA-256**. A mismatch refuses the import. If no official digest or signature is published, the helper reports that archive authenticity could not be independently verified.
5. In **01 Getting Started**, choose **Install / Update ArcaneMP from uploaded ZIP** and save the configuration.
6. Open **Status** and click AMP's built-in **Update** action. Read the update output. The helper validates the archive before changing files, checks the Linux x86-64 executable/library headers, saves the current executable and supporting libraries under `backups/arcanemp-runtime/`, then installs only the known runtime files. A successful import reports detected build and Node.js information. Repeating the same import validates and leaves the installed files unchanged.
7. After success, clear the ZIP path and checksum, and remove the uploaded ZIP through AMP if you no longer need it. Keep a separately verified archival copy outside the instance if you need to import it again.
8. If startup reports a missing shared library, inspect the runtime with `ldd ArcaneMPServer` as the instance owner. Install only the missing Ubuntu 24.04 runtime packages identified by `ldd`; do not copy libraries from unrelated hosts. The matching `libnode.so.*` must remain beside `ArcaneMPServer`.

To inspect current runtime and compatible framework versions later, set **Update operation** to **Check versions and compatibility**, save, and click **Status → Update**. The results appear in the update/console output. There is no dedicated template action button or dynamically refreshed version field in the documented AMP Generic Module interface.

## 4. Configure and start vanilla mode

1. In **01 Getting Started**, set **Server bind address**, **Maximum players**, and optionally **Join password**. Keep **MafiaHub Masterlist / Server Push Key** blank for an unlisted test server; restrict AMP administration.
2. `server.json` is created from the default file only if absent. ArcaneMP is authoritative for its complete schema. The helper changes only the AMP allocated `port` field and preserves other keys.
3. Review `server.json` in the AMP file manager before startup. Keep `host` at `0.0.0.0` only if the machine should accept connections on all interfaces. If you choose a private bind address, it must be an address configured on the host.
4. Start the instance. Wait for the AMP ready state and the ArcaneMP `Server successfully started` output. The adapter launches the native server in its instance root, keeps its console attached, and queries the local game-port information API to record ArcaneMP and MafiaHub Framework versions for this exact binary.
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

1. Prefer an existing private database or a separately administered MariaDB/MySQL container, using the existing Docker/Coolify management setup where appropriate. The ArcaneMP Generic Module does not provision schemas/users or administer the database; AMP can run a separate MariaDB service instance via its service template. Do not start a database service from an unprivileged ArcaneMP instance.
2. If a Docker-managed database is used, confirm its private route from the AMP game instance. Host loopback may not be reachable from another container. Do not bind/publish publicly or add 3306 to UFW, OVH firewall, Tailscale Serve or a public reverse proxy. See [the database networking guide](DATABASE.md) for isolated AMP instances, containers and private routes.
3. Have the database administrator create a dedicated empty schema and least-privilege login for this ArcaneMP instance. For a local administrator-managed MariaDB service, the statements resemble:

   ```sql
   CREATE DATABASE hogwartsmp CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
   CREATE USER 'hogwartsmp'@'127.0.0.1' IDENTIFIED BY 'REPLACE_WITH_A_UNIQUE_SECRET';
   GRANT ALL PRIVILEGES ON hogwartsmp.* TO 'hogwartsmp'@'127.0.0.1';
   FLUSH PRIVILEGES;
   ```

   Replace the example secret interactively/securely; never place a real password in this guide, shell history, AMP logs, or source control. Create the account host scope to match the configured TCP endpoint. Do not use the database root account for ArcaneMP.
4. The AMP host needs the distribution `mysql` and `mysqldump` client tools for connectivity validation and backups. Have the host administrator install `default-mysql-client` if absent:

   ```sh
   sudo apt install default-mysql-client
   ```

5. In AMP **02 Database**, enter the endpoint, schema, username and password. Select **Validate database connection** in the **Runtime and resource maintenance operation** field in **01 Getting Started**, save, and use **Status → Update**. This authenticates and runs `SELECT 1`; it does not create the service, schema, user or grants. Foundations remains disabled until explicitly enabled. With it disabled, credentials are not passed to vanilla/custom resources unless **Enable database for standalone custom resources** is deliberately enabled.

## 7. Enable Foundations in a controlled update

1. Confirm the vanilla start logged the detected ArcaneMP version and MafiaHub Framework version. The helper obtains both from ArcaneMP's local information API and checks the result against the imported executable; there is no manual server-version field.
2. Review the official Foundations [v0.12.0 compatibility matrix](https://github.com/arcane-mp/foundations/blob/v0.12.0/COMPATIBILITY.md), [installation guide](https://github.com/arcane-mp/foundations/blob/v0.12.0/INSTALL.md), and [database guide](https://github.com/arcane-mp/foundations/blob/v0.12.0/DATABASE.md). The adapter only selects a release with a pinned resource catalog; currently that is v0.12.0.
3. Leave **Foundations release** on **Automatic** (it currently resolves to the verified v0.12.0 catalog), or explicitly select v0.12.0. The automatic selector does not guess future releases.
4. Select **Full** for all 30 official core resources or **Custom** to select core modules individually. In Custom mode the `hmp-mysql`, `hmp-lib`, and `hmp-core` base resources are mandatory; AMP Update reports missing dependencies and cycles before startup. **03 Framework → Foundations** exposes `hmp-gauntlet` and `hmp-quidditch` toggles, both off by default. They may be enabled in Full or Custom mode, are fetched as the official matching-version archive, and are checked against the complete dependency graph. See [the resource catalog and replacement guide](FOUNDATIONS-COMPATIBILITY.md).
5. Keep **Back up database before updates** enabled in **02 Database**. Ensure enough disk space and `mysqldump` is installed. The helper takes the SQL/config backup at the next server start after code replacement and before launching code that could migrate data; a backup failure prevents server startup. Use **Back up database now** under **Runtime and resource maintenance operation** in **01 Getting Started** for a manual pre-migration backup. Schema migrations are performed by framework resources, are forward-only, and are not initiated or reversed by this AMP integration; retain a matching SQL backup.
6. Enable **Enable Foundations** and, when the pack is absent, **Automatically install Foundations**. For first install or a normal reconciliation, leave **Update operation** at **Validate / reconcile settings**; save and click **Status → Update**. Verify the output reports the pinned archive digest, resource validation and DB status. Start with the instance stopped during code replacement.
7. On start, inspect each selected `hmp-*` resource's startup output and test gameplay/UI from a private Windows client. Do not treat the upstream compatibility matrix or helper tests as proof of live API/client compatibility.
8. For a deliberate upgrade, set **Update operation** to **Update Foundations**, save, then click **Status → Update**. The code checks the installed ArcaneMP runtime and only accepts the release with a checked-in manifest catalog and digest; at present that is v0.12.0. A newer upstream tag is refused until this repository has a reviewed catalog and digest. Keep the full pack pinned together; do not mix official versions or update individual upstream resources separately.

## 8. Disable Foundations without deleting data

1. Stop the instance and take an external backup of the AMP instance directory and database.
2. Turn **Enable Foundations** off, set **Update operation** to **Validate / reconcile settings**, save, then click **Status → Update**. The helper moves every active `hmp-*` resource into `foundations-disabled/`, including a manually installed partial pack. It does not remove the resources, database, player data, custom resources, or configuration.
3. Start in vanilla mode and confirm no database preflight is attempted when **Enable database for standalone custom resources** is also off. In that default state, database credentials are stripped from the ArcaneMP child environment. To re-enable Foundations, restore the prior Full/Custom selection and turn **Enable Foundations** on; the selected parked resources are restored. No DB, player data, resource config or custom source is deleted.

## 9. Restart schedule and multiple instances

- Configure restart schedule, retry/recovery policy, CPU/RAM graphs, and console actions in AMP's own instance scheduling/monitoring pages.
- Create a distinct AMP instance for each server. AMP allocates each instance's port; do not reuse a port. Use separate local data directories (AMP already does this) and separate database/schema/user credentials for each Foundations server.
- If running two public servers, open only each selected game port over TCP and UDP. Keep AMP, ADS/API, and database administration private to the tailnet.

## 10. Rollback

Foundations updates retain prior resource code under the instance's `backups/` folder and keep a bounded history in `.arcanemp-amp-state.json`. With the instance stopped, select **Rollback Foundations code** in **Configuration → 01 Getting Started**, save, then click **Status → Update**. The helper restores the previous code while preserving current resource selection and custom replacements. Code rollback cannot reverse forward-only database migrations. Restore the SQL backup taken at the same upgrade point if the database schema also needs rollback. Keep external backups before production changes.

To roll back the ArcaneMP executable and supporting libraries, first disable Foundations, choose **Rollback ArcaneMP runtime**, save, and click **Status → Update**. Start vanilla once afterward so the helper detects the restored runtime before Foundations is enabled again.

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




