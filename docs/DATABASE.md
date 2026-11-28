# Database and AMP MariaDB

Vanilla ArcaneMP does not need a database. HMP Foundations v0.12.0 requires MySQL 8.x or MariaDB 10.6+. Its resources create and migrate their tables at startup; the operator creates an empty schema and a dedicated schema-scoped user. See the [official Foundations database guide](https://github.com/arcane-mp/foundations/blob/v0.12.0/DATABASE.md).

## AMP database settings

All connection values are in **02 Database**. These existing AMP identifiers are unchanged: `DatabaseHost`, `DatabasePort`, `DatabaseName`, `DatabaseUsername`, `DatabasePassword`, `BackupDatabaseBeforeUpdates`, and `EnableDatabaseForCustomResources`. The `hmp-mysql` toggle remains in **Framework → Foundations** because it is a framework resource. It does not start a database server.

Select **Database — Validate Connection**, save, then run the instance **Status → Update**. The helper uses a MySQL client to make an authenticated `SELECT 1`. To make a protected SQL backup, select **Database — Back Up**. Before framework update/start migration, automatic backup is governed by the database checkbox. The backup uses `MYSQL_PWD` in the process environment, not command-line arguments, and writes mode-restricted SQL under the instance `backups/` directory. A failed requested backup blocks the associated update/start.

## Create a separate AMP MariaDB service

The official [AMPTemplates MariaDB Generic Module](https://github.com/CubeCoders/AMPTemplates/blob/main/mariadb.kvp) defines a MariaDB service with its own application directory and port mapping. Its current KVP sets `App.ApplicationIPBinding=0.0.0.0`, so do not assume the service is private by default.

1. In AMP ADS, fetch the official `CubeCoders/AMPTemplates:main` configuration repository if not already available.
2. Choose **Create Instance**, select the MariaDB template, and assign a unique instance name and TCP port (normally 3306, or a host-specific alternate).
3. Review the MariaDB instance's deployment/container configuration and address binding before starting. Restrict host firewall access to the ArcaneMP host or a private management/service network. Do not add a public UFW/OVH allow rule for 3306. Check that an AMP container's published port is not available on an unintended public interface.
4. Start MariaDB through AMP and complete its initial administrator setup in the MariaDB instance console. The upstream AMP template manages the MariaDB process; it does not provision this game's schema or least-privilege user.
5. Use the MariaDB console or a trusted database client over the private route to create the schema and account below. Substitute unique passwords locally; never commit them or paste them into public logs.
6. In ArcaneMP's **02 Database**, enter the database host address reachable from the ArcaneMP instance, port, schema, user and password. Save and run **Database — Validate Connection** with **Status → Update**.
7. Keep the framework mode set to Vanilla while validating the DB. Then select Foundations in **03 Framework → Install** and use **General — Apply Configuration**. Check the console for resource-driven schema initialization. The integration does not provision or migrate a database itself.

Example SQL from the upstream Foundation setup pattern:

```sql
CREATE DATABASE `hogwartsmp`
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'hogwartsmp'@'PRIVATE_ARCANEMP_HOST'
  IDENTIFIED BY 'REPLACE_WITH_A_LONG_RANDOM_PASSWORD';
GRANT ALL PRIVILEGES ON `hogwartsmp`.*
  TO 'hogwartsmp'@'PRIVATE_ARCANEMP_HOST';
```

Use the actual source IP seen by MariaDB for the user host. For the same host, upstream documents `localhost` (or `127.0.0.1` when `skip_name_resolve` requires it). For isolated containers, `127.0.0.1` refers to the container itself. Do not use `%` without a separately enforced private network boundary. Foundation schema migrations need privileges on that one schema; no global grant is needed.

## Network choices

- **Existing host service:** use the address reachable from the AMP instance. Host loopback only works if the process shares the host network namespace. Verify it from the instance context.
- **AMP MariaDB service in another container:** container loopback is not shared. Use an explicitly private reachable address and restrict the listening/published route to the ArcaneMP instance. A Tailscale host address only works if the MariaDB service is bound/reachable on that interface and container routing permits it.
- **Docker-hosted service:** use a private Docker network or a deliberately restricted host mapping. Publishing `127.0.0.1:3306:3306` on the host is private from host processes, but a separate container generally cannot reach that host loopback. Do not solve this by publishing to `0.0.0.0` without network/firewall restrictions.
- **Remote private service:** use a private subnet/Tailscale route plus host firewall allow-list and TLS settings appropriate to the database. The helper rejects public-address database endpoints.

If the MariaDB template's network isolation/bind controls are unclear for the installed AMP container mode, stop before starting it and confirm the actual host/container listener and firewall rules with `ss -lntp` and `docker ps` on a controlled host. This guide does not modify the user's firewall or provision AMP services.

## Backup and restore

Run **Database — Back Up** before a framework update. Code rollback does not reverse SQL schema migrations. To restore, stop ArcaneMP and import the matching SQL dump using an administrator-controlled MySQL client. Restore does not happen automatically because it can discard newer player state. Keep separate off-host backups for production data.

## Troubleshooting

- **Connection refused:** verify MariaDB is running, its port, listener address, and route from the ArcaneMP container/instance.
- **Access denied:** check the account's host component and password. MySQL accounts are `user@host` pairs.
- **Unknown database:** create the empty schema first; selecting the AMP name does not create it.
- **Permission error during migration:** verify schema-scoped DDL privileges per upstream instructions. Do not grant global administrator access.
- **Backup unavailable:** install/enable the host's `mysqldump` client through host administration, then retry. The game instance does not run privileged package installation.
- **Public exposure concern:** stop the DB instance, remove public UFW and OVH firewall allows, and check Docker port publishing and AMP `ApplicationIPBinding` before bringing it back.

