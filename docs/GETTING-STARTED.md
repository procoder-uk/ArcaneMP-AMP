# Getting Started

This guide covers a first ArcaneMP 1.15.1 install in AMP. The template uses AMP Generic Module setting descriptions and ordered `Subcategory` tabs. AMP does not document a display-only information panel or live readiness checklist, so the Getting Started page uses real settings with descriptions; the complete static checklist is below.

## Install the official Linux runtime

1. Obtain the official Linux server ZIP from the ArcaneMP Discord. This repository does not host or redistribute the server binaries.
2. Open the ArcaneMP instance in AMP and use its File Manager to upload the archive under the instance application directory (`GenericApplication/`). A convenient path is `uploads/server-linux.zip`.
3. In **Getting Started → Install Server**, set **Uploaded ArcaneMP Linux ZIP path** to `uploads/server-linux.zip`. The path is relative to the ArcaneMP application directory, not the instance root or a host absolute path.
4. If the official announcement publishes SHA-256, copy it to **Uploaded ArcaneMP ZIP SHA-256**. Leaving it blank runs archive structure and ELF checks but cannot authenticate the publisher.
5. Save settings. In **Server and Framework Updates**, set **Update operation** to **Install / Update ArcaneMP from uploaded ZIP**.
6. Save settings again and run the instance's normal **Status → Update** task. The helper validates and stages the executable and supporting libraries, retains the prior runtime, and refuses unsafe archive entries.
7. Verify the update console reports the detected ArcaneMP and embedded Node.js versions, then select **Validate / reconcile settings** and run **Status → Update** once.
8. Start ArcaneMP and confirm the console reports successful startup. AMP supplies per-instance process monitoring, resource monitoring, restart scheduling and crash recovery.

If an installation fails, keep the uploaded archive and logs. Select **Rollback ArcaneMP runtime** in **Server and Framework Updates** and run **Status → Update**; a first install has no previous runtime to roll back.

## First-start settings

The template follows the documented ArcaneMP `server.json` keys: `host`, `port`, `map`, `maxplayers`, `server-token`, `password`, `package-secret`, and `download-url` (plus the `mod` object). It does not invent a server-name key: the documented 1.15.1 configuration and command-line reference has no `server-name` setting.

**Apply AMP identity settings to server.json** is on by default to retain the prior AMP-managed behavior. It writes the configured host, maximum players, masterlist key, and join password while preserving the distinct `package-secret` value and unrelated JSON keys. Turn it off to leave these identity values in `server.json` unchanged. AMP's allocated **ServerPort** is always written to `port`.

`ServerToken` is labelled **MafiaHub Masterlist / Server Push Key**. Obtain it from the MafiaHub dashboard's server registration flow. The password-type setting is passed through the instance environment, not printed by the helper, and written to the private `server.json`; keep the file permissions private. Blank means the server remains unlisted, while players can still connect by address.

`package-secret` is a different secret. It derives the resource-package key; an empty value falls back to `server-token`. Changing it makes players download resources again. The integration preserves this key in the existing `server.json` instead of treating it as the MafiaHub listing credential.

ArcaneMP uses the same configured port for gameplay over UDP and resource downloads/information over TCP. AMP's port manifest reserves both protocols. Permit that specific port in UFW and the OVH network firewall only if public player access is intended. Do not expose AMP administration, MySQL, or management APIs publicly.

## Framework choice and existing instances

**Selected framework** defaults to **Vanilla** and only records the intended mode; it never installs or activates a framework by itself. **Enable Foundations** remains a separate, default-off activation control. **Enable Eternal Academy RP** is also default-off and requires the selector, explicit source authorization and resource validation. Foundations and Academy cannot be enabled together.

When refreshing an existing instance where Enable Foundations is already on, first open **Getting Started → Choose Framework**, select **HMP Foundations**, save, and then use AMP Update. If the old setting is on while the new selector still says Vanilla, the helper fails without changing or parking resources. The same explicit choice is required before enabling Academy. This migration does not overwrite the existing database settings, resource toggles, config files, binaries, backups or player data.

For Academy, read [the compatibility and source audit](ETERNAL-ACADEMY-RP.md) before authorizing installation. The upstream repository has no license file; installation is gated on the operator confirming independent authorization. Do not set the authorization toggle unless that is true.

## Database requirements

- Vanilla ArcaneMP has no database requirement.
- The supported HMP Foundations pack requires an external MySQL/MariaDB database; configure it in **Database Setup**. AMP does not provision a schema or user for this integration.
- Static inspection of the pinned Academy modules found filesystem JSON persistence and no SQL driver or DB configuration. This is an audit result, not a guarantee about future/custom code.
- Custom resources may require their own database. Their database access remains opt-in and does not create a service or schema.

Do not publish MySQL/MariaDB port 3306. Use loopback or a private network address and a database-scoped account.

## Static launch checklist

Before inviting players, verify:

- The official runtime is installed and AMP's update output identifies it.
- `server.json` is saved, and its `port` matches AMP's allocated port.
- UFW/OVH networking allows the selected game port over TCP and UDP only if public play is wanted.
- A MafiaHub key is configured only if public listing is wanted; blank intentionally means unlisted.
- The selected framework matches the corresponding Enable toggle. Foundations and Academy are never enabled together.
- Every selected resource is installed, its package manifest and client assets validate, and the console has no dependency or resource-load errors.
- A database connection succeeds only for Foundations or an explicitly database-enabled custom resource.
- ArcaneMP reports successful startup and a client can connect by address using a disposable test account.

AMP Generic Module currently cannot show this checklist as a live status panel. Use **Status → Update** output and the live console for actual validation.

## Official schema sources

- [ArcaneMP server configuration](https://docs.arcane.mp/guides/hosting-a-server/configuration/)
- [ArcaneMP hosting a server](https://docs.arcane.mp/guides/hosting-a-server/run-a-server/)
- [AMP Generic Module configuration manifest](https://github.com/CubeCoders/AMP/wiki/Configuring-the-'Generic'-AMP-module)
