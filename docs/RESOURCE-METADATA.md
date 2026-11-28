# Optional resource metadata standard

The optional `arcanemp-amp.json` file describes a MafiaHub resource using an integration-specific name that does not collide with upstream `package.json`. The JSON Schema is [`arcanemp-amp.schema.json`](../arcanemp-amp.schema.json); [`examples/arcanemp-amp.json`](../examples/arcanemp-amp.json) shows a complete sample.

The file can declare resource identity, version, description, author/license, tested ArcaneMP versions, frameworks, hard/optional dependencies, conflicts, category, administration classification, resource-local configuration paths and declarative field types/defaults/sensitivity/restart needs. Existing resources do not need this file.

Metadata is untrusted descriptive data. It is never evaluated and cannot declare shell commands, post-install hooks or host paths. The helper validates its allowed key set, resource name, framework IDs, dependency records, configuration paths and field type declarations. Config paths must be relative to the resource and cannot point into shared player data or backups. The metadata does not cause AMP controls to be generated; AMP's documented Generic Module interface does not expose a safe per-instance dynamic settings generator. Configuration remains an explicit File Manager workflow.

Sensitive options should set `sensitive: true` and should never include a real secret in `default`. Resource authors must keep credentials out of client scripts and `files`; ArcaneMP packages declared client scripts/assets for clients. Put server credentials and persistence logic only in server-side code and separately managed server configuration. A manifest/schema check does not prove resource code is safe or compatible.

