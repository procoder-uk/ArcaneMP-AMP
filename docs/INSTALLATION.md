# AMP Template Installation

## Requirements

- CubeCoders AMP 2.8.0.10 Proteus or a later compatible release.
- Linux x86-64. Windows is audited but unsupported by this template.
- AMP instance launched under its unprivileged owner.
- Official ArcaneMP Linux runtime supplied by the operator; it is not bundled in GitHub.

## Add and refresh the custom repository

1. In AMP ADS, open **Configuration → Instance Deployment → Configuration Repositories**.
2. Add `procoder-uk/ArcaneMP-AMP:main` (owner/repository:branch), then fetch it.
3. Refresh the browser/template list. The template is named **Hogwarts Legacy MP** and should appear in Create Instance with that name.
4. Create the instance. Do not recreate an existing one to apply an update.

## First Update and official runtime

The earliest supported preparation hook is the Generic Module Update task. The first **Status → Update** creates upload/resource/config/backup directories and missing instruction/registry files without overwriting existing paths. It should print an upload prompt if no runtime is installed.

Get the release from the official ArcaneMP Discord linked from [arcane.mp](https://arcane.mp/). Upload a prepared `server-linux.zip` (the `server-linux/` directory at archive root) or the full release ZIP. The default path for new Linux instances is `uploads/server-linux.zip`. Set it under **01 Getting Started**; existing configured paths remain unchanged on refresh. Run the install/update operation through **Status → Update**.

The helper validates archive paths, file types, required runtime names, ELF architecture and embedded runtime metadata; it extracts only the Linux server files, never the client or Windows server. It stages and backs up before replacement. No proprietary binary is redistributed by this repository.

## First vanilla start

1. Keep Framework selection `vanilla`, Vanilla selected; other resources are inactive unless selected later unless needed.
2. Review **01 Getting Started** configuration. `ServerToken` is optional; blank keeps the server unlisted.
3. Choose **General — Apply Configuration** and run **Status → Update**.
4. Start the AMP instance. Confirm its console reaches the server-ready message and that AMP reports a running process.
5. Test a join from a compatible client. If public, allow only the allocated game port over UDP and TCP in UFW/OVH. AMP admin, SSH, database and management ports should stay private.

## Existing instance refresh

Refresh the repository/template configuration in AMP and retain the existing instance. All prior field identifiers were retained except the newly added optional `PackageSecret`; category moves rely on AMP matching by field identifier. The new runtime archive default applies to new instances, not as an instruction to replace a configured existing path. Verify the saved upload path, database settings, module selections, replacements, listing key and secrets before saving. Use AMP's backup before refreshing production settings. Never delete `GenericApplication`, uploaded archives, `server.json`, `data/`, `resources/`, backups, or `resource-manager/registry.json` as part of migration.

## Optional setup

- [Database and MariaDB](DATABASE.md)
- [Foundations](FOUNDATIONS-COMPATIBILITY.md)
- [Academy](ACADEMY.md)
- [Custom resources](CUSTOM-RESOURCES.md)
- [Troubleshooting](TROUBLESHOOTING.md)

