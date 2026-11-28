# Installation guide

This guide installs the ArcaneMP template into an existing AMP 2.8.0.10 Proteus deployment. It does not install or modify AMP itself, and it does not download proprietary ArcaneMP server files.

## Add the custom configuration repository

1. Sign in to AMP through a private administration path such as Tailscale.
2. Open **Configuration** (the AMP application configuration page) and find **Configuration Repositories**.
3. Add `procoder-uk/ArcaneMP-AMP:main`, then save.
4. Use **Fetch/Refresh** for that repository and wait for the fetch to finish.
5. Open **Instances → Create Instance**. The template should be listed as **ArcaneMP - Hogwarts Legacy Multiplayer**. If it does not appear, inspect AMP's repository fetch logs and confirm that the manifest contains no validation errors.

## Create an instance

1. Choose the ArcaneMP template and give the instance a unique name.
2. Assign an unused game port. ArcaneMP uses the configured port for both UDP gameplay and TCP information/resource downloads; AMP reserves both protocols.
3. Keep **Enable Foundations** off. Vanilla operation does not require a database.
4. Create the instance and let AMP finish deployment. Run it under the normal non-root AMP instance account.

## Import the official Linux runtime

1. Download `server-linux.zip` from the official ArcaneMP Discord release announcement. Do not use third-party mirrors.
2. Open the instance's **File Manager**, create an `uploads` directory under the ArcaneMP application root (`GenericApplication/`), and upload the ZIP there.
3. In **Getting Started → Install Server**, set **Uploaded ArcaneMP Linux ZIP path** to `uploads/server-linux.zip`. Optionally set its SHA-256 if the official announcement publishes one.
4. Set **Update operation** to **Install / Update ArcaneMP from uploaded ZIP**, save, then select **Status → Update**.
5. Review the instance console. On success, select **Validate / reconcile settings** and run **Status → Update** again. Do not start the server if the helper reports a failed import.

The archive must have the expected Linux runtime layout and required ELF x86-64 executables/library. The helper rejects unsafe paths, symlinks, special files, duplicates, unexpected files and invalid architecture. Existing runtime files are retained for rollback. The uploaded archive is not executed.

## Configure and start vanilla mode

1. Under **Getting Started → Server Identity**, set the bind host, player limit and join password. Under **Getting Started → MafiaHub Listing**, set the optional server push key; leave it empty for an unlisted server.
2. **Apply AMP identity settings to server.json** is enabled by default for compatibility with AMP-managed identity settings. It preserves the distinct `package-secret` and unrelated keys. Turn it off only if you intend to edit those values directly in `server.json`.
3. Confirm the AMP-assigned port is the same as the port stored in `server.json`.
4. In **Getting Started → Choose Framework**, keep **Vanilla** selected; keep **Enable Foundations** and **Enable Eternal Academy RP** off. Choose **Validate / reconcile settings** and click **Status → Update**.
5. Start the instance. Review live console output for successful startup and runtime errors.
6. Test from a private client first. For external player access, allow only the game UDP port and the matching TCP port in the host firewall and OVH network firewall if used. Do not expose AMP management, databases or administrative APIs publicly.

## Configure Foundations

See [Foundations compatibility](FOUNDATIONS-COMPATIBILITY.md) before enabling it. ArcaneMP 1.15.1 and Foundations v0.12.0 are not an explicitly paired row in upstream's matrix, so compatibility remains an inference until a live test passes.

1. In **Getting Started → Choose Framework**, select **HMP Foundations** before enabling the framework. On an existing instance where Enable Foundations is already on, do this before the first template-refresh update; the helper fails without changing resources if the selector says Vanilla.
2. Start vanilla once so the helper can detect the actual ArcaneMP runtime version from the local information API.
2. Have the host administrator provide a MySQL 8.x or MariaDB 10.6+ service on loopback or a private network. Prefer an existing service or separately managed private database container; this game instance is unprivileged and does not install/manage system services. AMP does not create the database, schema, or user. Install `mysql-client` on the AMP host for the adapter's authenticated validation and `mysqldump` backup tools. Bind the database privately and create an empty per-instance database and least-privilege user.
3. In **Database Setup**, enter the private host, port, database, username and password. Do not publish the password in logs or source control. Select **Validate database connection** from **Server and Framework Updates → Update operation**, save, and run AMP **Status → Update** to test authenticated connectivity. This check does not create or modify database objects.
4. Choose **Full** or **Custom** under **Foundations → General Settings**. Full mode selects the pinned official pack. Custom mode exposes the individual resource controls under the ordered resource tabs; dependency errors must be resolved rather than bypassed.
5. Enable Foundations, keep the release set to **Automatic** unless deliberately pinning the verified catalog, and choose **Install / Update Foundations** or **Validate / reconcile settings** under **Server and Framework Updates**.
6. Save and run AMP **Status → Update**. Review helper output for runtime, resource-graph and database checks before starting. The **Back up database now** update operation creates a manual private SQL/config backup; automatic backups before Foundations updates remain controlled by the checkbox in **Database Setup**.
7. Start the server and verify the database-backed resources and client assets with a test client before exposing the game service.

Turning Foundations off and running **Status → Update** parks its resources outside active discovery. It does not delete code, custom replacements, resource configuration, player data or database tables. Keep database backups independently; framework migrations may be forward-only.

## Apply the consolidated settings page to an existing instance

The template now uses one **Foundations** sidebar category with ordered subcategory tabs. Every setting keeps its existing `FieldName`, default and runtime mapping; this UI change does not require recreating the instance or reinstalling ArcaneMP.

1. Stop the instance and create an AMP backup. Verify the backup contains the instance configuration and data; retain a separate copy of the uploaded server ZIP and custom resource sources.
2. In ADS **Configuration → Instance Deployment → Configuration Repositories**, fetch the latest `procoder-uk/ArcaneMP-AMP:main` revision.
3. Open the existing ArcaneMP instance and use AMP's **Refresh Configuration** action. Review the resulting settings before saving. Do not delete and recreate the instance.
4. Confirm the **Foundations** page contains, in order, General Settings, Database Settings, Core Resources, Administration Resources, Characters and Players, Communication Resources, Economy Resources, Gameplay Resources, Inventory Resources, User Interface Resources, Gamemodes, and Custom Resource Replacements. `Enable Foundations` should remain off unless you intentionally enable the framework.
5. Verify the **Database Setup** hostname/port/name/username/password, database-access opt-in, and backup choices; then confirm the Foundations mode/version, automatic update, resource/gamemode selections, and replacement paths. Confirm server settings and the uploaded archive path remain intact, then start the existing instance.

If Refresh Configuration reports the `DeploymentTemplates/--main` missing-manifest error, stop and follow [the refresh troubleshooting guidance](TROUBLESHOOTING.md#refresh-configuration-looks-for-deploymenttemplates--main). Keep the existing instance and its data; do not create a `--main` directory or edit `Meta.OriginalSource`.

## OVH and private administration

For the requested Ubuntu 24.04.5 / OVH setup, Tailscale and UFW rules, database installation, and player connectivity checks, follow [the OVH deployment guide](DEPLOYMENT-OVH.md). Existing Docker and Coolify services do not need to be changed by this integration. Check for host-port conflicts before allocating the ArcaneMP port.


