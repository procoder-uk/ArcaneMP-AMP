# Changelog

## Unreleased

- Clear the repository display prefix so AMP shows **ArcaneMP - Hogwarts Legacy Multiplayer** without the extra `ArcaneMP /` label; add a regression check for the manifest prefix and display name.
- Add the mandatory AMP Generic Module description and display-image metadata, complete the current metadata defaults, and use the current `Linux` OS value.
- Complete the ArcaneMP `server.json` seed with the required `map` field and repair older instance configs by adding missing required defaults without overwriting existing values.
- Replace the legacy single-port declaration with AMP's current `Ports` manifest using a configurable `ServerPort` reserved for TCP and UDP.
- Add AMP 2.8.0.10 minimum/Linux x86-64 metadata and explicit update/port manifests.
- Make uploaded archive paths instance-relative by default and reject paths that resolve outside the instance.
- Park every active `hmp-*` directory on Foundation disable, including manually installed partial packs, and make code rollback reversible with state updated transactionally.
- Expand tests for JSON/KVP validation, vanilla/Foundation launch behavior, failed runtime imports, path traversal, mocked updates/rollback, and preservation of custom data.
- Add OVH deployment and troubleshooting guides with Tailscale-only AMP administration and private-database/firewall guidance.

## 0.1.0 - 2026-11-27

- Add AMP Generic Module template for Linux ArcaneMP dedicated servers.
- Add safe manual archive import, AMP-managed port configuration, and live stdio integration.
- Add optional Foundations installation, pinned releases, dependency checks, database validation, backups, and reversible disable behavior.
- Add CI and integration helper tests.

