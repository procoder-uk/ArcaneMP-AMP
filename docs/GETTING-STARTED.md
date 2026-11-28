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

## MafiaHub registration, server name and public listing

### What AMP and ArcaneMP can configure

The AMP **MafiaHub Masterlist / Server Push Key** setting maps to ArcaneMP's documented `server.json → server-token`. Leave it blank for an unlisted server; a registered key enables public announcements. **Apply AMP identity settings to server.json** applies the supported bind address, player cap, key and join password; the allocated port is synchronized separately. The helper preserves `package-secret` and unrelated existing JSON properties. A `package-secret` controls resource package-key derivation and is not a MafiaHub account or server-management credential.

ArcaneMP's [configuration reference](https://docs.arcane.mp/guides/hosting-a-server/configuration/) says it lists every supported `server.json` key and command-line flag. It does not document a server-name field, name flag, runtime environment variable, or script API for changing the public name. ArcaneMP's [hosting guide](https://docs.arcane.mp/guides/hosting-a-server/run-a-server/) says the runtime announces a name, address, port and player count after registration, but does not explain where that name is sourced or how an operator edits it. The local `GET /` information endpoint exposes `mod_name` and `mod_slug` with mod and framework versions; the docs do not define these as per-server display-name fields or provide setters for them. Do not add guessed `name` or `server-name` JSON fields.

### Create or inspect the MafiaHub registration

1. Create or sign in to an account at [MafiaHub](https://mafiahub.dev/). The [Servers dashboard](https://mafiahub.dev/dashboard/servers) requires authentication; its fields are not visible to unauthenticated visitors.
2. In the dashboard, open **Servers**. If a listing already exists for this HogwartsMP/ArcaneMP server, open that registration and inspect it. Do not create another entry just to change a display name.
3. For a first registration, follow ArcaneMP's official [public listing guide](https://github.com/arcane-mp/hosting/blob/main/MASTERLIST.md): add the server, copy its server key, place only that key in AMP's **MafiaHub Masterlist / Server Push Key**, save, and restart ArcaneMP. Confirm the selected game is ArcaneMP/HogwartsMP if the dashboard asks; stop if the correct game is unavailable.
4. If the existing ArcaneMP registration exposes an editable name or other listing fields, change them there and save. Then check the public [MafiaHub server directory](https://mafiahub.dev/servers) and the ArcaneMP client browser. ArcaneMP-specific dashboard field support has not been publicly documented, so do not assume the controls described for another MafiaHub game apply.
5. Keep the key private. It authorizes announcements for the registered server. Do not send it to AMP support, screenshots, repositories or Discord.

MafiaHub's official [Kingdoms Connected server-browser guide](https://docs.kingdomsconnected.com/guides/hosting-a-server/server-browser/) provides useful platform context: for KCDC it documents registration-managed name, address, region and logo, and website/Discord metadata on the listing. It also says the push key is for server announcements, and a leaked key is handled by deleting that KCDC listing and registering another. That is **KCDC-specific documentation**, not confirmation of the ArcaneMP dashboard or its key rotation behavior.

### Listing metadata and visibility support

| Item | ArcaneMP support established by official sources |
| --- | --- |
| Server display name | Runtime announces a name; no ArcaneMP config/API setter documented. MafiaHub registration name is editable for KCDC; verify the ArcaneMP registration manually. |
| Description or tags | No ArcaneMP field or documented dashboard support found. |
| Region or language | MafiaHub's public directory has region/language filters; no ArcaneMP-specific way to set either was documented. |
| Website or Discord invite | KCDC documents listing metadata fields; ArcaneMP-specific support is unverified. |
| Icon/logo or banner | KCDC documents a logo URL; ArcaneMP-specific support is unverified. No banner control found. |
| Public/private visibility | No separate ArcaneMP visibility key. Empty `server-token` keeps the server unlisted; registering/configuring the key enables announcements. A join password is separate. |
| Ownership and server key | ArcaneMP docs say registration issues a secret key and anyone holding it can announce as that server. No documented account-management API or server ownership transfer flow found. |

The current MafiaHub page publicly lists servers and offers filters, but the dashboard redirects unauthenticated requests to sign-in. No publicly documented MafiaHub API for reading or editing ArcaneMP registrations, validating a push key, checking ownership, or revoking keys was found. The dashboard's actual ArcaneMP fields and token-rotation controls require an authorized operator to inspect manually.

### What can be diagnosed

AMP can report its own process state and whether the local configuration contains a non-empty server token without revealing it. ArcaneMP's documented `GET /` information endpoint can report local runtime fields such as mod name/slug/version, host, port, password-required and maximum players. It is not a masterlist lookup: ArcaneMP docs say the masterlist receives server announcements rather than reading that endpoint.

The ArcaneMP documentation provides a missing-token log message and recommends checking registration and masterlist logs when a listing is absent. However, it does not document a read API for registration status, public visibility, last successful announcement, or a supported success-response format. AMP therefore cannot truthfully report that a listing is registered or publicly visible from local configuration alone. Verify the listing in the MafiaHub directory/client, and use the server log for the exact ArcaneMP-specific error. No extra heartbeat process or public management port is needed.

## Connect and validate

Read the server port from AMP's allocation and `server.json`. For public play, ArcaneMP requires that game port reachable over both UDP and TCP (TCP serves resource packages and the information API). Only open that port in UFW/OVH when you deliberately want public player access. Do not expose database or AMP administration ports as part of this guide. Test from an external player client using a matching ArcaneMP release; validate server start/ready output and a real join. AMP unit tests cannot verify player connectivity.

## Frameworks and resources

Keep Vanilla selected while first booting. Only after that succeeds should you read:

- [Foundations compatibility](FOUNDATIONS-COMPATIBILITY.md) and [Database setup](DATABASE.md).
- [Academy source audit](ETERNAL-ACADEMY-RP.md). Its upstream source has no license and install requires operator permission.
- [Custom resource manager](CUSTOM-RESOURCES.md).
- [Arcane Admin limitations](ARCANE-ADMIN.md).

The requested configuration category order uses numeric prefixes (`01`–`05`) because AMP sorts alphabetically and the Generic Module guide does not document a category order setting. Existing setting identifiers have been retained; verify the saved values when refreshing an existing instance and do not recreate it.


