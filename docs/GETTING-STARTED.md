# Getting Started and Runtime Install

## First instance

1. Add `procoder-uk/ArcaneMP-AMP:main` through AMP **Configuration → Instance Deployment → Configuration Repositories**, fetch the repository, and refresh the template list.
2. Create a **Hogwarts Legacy MP** instance. Keep Foundations, Academy and custom resources disabled for the first vanilla boot. ArcaneMP is the dedicated server software it runs.
3. Run AMP **Status → Update** once. Before the runtime is installed this operation now prepares `uploads/`, `resources/`, `data/`, `logs/`, `backups/`, `configuration/`, `resource-manager/`, `uploads/resources/`, and non-overwriting instructions/registry files. A missing binary is an upload prompt, not a destructive failure.

## Get the official ArcaneMP Linux server ZIP

Open [arcane.mp](https://arcane.mp/) and follow its official Discord link. Join the Discord, open the Releases channel, and download a compatible official release archive. The client folder is not needed on a dedicated server.

Either:

- Extract the official archive locally, then compress the `server-linux/` directory as `server-linux.zip`, preserving the directory in the archive; or
- Upload the complete official release ZIP unchanged. The helper selects only `server-linux/` and ignores the client and Windows server trees.

Upload using the ArcaneMP instance's AMP File Manager to `GenericApplication/uploads/`. The field default for new Linux instances is `uploads/server-linux.zip`, relative to `GenericApplication/`. Existing instance values are preserved by the field identifier and must not be reset during refresh.

## Install the runtime

1. Open **01 Getting Started** and confirm **Uploaded ArcaneMP Linux ZIP path** points to the uploaded archive. Optional SHA-256 must be copied from an official ArcaneMP announcement and contain 64 hex characters.
2. Select **Install / Update ArcaneMP from uploaded ZIP** under **Runtime and resource maintenance operation**.
3. Save settings and click AMP **Status → Update**.
4. Confirm output reports archive validation, staging, imported executable/libraries and successful runtime detection. Do not proceed if it reports an incomplete/ambiguous archive or checksum mismatch.
5. Select **Validate / reconcile settings**, save, then **Status → Update** again. Start the instance in vanilla mode.

## Server settings and public listing

The same one-page **01 Getting Started** category contains bind address, player cap, join password, and the sensitive MafiaHub listing key. The helper writes the supported current `server.json` values only; it preserves unrelated settings and existing `package-secret` when the AMP package-secret field is left blank. See [ArcaneMP server configuration docs](https://docs.arcane.mp/guides/hosting-a-server/configuration/).

To list publicly, register the server from the [MafiaHub website](https://mafiahub.dev/) dashboard, create its server entry, and use the issued key as **MafiaHub Masterlist / Server Push Key**. Leave it blank for an unlisted direct-connect server. The masterlist key maps to `server.json → server-token`; `package-secret` derives a client resource package key and is separate. No separate heartbeat process is needed.

### Server name and listing metadata

ArcaneMP's [official configuration reference](https://docs.arcane.mp/guides/hosting-a-server/configuration/) says it lists every supported `server.json` key and command-line flag. It defines no server-name property, name override flag, description, tags, language, website, Discord invite, icon/banner, or visibility key. The [official masterlist guide](https://github.com/arcane-mp/hosting/blob/main/MASTERLIST.md) says the running server announces a name, address, port, and player count, but does not document how an operator changes that announced name. The server's information API exposes `mod_name` and `mod_slug`; these are not documented as writable server identity settings.

Therefore AMP currently has no supported control for the public-facing server name, including the requested new-instance default. Do not add a guessed `server-name` or `name` property: ArcaneMP documents that unknown top-level keys are ignored. Existing manually maintained JSON keys remain preserved by the helper, but their presence does not establish that ArcaneMP uses them. For listing visibility, the supported behavior is a registered `server-token` for public announcements or an empty token for an unlisted server. MafiaHub marketing references region in public listings, but no documented configuration key or write API for setting region was found.

## Connect and validate

Read the server port from AMP's allocation and `server.json`. For public play, ArcaneMP requires that game port reachable over both UDP and TCP (TCP serves resource packages and the information API). Only open that port in UFW/OVH when you deliberately want public player access. Do not expose database or AMP administration ports as part of this guide. Test from an external player client using a matching ArcaneMP release; validate server start/ready output and a real join. AMP unit tests cannot verify player connectivity.

## Frameworks and resources

Keep Vanilla selected while first booting. Only after that succeeds should you read:

- [Foundations compatibility](FOUNDATIONS-COMPATIBILITY.md) and [Database setup](DATABASE.md).
- [Academy source audit](ETERNAL-ACADEMY-RP.md). Its upstream source has no license and install requires operator permission.
- [Custom resource manager](CUSTOM-RESOURCES.md).
- [Arcane Admin limitations](ARCANE-ADMIN.md).

The requested configuration category order uses numeric prefixes (`01`–`05`) because AMP sorts alphabetically and the Generic Module guide does not document a category order setting. Existing setting identifiers have been retained; verify the saved values when refreshing an existing instance and do not recreate it.


